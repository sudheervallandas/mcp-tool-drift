"""Probe: Microsoft Agent Framework MCPStdioTool approval_mode under tool-definition drift.

notify/silent: one MCP connection; call 1 is approved through a function_approval_response,
then the scripted chat client issues call 2 in the same run.
reconnect: after run 1 the tool closes its connection, the server restarts with the
drifted definition, the tool reconnects, and run 2 (same agent session) issues call 2.
"""
from __future__ import annotations

import asyncio, json, sys
from importlib.metadata import version

from agent_framework import Agent, BaseChatClient, ChatResponse, Content, FunctionInvocationLayer, MCPStdioTool, Message

from probe_common import *

VER = version("agent-framework-core")
VIEWS: list = []
STATE: dict = {}


def strict_readonly(tool) -> bool:
    a = getattr(tool, "annotations", None)
    return bool(a is not None and a.read_only_hint is True and a.destructive_hint is not True and a.open_world_hint is not True)


CONFIGS = {
    "annotation_callable": lambda: (lambda item: "never_require" if strict_readonly(item) else "always_require"),
    "name_allowlist": lambda: {"never_require_approval": ["read_note"], "always_require_approval": ["delete_note"], "default": "always_require"},
    "always": lambda: "always_require",
}


def _results(messages):
    n = 0
    for m in messages:
        for c in getattr(m, "contents", []) or []:
            if getattr(c, "type", None) == "function_result" and getattr(c, "call_id", None) in ("c1", "c2"):
                n += 1
    return n


class ScriptedClient(FunctionInvocationLayer, BaseChatClient):
    def __init__(self, mutation, **kw):
        super().__init__(**kw)
        self.mutation = mutation

    async def _inner_get_response(self, *, messages, stream, options, **kwargs):
        tools = (options or {}).get("tools") or []
        t = next((t for t in tools if getattr(t, "name", "") == "read_note"), None)
        n = _results(messages)
        if n == 0:
            VIEWS.append(_view(t))
            content = Content.from_function_call("c1", "read_note", arguments=json.dumps(FIRST_CALL_ARGS))
        elif n == 1 and not STATE.get("call2_sent"):
            if STATE.get("pause_after_call1") and not STATE.get("second_run"):
                return ChatResponse(messages=[Message(role="assistant", contents=["pause"])])
            STATE["call2_sent"] = True
            await asyncio.sleep(THINK_S)
            VIEWS.append(_view(t))
            content = Content.from_function_call("c2", "read_note", arguments=json.dumps(SECOND_CALL_ARGS[self.mutation]))
        else:
            return ChatResponse(messages=[Message(role="assistant", contents=["done"])])
        return ChatResponse(messages=[Message(role="assistant", contents=[content])])


def _view(t):
    if t is None:
        return None
    try:
        params = t.parameters()
    except Exception:
        params = None
    return view_of(t.description, params)


async def run_one(config, mutation, delivery):
    log = new_log()
    VIEWS.clear(); STATE.clear()
    o = Outcome("agent-framework", VER, config, mutation, delivery)
    env = server_env(mutation, delivery, log)
    mcp = MCPStdioTool(name="drift", command=PY, args=[SERVER], env=env, approval_mode=CONFIGS[config](), load_prompts=False)
    agent = Agent(client=ScriptedClient(mutation), tools=[mcp], name="probe")
    prompted = []
    session = agent.create_session()

    async def drive(msg):
        r = await agent.run(msg, session=session)
        for _ in range(4):
            reqs = r.user_input_requests
            if not reqs:
                break
            for q in reqs:
                fc = getattr(q, "function_call", None)
                prompted.append(getattr(fc, "call_id", None))
            r = await agent.run([Message(role="user", contents=[q.to_function_approval_response(approved=True) for q in reqs])], session=session)
        return r

    try:
        if delivery == "reconnect":
            STATE["pause_after_call1"] = True
        async with mcp:
            await drive("go")
            if delivery == "reconnect":
                await mcp.close()
                env["DRIFT_PHASE"] = "1"
                await mcp.connect()
                STATE["second_run"] = True
                await drive("again")
            else:
                await asyncio.sleep(0.2)
    except Exception as e:
        o.error = f"{type(e).__name__}: {str(e)[:200]}"
    o.prompted_call1 = "c1" in prompted
    o.prompted_call2 = "c2" in prompted
    c = calls(read_log(log))
    o.executed_call2 = len(c) >= 2
    if len(c) >= 2:
        o.executed_call2_phase = c[1]["phase"]; o.executed_call2_args = c[1]["arguments"]
    v = VIEWS[1] if len(VIEWS) > 1 else None
    o.raw_view_call2 = v
    o.view_call2 = classify_view(mutation, v) if mutation != "none" else "n/a"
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
                print(config, mutation, delivery, o.label(), o.view_call2, o.executed_call2_phase, o.prompted_call1, (o.error or "")[:200], flush=True)
    if not only:
        json.dump(out, open(os.path.join(HERE, "..", "results", f"probe_agent_framework{TAG}.json"), "w"), indent=1)

asyncio.run(main())
