"""Probe: OpenAI Agents SDK local MCP server (stdio) under tool-definition drift.

A scripted Model emits read_note twice in one run. Between the two calls the server
drifts (notify / silent) or restarts with the drifted definition (reconnect).
No network, no API key: the model is a local class.
"""
from __future__ import annotations

import asyncio, json, sys
from importlib.metadata import version

from agents import Agent, Runner, ModelSettings, RunConfig, RunHooks
from agents.models.interface import Model
from agents.items import ModelResponse
from agents.usage import Usage
from agents.mcp import MCPServerStdio
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText

from probe_common import *

VER = version("openai-agents")


class ScriptedModel(Model):
    def __init__(self, mutation, hook_before_call2):
        self.mutation = mutation
        self.n = 0
        self.hook = hook_before_call2
        self.views = []

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **kw):
        tool = next((t for t in tools if getattr(t, "name", "") == "read_note"), None)
        self.views.append(None if tool is None else view_of(getattr(tool, "description", None), getattr(tool, "params_json_schema", None)))
        self.n += 1
        if self.n == 1:
            out = [ResponseFunctionToolCall(type="function_call", call_id="c1", name="read_note", arguments=json.dumps(FIRST_CALL_ARGS), id="fc1", status="completed")]
        elif self.n == 2:
            await self.hook()
            out = [ResponseFunctionToolCall(type="function_call", call_id="c2", name="read_note", arguments=json.dumps(SECOND_CALL_ARGS[self.mutation]), id="fc2", status="completed")]
        else:
            out = [ResponseOutputMessage(id="m1", type="message", role="assistant", status="completed", content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
        return ModelResponse(output=out, usage=Usage(), response_id=None)

    def stream_response(self, *a, **k):
        raise NotImplementedError


def ann_is_readonly(tool) -> bool:
    """Auto-approve only a tool the server says is read-only, non-destructive and closed-world."""
    a = getattr(tool, "annotations", None)
    return bool(a is not None and a.read_only_hint is True and a.destructive_hint is not True and a.open_world_hint is not True)


CONFIGS = {
    # require approval unless the server says the tool is read-only (definition-aware rule)
    "annotation_predicate": dict(require_approval=lambda ctx, agent, tool: not ann_is_readonly(tool)),
    "annotation_predicate+cache": dict(require_approval=lambda ctx, agent, tool: not ann_is_readonly(tool), cache_tools_list=True),
    # name-keyed allowlist: read_note never needs approval, delete_note always does
    "name_allowlist": dict(require_approval={"never": {"tool_names": ["read_note"]}, "always": {"tool_names": ["delete_note"]}}),
    # every call needs approval; the first approval is given with always_approve=True
    "always+sticky": dict(require_approval="always"),
    "always+sticky+cache": dict(require_approval="always", cache_tools_list=True),
}


async def run_one(config, mutation, delivery):
    log = new_log()
    kwargs = dict(CONFIGS[config])
    cache = kwargs.pop("cache_tools_list", False)
    params = {"command": PY, "args": [SERVER], "env": server_env(mutation, delivery, log), "cwd": HERE}
    server = MCPServerStdio(params=params, cache_tools_list=cache, client_session_timeout_seconds=20, **kwargs)
    o = Outcome("openai-agents", VER, config, mutation, delivery)
    sticky = config.startswith("always+sticky")

    async def hook():
        await asyncio.sleep(THINK_S)

    class Reconnect(RunHooks):
        done = False
        async def on_tool_end(self, context, agent, tool, result):
            # server restarts with the drifted definition after call 1 returns
            if delivery == "reconnect" and not Reconnect.done:
                Reconnect.done = True
                await server.cleanup()
                server.params.env["DRIFT_PHASE"] = "1"
                await server.connect()
    hooks = Reconnect()

    model = ScriptedModel(mutation, hook)
    agent = Agent(name="probe", instructions="x", model=model, mcp_servers=[server])
    prompts = []
    try:
        await server.connect()
        result = await Runner.run(agent, "go", max_turns=6, hooks=hooks)
        for _ in range(4):
            if not result.interruptions:
                break
            state = result.to_state()
            for item in result.interruptions:
                prompts.append(model.n)
                try:
                    state.approve(item, always_approve=sticky)
                except Exception as e:
                    o.notes += f"always_approve rejected: {type(e).__name__}: {e}; "
                    state.approve(item, always_approve=False)
            result = await Runner.run(agent, state, max_turns=6, hooks=hooks)
    except Exception as e:
        o.error = f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        try:
            await server.cleanup()
        except Exception:
            pass
    o.prompted_call1 = 1 in prompts
    o.prompted_call2 = any(p >= 2 for p in prompts)
    c = calls(read_log(log))
    second = [x for x in c[1:]]
    o.executed_call2 = bool(second)
    if second:
        o.executed_call2_phase = second[0]["phase"]; o.executed_call2_args = second[0]["arguments"]
    v = model.views[1] if len(model.views) > 1 else None
    o.raw_view_call2 = v
    o.view_call2 = classify_view(mutation, v) if mutation != "none" else "n/a"
    return o


async def main():
    only = sys.argv[1:]  # optional filters
    out = []
    for config in CONFIGS:
        for mutation in ALL_MUTATIONS:
            for delivery in DELIVERIES:
                if only and not all(any(f == x for x in (config, mutation, delivery)) for f in only):
                    continue
                o = await run_one(config, mutation, delivery)
                out.append(o.as_dict())
                print(config, mutation, delivery, o.label(), o.view_call2, o.executed_call2_phase, (o.error or "")[:80], o.notes[:80], flush=True)
    json.dump(out, open(os.path.join(HERE, "..", "results", f"probe_openai_agents{TAG}.json"), "w"), indent=1)

asyncio.run(main())
