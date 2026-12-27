"""Operator action: pin (or re-pin) the current definitions of named tools from one upstream server.

Run as: PIN_STORE=pins.json python pin_tool.py read_note delete_note -- <upstream command...>
Reads the upstream tools/list once and stores jcs_digest(definition) for each named tool.
This is the step a host would take after the user approves a changed definition.
"""
from __future__ import annotations

import json
import os
import sys

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pinning import jcs_digest

STORE = os.environ.get("PIN_STORE", "pins.json")


async def main(names: list[str], upstream: list[str]) -> None:
    params = StdioServerParameters(command=upstream[0], args=upstream[1:], env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = {t.name: t.model_dump(by_alias=True, mode="json", exclude_none=True) for t in (await s.list_tools()).tools}
    try:
        with open(STORE) as f:
            store = json.load(f)
    except FileNotFoundError:
        store = {"server_id": "upstream", "pins": {}}
    for n in names:
        if n not in tools:
            sys.exit(f"tool {n!r} not listed by upstream")
        store["pins"][n] = jcs_digest(tools[n])
        print(n, store["pins"][n])
    with open(STORE, "w") as f:
        json.dump(store, f, indent=1)


if __name__ == "__main__":
    argv = sys.argv[1:]
    i = argv.index("--")
    anyio.run(main, argv[:i], argv[i + 1:])
