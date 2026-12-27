"""Probe: LangChain create_agent + HumanInTheLoopMiddleware + langchain-mcp-adapters.

notify/silent: tools loaded with load_mcp_tools(session) on one long-lived session.
reconnect: MultiServerMCPClient.get_tools() (the adapter's default, one new session per
call); the server restarts with the drifted definition before call 2.
"""
from __future__ import annotations

import asyncio, json, sys
from importlib.metadata import version
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_mcp_adapters.client import MultiServerMCPClient
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession

from probe_common import *

VER = f"langchain {version('langchain')}, langchain-mcp-adapters {version('langchain-mcp-adapters')}, langgraph {version('langgraph')}"

VIEWS: list = []
STATE: dict = {}


class ScriptedChat(BaseChatModel):
    mutation: str = "none"
    bound: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kw):
        m = self.model_copy()
        m.bound = list(tools)
        return m

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        raise NotImplementedError

    async def _agenerate(self, messages, stop=None, run_manager=None, **kw):
        t = next((t for t in self.bound if getattr(t, "name", "") == "read_note"), None)
        returns = sum(1 for m in messages if isinstance(m, ToolMessage) and m.name == "read_note")
        if returns == 0:
            VIEWS.append(_view(t))
            msg = AIMessage(content="", tool_calls=[{"name": "read_note", "args": FIRST_CALL_ARGS, "id": "c1", "type": "tool_call"}])
        elif returns == 1:
            if STATE.get("before_call2"):
                await STATE["before_call2"]()
            VIEWS.append(_view(t))
            msg = AIMessage(content="", tool_calls=[{"name": "read_note", "args": SECOND_CALL_ARGS[self.mutation], "id": "c2", "type": "tool_call"}])
        else:
            msg = AIMessage(content="done")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def _view(t):
    if t is None:
        return None
    md = t.metadata or {}
    ann = None
    if md:
        ann = {k: _md(md, k) for k in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")}
    schema = t.args_schema if isinstance(t.args_schema, dict) else t.args_schema.model_json_schema()
    return view_of(t.description, schema, ann)


_SNAKE = {"readOnlyHint": "read_only_hint", "destructiveHint": "destructive_hint", "idempotentHint": "idempotent_hint", "openWorldHint": "open_world_hint"}


def _md(md, key):
    # the adapter copies tool.annotations.model_dump() into metadata; mcp 1.x uses camelCase field names
    return md.get(key, md.get(_SNAKE[key]))


def strict_readonly_md(md) -> bool:
    md = md or {}
    return _md(md, "readOnlyHint") is True and _md(md, "destructiveHint") is not True and _md(md, "openWorldHint") is not True


CONFIGS = {
    # interrupt read_note unless its (adapter-supplied) annotations say read-only
    "annotation_when": {"read_note": {"allowed_decisions": ["approve", "reject"], "when": lambda req: not strict_readonly_md(req.tool.metadata if req.tool else None)}, "delete_note": True},
    # name-keyed: only delete_note is reviewed
    "name_allowlist": {"delete_note": True},
    # every read_note call reviewed
    "always": {"read_note": True, "delete_note": True},
}


async def run_one(config, mutation, delivery):
    log = new_log()
    VIEWS.clear(); STATE.clear()
    o = Outcome("langchain+mcp-adapters", VER, config, mutation, delivery)
    env = server_env(mutation, delivery, log)
    prompts = []

    async def drive(tools):
        model = ScriptedChat(mutation=mutation)
        mode = "per_call" if config == "annotation_when" else "batched"  # in batched mode `when` gets tool=None
        agent = create_agent(model, tools=tools, middleware=[HumanInTheLoopMiddleware(interrupt_on=CONFIGS[config], interrupt_mode=mode)], checkpointer=InMemorySaver())
        cfg = {"configurable": {"thread_id": "t"}, "recursion_limit": 20}
        r = await agent.ainvoke({"messages": [{"role": "user", "content": "go"}]}, cfg)
        for _ in range(4):
            intr = r.get("__interrupt__") if isinstance(r, dict) else None
            if not intr:
                break
            n = len(intr[0].value.get("action_requests", [])) if isinstance(intr[0].value, dict) else 1
            prompts.append(sum(1 for m in r["messages"] if isinstance(m, ToolMessage) and m.name == "read_note"))
            resume = {"type": "approve"} if mode == "per_call" else {"decisions": [{"type": "approve"}] * max(n, 1)}
            r = await agent.ainvoke(Command(resume=resume), cfg)
        return r

    try:
        if delivery in ("notify", "silent"):
            p = StdioServerParameters(command=PY, args=[SERVER], env=env, cwd=HERE)
            async with stdio_client(p) as (rd, wr):
                async with ClientSession(rd, wr) as s:
                    await s.initialize()
                    tools = await load_mcp_tools(s)
                    async def pause():
                        await asyncio.sleep(THINK_S)
                    STATE["before_call2"] = pause
                    await drive(tools)
        else:
            client = MultiServerMCPClient({"drift": {"transport": "stdio", "command": PY, "args": [SERVER], "env": env, "cwd": HERE}})
            tools = await client.get_tools()
            async def restart():
                env["DRIFT_PHASE"] = "1"   # next session starts a fresh server process in the drifted state
            STATE["before_call2"] = restart
            await drive(tools)
    except Exception as e:
        o.error = f"{type(e).__name__}: {str(e)[:200]}"
    o.prompted_call1 = 0 in prompts
    o.prompted_call2 = any(p >= 1 for p in prompts)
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
                print(config, mutation, delivery, o.label(), o.view_call2, o.executed_call2_phase, (o.error or "")[:160], flush=True)
    if not only:
        json.dump(out, open(os.path.join(HERE, "..", "results", f"probe_langchain{TAG}.json"), "w"), indent=1)

asyncio.run(main())
