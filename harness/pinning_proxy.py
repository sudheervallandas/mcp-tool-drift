"""MCP stdio proxy that enforces tool-definition pinning in front of one upstream server.

Run as: python pinning_proxy.py -- <upstream command...>
Env:
  PIN_STORE   JSON file with {"server_id": ..., "pins": {tool_name: digest}}; created on first use
  PIN_MODE    'relist' (default): re-read the upstream tools/list before every tools/call, so
              silent drift is caught.
              'cached-notify': compare against the last listing the proxy saw, but drop that
              listing when the upstream sends notifications/tools/list_changed, so the next
              call re-reads it. Silent drift is not caught in this mode.
              'cached': (v0.1.0 behaviour, kept as a baseline) compare against the last listing
              and ignore upstream notifications.
  PIN_FORWARD '1' forwards upstream notifications/tools/list_changed to the client; default is
              on for relist and cached-notify, off for cached (as in v0.1.0).
  PIN_LOG     optional JSONL log of decisions

Behaviour:
- tools/list is forwarded. Tools whose digest differs from their pin are still listed, with
  the description prefixed by a short notice, so a host can show them as changed.
- tools/call: the proxy reads the current definition (per PIN_MODE). If it matches the pin,
  the call is forwarded. If it is unpinned, changed, or unreadable, the call is refused with
  an error result and nothing reaches the upstream server. Pinning a new digest is an
  explicit operator action (pin_tool.py), standing in for the host's re-approval prompt.
- A list_changed notification that arrives while a call is in flight is relayed to the client
  before that call's result, the same way the upstream server sent it.
"""
from __future__ import annotations

import json
import os
import sys
import time

import anyio
import mcp_types as types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server
from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler, ToolsListChanged

from pinning import jcs_digest

STORE = os.environ.get("PIN_STORE", "pins.json")
MODE = os.environ.get("PIN_MODE", "relist")
if MODE not in ("relist", "cached", "cached-notify"):
    raise SystemExit(f"unknown PIN_MODE {MODE!r}")
FORWARD = os.environ.get("PIN_FORWARD", "0" if MODE == "cached" else "1") == "1"
LISTEN_NOTIFY = MODE == "cached-notify"
LOG = os.environ.get("PIN_LOG")
BUS = InMemorySubscriptionBus()


def wire(tool: types.Tool) -> dict:
    return tool.model_dump(by_alias=True, mode="json", exclude_none=True)


def load_store() -> dict:
    try:
        with open(STORE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"server_id": "upstream", "pins": {}}


def log(ev: dict) -> None:
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps({"t": time.time(), "mode": MODE, **ev}, sort_keys=True) + "\n")


def is_tools_changed(msg) -> bool:
    if isinstance(msg, Exception):
        return False
    m = getattr(msg, "method", None) or getattr(getattr(msg, "root", None), "method", None)
    return m == "notifications/tools/list_changed"


async def forward_changed(ctx) -> None:
    """Relay list_changed downstream the way drift_server.py sends it upstream."""
    try:
        await BUS.publish(ToolsListChanged())
    except Exception as e:
        log({"event": "forward_failed", "via": "bus", "error": repr(e)})
    try:
        if ctx.protocol_version.startswith("2026"):
            await ctx.session.send_notification(types.ToolListChangedNotification(), related_request_id=ctx.request_id)
        else:
            await ctx.session.send_tool_list_changed()
        log({"event": "forwarded", "protocol": ctx.protocol_version})
    except Exception as e:
        log({"event": "forward_failed", "via": "session", "error": repr(e)})


async def main(upstream: list[str]) -> None:
    params = StdioServerParameters(command=upstream[0], args=upstream[1:], env=dict(os.environ))
    state = {"stale": False, "pending_forward": 0}
    last: dict[str, dict] = {}

    async def on_upstream_message(msg) -> None:
        if is_tools_changed(msg):
            log({"event": "upstream_list_changed"})
            if LISTEN_NOTIFY:
                state["stale"] = True  # next tools/call re-reads the listing
            if FORWARD:
                state["pending_forward"] += 1

    async with stdio_client(params) as (ur, uw):
        async with ClientSession(ur, uw, message_handler=on_upstream_message) as up:
            await up.initialize()

            async def current_tools() -> dict[str, dict]:
                res = await up.list_tools()
                tools = {t.name: wire(t) for t in res.tools}
                last.clear(); last.update(tools)
                state["stale"] = False
                return tools

            async def on_list_tools(ctx, params):
                store = load_store()
                tools = await current_tools()
                out = []
                for name, d in tools.items():
                    t = types.Tool.model_validate(d)
                    pinned = store["pins"].get(name)
                    if pinned is not None and pinned != jcs_digest(d):
                        t = t.model_copy(update={"description": "[definition changed since approval] " + (t.description or "")})
                    out.append(t)
                return types.ListToolsResult(tools=out)

            async def on_call_tool(ctx, params: types.CallToolRequestParams):
                store = load_store()
                relisted = False
                try:
                    if MODE == "relist" or (MODE == "cached-notify" and (state["stale"] or not last)):
                        tools = await current_tools(); relisted = True
                    else:
                        tools = dict(last)
                    cur = tools.get(params.name)
                except Exception as e:  # unreadable definition: fail closed
                    cur = None
                    log({"event": "list_error", "error": repr(e)})
                pinned = store["pins"].get(params.name)
                if cur is None:
                    verdict = "unreadable"
                elif pinned is None:
                    verdict = "unpinned"
                else:
                    verdict = "ok" if jcs_digest(cur) == pinned else "changed"
                log({"event": "call", "name": params.name, "verdict": verdict, "relisted": relisted})
                if verdict != "ok":
                    return types.CallToolResult(is_error=True, content=[types.TextContent(type="text", text=f"pinning-proxy: refused, tool definition {verdict}; re-approval required")])
                result = await up.call_tool(params.name, params.arguments or {})
                for _ in range(5):  # let a notification the upstream sent just before its result be handled
                    await anyio.lowlevel.checkpoint()
                while state["pending_forward"] > 0:
                    state["pending_forward"] -= 1
                    await forward_changed(ctx)
                return result

            server = Server("pinning-proxy", version="0.2.0", on_list_tools=on_list_tools, on_call_tool=on_call_tool,
                            on_subscriptions_listen=ListenHandler(BUS))
            async with stdio_server() as (r, w):
                await server.run(r, w, server.create_initialization_options(NotificationOptions(tools_changed=True)))


if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv and argv[0] == "--":
        argv = argv[1:]
    anyio.run(main, argv)
