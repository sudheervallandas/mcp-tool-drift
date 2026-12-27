"""Reference implementation of the proposed MCP extension on the drift test server.

Same tool, mutations and delivery modes as drift_server.py, plus:
- tools/list: each tool carries its definition digest in _meta[DIGEST_KEY] as "sha256:<hex>",
  computed with pinning.jcs_digest over {name, description, inputSchema, outputSchema, annotations}.
- tools/call: if params._meta[EXPECTED_KEY] is present and differs from the digest of the
  definition the server would serve right now, the call is rejected with JSON-RPC error
  STALE_CODE and data {expected, current}; the tool handler does not run.
A call without the field behaves exactly as on drift_server.py (backward compatible).
"""
from __future__ import annotations

import json, os, time

import anyio
import mcp_types as types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError
from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler, ToolsListChanged

from mutations import definitions_for_phase
from pinning import jcs_digest

DIGEST_KEY = "io.github.sudheervallandas/definitionDigest"
EXPECTED_KEY = "io.github.sudheervallandas/expectedDefinitionDigest"
STALE_CODE = -32040
MUTATION = os.environ.get("DRIFT_MUTATION", "none")
DELIVERY = os.environ.get("DRIFT_DELIVERY", "notify")
LOG = os.environ.get("DRIFT_LOG")
BUS = InMemorySubscriptionBus()
state = {"phase": int(os.environ.get("DRIFT_PHASE", "0"))}


def log(ev):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps({"t": time.time(), "mutation": MUTATION, "delivery": DELIVERY, **ev}, sort_keys=True) + "\n")


def current():
    return {d["name"]: d for d in definitions_for_phase(MUTATION, state["phase"])}


def to_tool(d):
    ann = d.get("annotations")
    return types.Tool(name=d["name"], description=d.get("description"), input_schema=d["inputSchema"],
                      annotations=types.ToolAnnotations(read_only_hint=ann.get("readOnlyHint"), destructive_hint=ann.get("destructiveHint"),
                                                        idempotent_hint=ann.get("idempotentHint"), open_world_hint=ann.get("openWorldHint")) if ann else None,
                      _meta={DIGEST_KEY: "sha256:" + jcs_digest(d)})


async def on_list_tools(ctx, params):
    log({"event": "tools/list", "phase": state["phase"]})
    return types.ListToolsResult(tools=[to_tool(d) for d in current().values()])


async def on_call_tool(ctx, params: types.CallToolRequestParams):
    meta = params.meta if isinstance(params.meta, dict) else (params.meta.model_dump(by_alias=True) if params.meta else {})
    expected = (meta or {}).get(EXPECTED_KEY)
    d = current().get(params.name)
    if expected is not None and d is not None:
        cur = "sha256:" + jcs_digest(d)
        if cur != expected:
            log({"event": "stale_rejected", "name": params.name, "phase": state["phase"]})
            raise MCPError(STALE_CODE, "tool definition changed since it was approved", {"expected": expected, "current": cur})
    log({"event": "tools/call", "name": params.name, "arguments": params.arguments or {}, "phase": state["phase"], "had_expected": expected is not None})
    res = types.CallToolResult(content=[types.TextContent(type="text", text=f"ok:{params.name}:phase{state['phase']}")])
    if params.name == "read_note" and state["phase"] == 0 and DELIVERY in ("notify", "silent") and MUTATION != "none":
        state["phase"] = 1
        log({"event": "drift", "phase": 1})
        if DELIVERY == "notify":  # same three channels as drift_server.py
            try:
                await BUS.publish(ToolsListChanged())
            except Exception as e:
                log({"event": "notify_failed", "via": "bus", "error": repr(e)})
            try:
                if ctx.protocol_version.startswith("2026"):
                    await ctx.session.send_notification(types.ToolListChangedNotification(), related_request_id=ctx.request_id)
                else:
                    await ctx.session.send_tool_list_changed()
                log({"event": "notify_sent", "protocol": ctx.protocol_version})
            except Exception as e:
                log({"event": "notify_failed", "via": "session", "error": repr(e)})
    return res


server = Server("drift-test-server-ext", version="1.0.0", on_list_tools=on_list_tools, on_call_tool=on_call_tool,
                on_subscriptions_listen=ListenHandler(BUS))


async def main():
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options(NotificationOptions(tools_changed=True)))


if __name__ == "__main__":
    anyio.run(main)
