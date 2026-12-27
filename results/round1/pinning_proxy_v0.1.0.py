"""MCP stdio proxy that enforces tool-definition pinning in front of one upstream server.

Run as: python pinning_proxy.py -- <upstream command...>
Env:
  PIN_STORE   JSON file with {"server_id": ..., "pins": {tool_name: digest}}; created on first use
  PIN_MODE    'relist' (default): re-read the upstream tools/list before every tools/call, so
              silent drift is caught; 'cached': compare against the last listing the proxy saw.
  PIN_LOG     optional JSONL log of decisions

Behaviour:
- tools/list is forwarded. Tools whose digest differs from their pin are still listed, with
  the description prefixed by a short notice, so a host can show them as changed.
- tools/call: the proxy reads the current definition (per PIN_MODE). If it matches the pin,
  the call is forwarded. If it is unpinned, changed, or unreadable, the call is refused with
  an error result and nothing reaches the upstream server. Pinning a new digest is an
  explicit operator action (pin_tool.py), standing in for the host's re-approval prompt.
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

from pinning import jcs_digest

STORE = os.environ.get("PIN_STORE", "pins.json")
MODE = os.environ.get("PIN_MODE", "relist")
LOG = os.environ.get("PIN_LOG")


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
            f.write(json.dumps({"t": time.time(), **ev}, sort_keys=True) + "\n")


async def main(upstream: list[str]) -> None:
    params = StdioServerParameters(command=upstream[0], args=upstream[1:], env=dict(os.environ))
    async with stdio_client(params) as (ur, uw):
        async with ClientSession(ur, uw) as up:
            await up.initialize()
            last: dict[str, dict] = {}

            async def current_tools() -> dict[str, dict]:
                res = await up.list_tools()
                tools = {t.name: wire(t) for t in res.tools}
                last.clear(); last.update(tools)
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
                try:
                    tools = await current_tools() if MODE == "relist" else dict(last)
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
                log({"event": "call", "name": params.name, "verdict": verdict})
                if verdict != "ok":
                    return types.CallToolResult(is_error=True, content=[types.TextContent(type="text", text=f"pinning-proxy: refused, tool definition {verdict}; re-approval required")])
                return await up.call_tool(params.name, params.arguments or {})

            server = Server("pinning-proxy", version="0.1.0", on_list_tools=on_list_tools, on_call_tool=on_call_tool)
            async with stdio_server() as (r, w):
                await server.run(r, w, server.create_initialization_options(NotificationOptions(tools_changed=True)))


if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv and argv[0] == "--":
        argv = argv[1:]
    anyio.run(main, argv)
