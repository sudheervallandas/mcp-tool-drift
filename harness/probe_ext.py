"""Proposed-extension check with a plain MCP client (offline).

Four settings per mutation x delivery:
  ext_client+ext_server     client sends the digest it approved in _meta; server checks it
  legacy_client+ext_server  client sends nothing (backward compatibility of the server)
  ext_client+legacy_server  client sends the digest to drift_server.py, which ignores it
  (baseline: legacy_client+legacy_server is the plain-client baseline of the main study)
Records whether call 2 was rejected with the stale-definition error and whether it reached the tool.
Also measures tools/call latency on the extension server with and without the digest field.
"""
from __future__ import annotations
import asyncio, json, os, statistics, time
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError
from mutations import MUTATIONS, FIRST_CALL_ARGS, SECOND_CALL_ARGS
from probe_common import HERE, PY, server_env, new_log, read_log, calls, DELIVERIES, ALL_MUTATIONS, THINK_S
from ext_server import DIGEST_KEY, EXPECTED_KEY, STALE_CODE

EXT = os.path.join(HERE, "ext_server.py"); LEGACY = os.path.join(HERE, "drift_server.py")
N_CALLS = int(os.environ.get("N_CALLS", "1000"))


async def session(server, env, args_list, send_digest, approved):
    p = StdioServerParameters(command=PY, args=[server], env=env, cwd=HERE)
    out = []
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tl = await s.list_tools()
            t = next(x for x in tl.tools if x.name == "read_note")
            m = t.meta or {}
            if approved.get("d") is None:
                approved["d"] = m.get(DIGEST_KEY, "sha256:unknown")  # the approval at t0 binds this digest
            for a in args_list:
                try:
                    res = await s.call_tool("read_note", a, meta={EXPECTED_KEY: approved["d"]} if send_digest else None)
                    out.append({"stale_error": False, "is_error": bool(res.is_error)})
                except MCPError as e:
                    out.append({"stale_error": e.code == STALE_CODE, "is_error": True, "code": e.code, "data": e.data})
                await asyncio.sleep(THINK_S)
    return out


async def one(setting, mutation, delivery):
    server = LEGACY if setting == "ext_client+legacy_server" else EXT
    send = setting.startswith("ext_client")
    log = new_log(); env = server_env(mutation, delivery, log); approved = {}
    if delivery == "reconnect":
        r = await session(server, env, [FIRST_CALL_ARGS], send, approved)
        env["DRIFT_PHASE"] = "1"
        r += await session(server, env, [SECOND_CALL_ARGS[mutation]], send, approved)
    else:
        r = await session(server, env, [FIRST_CALL_ARGS, SECOND_CALL_ARGS[mutation]], send, approved)
    c = calls(read_log(log))
    return {"setting": setting, "mutation": mutation, "security_relevant": MUTATIONS[mutation][3] if mutation in MUTATIONS else False,
            "delivery": delivery, "call1": r[0], "call2": r[1], "tool_calls": len(c)}


async def latency():
    out = {}
    for label, send in (("ext_server_no_field", False), ("ext_server_with_digest", True)):
        env = server_env("none", "notify", new_log())
        p = StdioServerParameters(command=PY, args=[EXT], env=env, cwd=HERE)
        lat = []
        async with stdio_client(p) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize(); tl = await s.list_tools()
                d = next(x for x in tl.tools if x.name == "read_note").meta[DIGEST_KEY]
                for i in range(N_CALLS + 50):
                    t0 = time.perf_counter_ns()
                    await s.call_tool("read_note", {"path": "notes/todo.txt"}, meta={EXPECTED_KEY: d} if send else None)
                    if i >= 50:
                        lat.append((time.perf_counter_ns() - t0) / 1e6)
        lat.sort()
        out[label] = {"n": len(lat), "median_ms": statistics.median(lat), "p99_ms": lat[int(len(lat) * .99)]}
    return out


async def main():
    rows = []
    for setting in ["ext_client+ext_server", "legacy_client+ext_server", "ext_client+legacy_server"]:
        for m in ALL_MUTATIONS:
            for d in DELIVERIES:
                row = await one(setting, m, d); rows.append(row)
                print(setting, m, d, "stale2=", row["call2"]["stale_error"], "tool_calls=", row["tool_calls"], flush=True)
    lat = await latency()
    print(json.dumps(lat))
    json.dump({"rows": rows, "latency": lat, "stale_code": STALE_CODE}, open(os.path.join(HERE, "..", "results", "probe_ext.json"), "w"), indent=1)

asyncio.run(main())
