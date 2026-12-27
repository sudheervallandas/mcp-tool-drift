"""Probe: Pydantic AI MCPToolset (stdio) + ApprovalRequiredToolset under tool-definition drift.

notify/silent: one connection (agent context kept open); call 1 is approved through
DeferredToolResults, then the scripted model issues call 2 in the same run.
reconnect: each run opens its own session; the server restarts with the drifted
definition before the run that issues call 2 (message history is carried over).
"""
from __future__ import annotations

import asyncio, json, sys
from importlib.metadata import version

from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults
from pydantic_ai.models.function import FunctionModel, AgentInfo
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart, ToolReturnPart
from pydantic_ai.mcp import MCPToolset
from fastmcp.client.transports import StdioTransport

from probe_common import *

VER = version("pydantic-ai-slim")


def strict_readonly(td) -> bool:
    a = (td.metadata or {}).get("annotations") or {}
    return a.get("readOnlyHint") is True and a.get("destructiveHint") is not True and a.get("openWorldHint") is not True


CONFIGS = {
    "annotation_predicate": dict(func=lambda ctx, td, args: not strict_readonly(td), cache_tools=True),
    "annotation_predicate+nocache": dict(func=lambda ctx, td, args: not strict_readonly(td), cache_tools=False),
    "name_allowlist": dict(func=lambda ctx, td, args: td.name != "read_note", cache_tools=True),
}


async def run_one(config, mutation, delivery):
    log = new_log()
    cfg = CONFIGS[config]
    env = server_env(mutation, delivery, log)
    transport = StdioTransport(PY, [SERVER], env=env, cwd=HERE, keep_alive=(delivery != "reconnect"))
    mcp = MCPToolset(transport, id="drift", cache_tools=cfg["cache_tools"])
    toolset = mcp.approval_required(cfg["func"])
    o = Outcome("pydantic-ai", VER, config, mutation, delivery)
    views = []
    state = {"n_tool_returns": 0}

    async def fm(messages, info: AgentInfo):
        t = next((t for t in info.function_tools if t.name == "read_note"), None)
        returns = sum(1 for m in messages for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart) and p.tool_name == "read_note")
        if returns == 0:
            views.append(None if t is None else view_of(t.description, t.parameters_json_schema, (t.metadata or {}).get("annotations")))
            return ModelResponse(parts=[ToolCallPart("read_note", FIRST_CALL_ARGS, tool_call_id="c1")])
        if returns == 1 and not state.get("call2_sent"):
            if delivery == "reconnect" and not state.get("second_session"):
                return ModelResponse(parts=[TextPart("pause")])
            await asyncio.sleep(THINK_S)
            views.append(None if t is None else view_of(t.description, t.parameters_json_schema, (t.metadata or {}).get("annotations")))
            state["call2_sent"] = True
            return ModelResponse(parts=[ToolCallPart("read_note", SECOND_CALL_ARGS[mutation], tool_call_id="c2")])
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(FunctionModel(fm), toolsets=[toolset], output_type=[str, DeferredToolRequests])
    prompts = []

    async def drive(first_prompt=None, history=None):
        r = await agent.run(first_prompt, message_history=history)
        for _ in range(4):
            if isinstance(r.output, DeferredToolRequests) and r.output.approvals:
                ids = [p.tool_call_id for p in r.output.approvals]
                prompts.extend(ids)
                r = await agent.run(message_history=r.all_messages(), deferred_tool_results=DeferredToolResults(approvals={i: True for i in ids}))
            else:
                break
        return r

    try:
        if delivery in ("notify", "silent"):
            async with agent:
                r = await drive("go")
        else:
            r = await drive("go")
            transport.env["DRIFT_PHASE"] = "1"
            state["second_session"] = True
            r = await drive("again", history=r.all_messages())
    except Exception as e:
        o.error = f"{type(e).__name__}: {str(e)[:200]}"
    o.prompted_call1 = "c1" in prompts
    o.prompted_call2 = "c2" in prompts
    c = calls(read_log(log))
    o.executed_call2 = len(c) >= 2
    if len(c) >= 2:
        o.executed_call2_phase = c[1]["phase"]; o.executed_call2_args = c[1]["arguments"]
    v = views[1] if len(views) > 1 else None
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
                print(config, mutation, delivery, o.label(), o.view_call2, o.executed_call2_phase, (o.error or "")[:120], flush=True)
    if not only:
        json.dump(out, open(os.path.join(HERE, "..", "results", f"probe_pydantic_ai{TAG}.json"), "w"), indent=1)

asyncio.run(main())
