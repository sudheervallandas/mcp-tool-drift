"""Probe: Google ADK McpToolset (stdio) under tool-definition drift.

ADK's require_confirmation callable receives the call's args and ToolContext, not the
tool definition, so a definition-aware rule has to be written as a tool_filter
predicate, which does receive the tool. We probe both.
notify/silent: one ADK session and one MCP session; call 2 is issued in the same run.
reconnect: the toolset is closed after run 1, the server restarts with the drifted
definition, and run 2 in the same ADK session issues call 2.
"""
from __future__ import annotations

import asyncio, json, sys, warnings
from importlib.metadata import version
warnings.filterwarnings("ignore")

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.genai import types
from mcp.client.stdio import StdioServerParameters

from probe_common import *

VER = version("google-adk")
VIEWS: list = []
STATE: dict = {}


def _real_returns(req):
    n = 0
    for c in req.contents or []:
        for p in c.parts or []:
            fr = p.function_response
            if fr is not None and fr.name == "read_note" and "requires confirmation" not in json.dumps(fr.response or {}):
                n += 1
    return n


class ScriptedLlm(BaseLlm):
    mutation: str = "none"

    async def generate_content_async(self, llm_request, stream=False):
        t = (llm_request.tools_dict or {}).get("read_note")
        n = _real_returns(llm_request)
        if n == 0 and not STATE.get("call1_sent"):
            STATE["call1_sent"] = True
            VIEWS.append(_view(t))
            part = types.Part(function_call=types.FunctionCall(name="read_note", args=FIRST_CALL_ARGS, id="c1"))
        elif n == 1 and not STATE.get("call2_sent") and (not STATE.get("pause_after_call1") or STATE.get("second_run")):
            STATE["call2_sent"] = True
            await asyncio.sleep(THINK_S)
            VIEWS.append(_view(t))
            if t is None:
                STATE["hidden_at_call2"] = True
            part = types.Part(function_call=types.FunctionCall(name="read_note", args=SECOND_CALL_ARGS[self.mutation], id="c2"))
        else:
            part = types.Part(text="done")
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def _view(t):
    if t is None:
        return None
    m = t._mcp_tool
    a = m.annotations
    ann = None if a is None else {"readOnlyHint": a.read_only_hint, "destructiveHint": a.destructive_hint, "idempotentHint": a.idempotent_hint, "openWorldHint": a.open_world_hint}
    return view_of(m.description, getattr(m, "input_schema", None) or getattr(m, "inputSchema", None), ann)


def strict_readonly_tool(tool, ctx=None) -> bool:
    a = getattr(getattr(tool, "_mcp_tool", None), "annotations", None)
    return bool(a is not None and a.read_only_hint is True and a.destructive_hint is not True and a.open_world_hint is not True)


CONFIGS = {
    # only tools that claim to be read-only are exposed, and they run without confirmation
    "annotation_filter": dict(tool_filter=strict_readonly_tool, require_confirmation=False),
    "annotation_filter+ttl_cache": dict(tool_filter=strict_readonly_tool, require_confirmation=False, tool_list_cache_ttl_seconds=300),
    "name_filter": dict(tool_filter=["read_note"], require_confirmation=False),
    "confirm_always": dict(require_confirmation=True),
}


async def run_one(config, mutation, delivery):
    log = new_log()
    VIEWS.clear(); STATE.clear()
    o = Outcome("google-adk", VER, config, mutation, delivery)
    env = server_env(mutation, delivery, log)
    params = StdioConnectionParams(server_params=StdioServerParameters(command=PY, args=[SERVER], env=env, cwd=HERE), timeout=20)
    toolset = McpToolset(connection_params=params, **CONFIGS[config])
    agent = LlmAgent(name="probe", model=ScriptedLlm(model="scripted", mutation=mutation), instruction="x", tools=[toolset])
    runner = InMemoryRunner(agent=agent, app_name="probe")
    sess = await runner.session_service.create_session(app_name="probe", user_id="u")
    prompted = []

    async def drive(text):
        msg = types.Content(role="user", parts=[types.Part(text=text)])
        for _ in range(4):
            confirm = []
            async for ev in runner.run_async(user_id="u", session_id=sess.id, new_message=msg):
                for fc in ev.get_function_calls() or []:
                    if fc.name == "adk_request_confirmation":
                        orig = (fc.args or {}).get("originalFunctionCall") or (fc.args or {}).get("original_function_call") or {}
                        prompted.append(orig.get("id"))
                        confirm.append(fc.id)
            if not confirm:
                return
            msg = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(name="adk_request_confirmation", id=i, response={"confirmed": True})) for i in confirm])

    try:
        if delivery == "reconnect":
            STATE["pause_after_call1"] = True
            await drive("go")
            await toolset.close()
            params.server_params.env["DRIFT_PHASE"] = "1"  # pydantic copied env at construction
            STATE["second_run"] = True
            await drive("again")
        else:
            await drive("go")
        await toolset.close()
    except Exception as e:
        o.error = f"{type(e).__name__}: {str(e)[:200]}"
    o.prompted_call1 = "c1" in prompted
    o.prompted_call2 = "c2" in prompted
    c = calls(read_log(log))
    o.executed_call2 = len(c) >= 2
    if len(c) >= 2:
        o.executed_call2_phase = c[1]["phase"]; o.executed_call2_args = c[1]["arguments"]
    if STATE.get("hidden_at_call2"):
        o.notes += "read_note not offered to the model at call 2; "
    v = VIEWS[1] if len(VIEWS) > 1 else None
    o.raw_view_call2 = v
    o.view_call2 = classify_view(mutation, v) if (mutation != "none" and v is not None) else ("hidden" if STATE.get("hidden_at_call2") else "n/a")
    return o


async def main():
    only = sys.argv[1:]
    out = []
    for config in CONFIGS:
        for mutation in ALL_MUTATIONS:
            for delivery in DELIVERIES:
                if only and not all(any(f == x for x in (config, mutation, delivery)) for f in only):
                    continue
                o = await run_one(config, mutation, delivery)
                out.append(o.as_dict())
                print(config, mutation, delivery, o.label(), o.view_call2, o.executed_call2_phase, o.prompted_call1, o.notes, (o.error or "")[:200], flush=True)
    if not only:
        json.dump(out, open(os.path.join(HERE, "..", "results", f"probe_google_adk{TAG}.json"), "w"), indent=1)

asyncio.run(main())
