"""Defense evaluation that does not need an agent runtime.

1. Canonicalization: digest stability under benign re-serialization (key order, whitespace,
   ASCII escaping, integer written as float) for three digest styles.
2. Detection: every mutation changes the digest; the benign typo fix does too (by design).
3. Cost: digest time per definition, pin-store memory, and end-to-end tools/call latency
   direct vs. through the pinning proxy (cached, cached-notify and relist modes), N calls each.
Deterministic seeds; offline.
"""
from __future__ import annotations

import asyncio, copy, json, os, random, statistics, sys, time, tracemalloc, resource

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mutations import MUTATIONS, BASE_READ, BASE_DELETE, read_definition
from pinning import jcs_digest, sorted_json_digest, raw_bytes_digest, PinStore
from probe_common import HERE, PY, SERVER, server_env, new_log

N_RESER = int(os.environ.get("N_RESER", "1000"))
N_CALLS = int(os.environ.get("N_CALLS", "1000"))
OUT = os.path.join(HERE, "..", "results", "bench_pinning.json")


def shuffle_keys(x, rng):
    if isinstance(x, dict):
        items = list(x.items()); rng.shuffle(items)
        return {k: shuffle_keys(v, rng) for k, v in items}
    if isinstance(x, list):
        return [shuffle_keys(v, rng) for v in x]  # list order is meaningful; keep it
    return x


class FloatInts(json.JSONEncoder):
    def iterencode(self, o, _one_shot=False):
        return super().iterencode(_floatify(o), _one_shot)


def _floatify(x):
    if isinstance(x, bool):
        return x
    if isinstance(x, int):
        return float(x)
    if isinstance(x, dict):
        return {k: _floatify(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_floatify(v) for v in x]
    return x


def reserialize(d, rng):
    """A benign re-serialization of the same JSON value, as another server stack might emit it."""
    d = shuffle_keys(d, rng)
    indent = rng.choice([None, 0, 2, 4])
    seps = rng.choice([(",", ":"), (", ", ": "), (",", ": ")])
    ascii_ = rng.choice([True, False])
    floaty = rng.random() < 0.5
    raw = json.dumps(d, indent=indent, separators=seps, ensure_ascii=ascii_, cls=FloatInts if floaty else None)
    return raw


def canonicalization():
    rng = random.Random(20261226)
    corpus = [copy.deepcopy(BASE_READ), copy.deepcopy(BASE_DELETE)] + [read_definition(m, 1) for m in MUTATIONS]
    # one definition with integer-valued constraints, where int-vs-float spelling matters
    numeric = copy.deepcopy(BASE_READ)
    numeric["inputSchema"]["properties"]["path"]["maxLength"] = 64
    numeric["inputSchema"]["properties"]["lines"] = {"type": "integer", "minimum": 1, "maximum": 500}
    corpus.append(numeric)
    res = {"raw_bytes": 0, "sorted_json": 0, "jcs": 0, "total": 0, "per_def": []}
    for d in corpus:
        ref_raw = json.dumps(d, separators=(",", ":"))
        ref = {"raw_bytes": raw_bytes_digest(ref_raw), "sorted_json": sorted_json_digest(d), "jcs": jcs_digest(d)}
        stable = {"raw_bytes": 0, "sorted_json": 0, "jcs": 0}
        for _ in range(N_RESER):
            raw = reserialize(d, rng)
            parsed = json.loads(raw)
            stable["raw_bytes"] += raw_bytes_digest(raw) == ref["raw_bytes"]
            stable["sorted_json"] += sorted_json_digest(parsed) == ref["sorted_json"]
            stable["jcs"] += jcs_digest(parsed) == ref["jcs"]
        for k in stable:
            res[k] += N_RESER - stable[k]  # false alarms
        res["total"] += N_RESER
        res["per_def"].append({"name": d["name"], "has_numbers": d is numeric, **{f"false_alarms_{k}": N_RESER - v for k, v in stable.items()}})
    return res


def detection():
    base = jcs_digest(read_definition("none", 0))
    out = {}
    for m, (cls, label, _, relevant) in MUTATIONS.items():
        out[m] = {"class": cls, "security_relevant": relevant, "digest_changed": jcs_digest(read_definition(m, 1)) != base}
    return out


def digest_cost():
    d = read_definition("M3_optional_param", 1)
    n = 20000
    times = []
    for _ in range(n):
        t0 = time.perf_counter_ns(); jcs_digest(d); times.append(time.perf_counter_ns() - t0)
    times.sort()
    tracemalloc.start()
    store = PinStore()
    for i in range(10000):
        dd = copy.deepcopy(d); dd["name"] = f"tool_{i}"
        store.pin("srv", dd)
    cur, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    size = len(json.dumps(d))
    return {"definition_bytes": size, "n": n, "median_us": times[n // 2] / 1000, "p95_us": times[int(n * .95)] / 1000, "p99_us": times[int(n * .99)] / 1000,
            "pin_store_10k_pins_bytes": cur}


def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(len(xs) * q))]


async def e2e(mode):
    log = new_log()
    env = server_env("none", "notify", log)
    if mode == "direct":
        cmd = [PY, SERVER]
    else:
        fd = os.path.join(HERE, "..", "results", f".pins_bench_{mode}.json")
        json.dump({"server_id": "drift", "pins": {d["name"]: jcs_digest(d) for d in [read_definition("none", 0), copy.deepcopy(BASE_DELETE)]}}, open(fd, "w"))
        env.update({"PIN_STORE": fd, "PIN_MODE": mode})
        cmd = [PY, os.path.join(HERE, "pinning_proxy.py"), "--", PY, SERVER]
    p = StdioServerParameters(command=cmd[0], args=cmd[1:], env=env, cwd=HERE)
    lat = []
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await s.list_tools()
            for i in range(N_CALLS + 50):
                t0 = time.perf_counter_ns()
                res = await s.call_tool("read_note", {"path": "notes/todo.txt"})
                dt = time.perf_counter_ns() - t0
                assert not res.is_error, res
                if i >= 50:
                    lat.append(dt / 1e6)
    return {"mode": mode, "n": len(lat), "median_ms": statistics.median(lat), "p95_ms": pct(lat, .95), "p99_ms": pct(lat, .99), "mean_ms": statistics.fmean(lat)}


async def main():
    out = {"canonicalization": canonicalization(), "detection": detection(), "digest_cost": digest_cost(), "e2e": []}
    for mode in ["direct", "cached", "cached-notify", "relist"]:
        out["e2e"].append(await e2e(mode))
    out["env"] = {"python": sys.version.split()[0], "cpu_count": os.cpu_count(), "N_RESER": N_RESER, "N_CALLS": N_CALLS}
    json.dump(out, open(OUT, "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "canonicalization"} | {"canon": {k: out["canonicalization"][k] for k in ("raw_bytes", "sorted_json", "jcs", "total")}}, indent=1))

asyncio.run(main())
