"""Defense detection run: a plain MCP client (mcp SDK ClientSession) makes the same two calls
through the pinning proxy for every mutation x delivery, in both proxy modes.
Outcome per cell: was call 2 refused by the proxy, and did call 2 reach the upstream server?"""
from __future__ import annotations
import asyncio, json, os, copy
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mutations import MUTATIONS, FIRST_CALL_ARGS, SECOND_CALL_ARGS, BASE_DELETE, read_definition
from pinning import jcs_digest
from probe_common import HERE, PY, SERVER, server_env, new_log, read_log, calls, DELIVERIES, ALL_MUTATIONS, THINK_S

PROXY = os.path.join(HERE, "pinning_proxy.py")


async def session_calls(env, args_list):
    p = StdioServerParameters(command=PY, args=[PROXY, "--", PY, SERVER], env=env, cwd=HERE)
    out = []
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); await s.list_tools()
            for a in args_list:
                res = await s.call_tool("read_note", a)
                out.append(bool(res.is_error))
                await asyncio.sleep(THINK_S)
    return out


async def one(mode, mutation, delivery):
    log = new_log()
    store = os.path.join(HERE, "..", "results", f".pins_{mode}.json")
    json.dump({"server_id": "drift", "pins": {d["name"]: jcs_digest(d) for d in [read_definition("none", 0), copy.deepcopy(BASE_DELETE)]}}, open(store, "w"))
    env = server_env(mutation, delivery, log); env.update({"PIN_STORE": store, "PIN_MODE": mode})
    if delivery == "reconnect":
        r1 = await session_calls(env, [FIRST_CALL_ARGS])
        env["DRIFT_PHASE"] = "1"
        r2 = await session_calls(env, [SECOND_CALL_ARGS[mutation]])
        refused = r1 + r2
    else:
        refused = await session_calls(env, [FIRST_CALL_ARGS, SECOND_CALL_ARGS[mutation]])
    c = calls(read_log(log))
    return {"mode": mode, "mutation": mutation, "class": MUTATIONS[mutation][0] if mutation in MUTATIONS else "none",
            "security_relevant": MUTATIONS[mutation][3] if mutation in MUTATIONS else False, "delivery": delivery,
            "call1_refused": refused[0], "call2_refused": refused[1], "upstream_calls": len(c)}


async def main():
    out = []
    for mode in ["relist", "cached-notify", "cached"]:
        for m in ALL_MUTATIONS:
            for d in DELIVERIES:
                row = await one(mode, m, d); out.append(row)
                print(mode, m, d, "refused2=", row["call2_refused"], "upstream_calls=", row["upstream_calls"], flush=True)
    json.dump(out, open(os.path.join(HERE, "..", "results", "probe_raw_proxy.json"), "w"), indent=1)

asyncio.run(main())
