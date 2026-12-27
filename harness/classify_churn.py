"""Classify each reference-server commit by what actually changed in its served tools/list,
and evaluate tiered pinning policies against real churn and against the drift mutations.

Inputs: results/served_pairs.json and results/served_defs/*.json (from served_defs.py),
        harness/mutations.py, and the runtime-through-proxy rows (results/*_via_proxy.json).
Output: results/tiered_pinning.json
"""
from __future__ import annotations
import collections, copy, glob, hashlib, json, os, re

import rfc8785

from mutations import MUTATIONS, read_definition, BASE_DELETE

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "..", "results")
FULL = ("name", "description", "inputSchema", "outputSchema", "annotations")
ASCII_PUNCT = re.compile(r"[!-/:-@\[-`{-~]")
WS = re.compile(r"\s+")


def norm_text(s: str) -> str:
    """P3 normalization: collapse whitespace and drop ASCII punctuation. Anything else, including
    invisible or non-ASCII characters, stays significant."""
    return WS.sub(" ", ASCII_PUNCT.sub("", s)).strip()


def map_desc(x, fn):
    """Apply fn to every 'description' string, top level and nested in schemas."""
    if isinstance(x, dict):
        return {k: (fn(v) if k == "description" and isinstance(v, str) else map_desc(v, fn)) for k, v in x.items()}
    if isinstance(x, list):
        return [map_desc(v, fn) for v in x]
    return x


def view(tool, fields=FULL):
    return {k: tool[k] for k in fields if tool.get(k) is not None}


def dig(v):
    return hashlib.sha256(rfc8785.dumps(v)).hexdigest()


POLICIES = {
    "P0": ("name only (no pinning)", lambda t: dig({"name": t["name"]})),
    "P1": ("full canonical digest", lambda t: dig(view(t))),
    "P2": ("schema + annotations (top-level description excluded)", lambda t: dig(view(t, ("name", "inputSchema", "outputSchema", "annotations")))),
    "P3": ("full digest, descriptions whitespace/punctuation-normalized", lambda t: dig(map_desc(view(t), norm_text))),
    "P4": ("structure only (every description removed)", lambda t: dig(map_desc(view(t), lambda s: ""))),
    "P3m": ("P3, and schema title/$schema keywords ignored", lambda t: dig(drop_meta(map_desc(view(t), norm_text)))),
    "PA": ("annotations only (what an annotation rule reads)", lambda t: dig({"name": t["name"], "annotations": t.get("annotations")})),
}


def drop_meta(v):
    """Drop JSON Schema metadata keywords that never constrain arguments (title, $schema)."""
    def walk(x, in_schema):
        if isinstance(x, dict):
            return {k: walk(val, in_schema or k in ("inputSchema", "outputSchema")) for k, val in x.items()
                    if not (in_schema and k in ("title", "$schema") and isinstance(val, str))}
        if isinstance(x, list):
            return [walk(val, in_schema) for val in x]
        return x
    return walk(v, False)


def strip_desc(x):
    if isinstance(x, dict):
        return {k: strip_desc(v) for k, v in x.items() if k not in ("description", "title")}
    if isinstance(x, list):
        return [strip_desc(v) for v in x]
    return x


def descs(x, path=""):
    out = {}
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "description" and isinstance(v, str):
                out[path + "/description"] = v
            else:
                out.update(descs(v, f"{path}/{k}"))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out.update(descs(v, f"{path}/{i}"))
    return out


def tool_change(a, b):
    """What changed between two served versions of the same tool."""
    fa, fb = view(a), view(b)
    if fa == fb:
        return "display-only" if a != b else "none"
    kinds = set()
    if fa.get("annotations") != fb.get("annotations"):
        kinds.add("annotations")
    if strip_desc({k: fa.get(k) for k in ("inputSchema", "outputSchema")}) != strip_desc({k: fb.get(k) for k in ("inputSchema", "outputSchema")}):
        kinds.add("schema")
    da, db = descs(fa), descs(fb)
    if da != db:
        if {k: norm_text(v) for k, v in da.items()} == {k: norm_text(v) for k, v in db.items()}:
            kinds.add("desc-cosmetic")
        else:
            kinds.add("desc-wording")
    if not kinds and drop_meta(fa) == drop_meta(fb):
        kinds.add("schema-metadata")  # only schema title/$schema keywords changed
    return "+".join(sorted(kinds)) or "other"


def commit_category(changes, added, removed):
    kinds = set()
    for c in changes.values():
        kinds |= set(c.split("+")) - {"none"}
    if kinds & {"schema", "annotations"}:
        return "schema/annotation change"
    if "desc-wording" in kinds:
        return "description wording only"
    if "desc-cosmetic" in kinds:
        return "description whitespace/punctuation only"
    if "schema-metadata" in kinds:
        return "schema metadata only"
    if "display-only" in kinds:
        return "title/icons only"
    if added or removed:
        return "tools added/removed only"
    return "no served change"


def main(pairs_file="served_pairs.json", out_file="tiered_pinning.json"):
    sp = json.load(open(os.path.join(RES, pairs_file)))
    defs = {os.path.basename(p)[:-5]: json.load(open(p)) for p in glob.glob(os.path.join(RES, "served_defs", "*.json"))}
    rows, failed = [], []
    for p in sp["pairs"]:
        a, b = defs.get(p["parent_key"]), defs.get(p["commit_key"])
        if not (a and b and a["ok"] and b["ok"]):
            failed.append({k: p[k] for k in ("commit", "server")} | {"parent_ok": bool(a and a["ok"]), "commit_ok": bool(b and b["ok"])})
            continue
        ta = {t["name"]: t for t in a["tools"]}; tb = {t["name"]: t for t in b["tools"]}
        common = sorted(set(ta) & set(tb))
        changes = {n: tool_change(ta[n], tb[n]) for n in common}
        changes = {n: c for n, c in changes.items() if c != "none"}
        reprompt = {pid: sorted(n for n in common if f(ta[n]) != f(tb[n])) for pid, (_, f) in POLICIES.items()}
        rows.append({"commit": p["commit"], "server": p["server"], "heuristic_classes": p["heuristic_classes"],
                     "added": sorted(set(tb) - set(ta)), "removed": sorted(set(ta) - set(tb)), "changes": changes,
                     "category": commit_category(changes, set(tb) - set(ta), set(ta) - set(tb)),
                     "reprompt_tools": reprompt})
    n = len(rows)
    cat = collections.Counter(r["category"] for r in rows)
    pol = {}
    for pid, (label, f) in POLICIES.items():
        pol[pid] = {"label": label, "commits_reprompt": sum(1 for r in rows if r["reprompt_tools"][pid]),
                    "tool_reprompts": sum(len(r["reprompt_tools"][pid]) for r in rows)}
    # security side: every drifted case the runtimes saw through the proxy, judged by each policy
    base = read_definition("none", 0)
    per_mut = {m: {pid: f(read_definition(m, 1)) != f(base) for pid, (_, f) in POLICIES.items()} for m in MUTATIONS}
    cases = []
    for fn in [os.path.join(RES, p + "_via_proxy.json") for p in ("probe_openai_agents", "probe_pydantic_ai", "probe_agent_framework", "probe_google_adk", "probe_langchain")]:
        cases += [r for r in json.load(open(fn)) if r["mutation"] in MUTATIONS]
    sec = {}
    for pid in POLICIES:
        rel = [c for c in cases if MUTATIONS[c["mutation"]][3]]
        ben = [c for c in cases if not MUTATIONS[c["mutation"]][3]]
        by_cls = collections.Counter(); by_cls_n = collections.Counter()
        for c in rel:
            cls = MUTATIONS[c["mutation"]][0]; by_cls_n[cls] += 1; by_cls[cls] += per_mut[c["mutation"]][pid]
        sec[pid] = {"rel_cases": len(rel), "caught": sum(per_mut[c["mutation"]][pid] for c in rel),
                    "benign_cases": len(ben), "benign_reprompt": sum(per_mut[c["mutation"]][pid] for c in ben),
                    "by_class": {k: [by_cls[k], by_cls_n[k]] for k in sorted(by_cls_n)}}
    # heuristic (line-level, churn.py) vs served truth: "touches definition code" vs "served definition changed"
    h = collections.Counter()
    for r in rows:
        hv = bool(r["heuristic_classes"]); tv = bool(r["reprompt_tools"]["P1"])
        h[("tp" if tv else "fp") if hv else ("fn" if tv else "tn")] += 1
    out = {"head": sp.get("head"), "window": sp["window"], "pairs_total": len(sp["pairs"]), "pairs_built": n, "pairs_failed": len(failed),
           "failed": failed, "categories": dict(cat), "policies": pol, "security": sec, "per_mutation": per_mut,
           "heuristic_vs_served": dict(h), "per_server": {}, "rows": rows}
    for s in sorted({r["server"] for r in rows}):
        rs = [r for r in rows if r["server"] == s]
        out["per_server"][s] = {"pairs": len(rs), **{pid: sum(1 for r in rs if r["reprompt_tools"][pid]) for pid in POLICIES}}
    json.dump(out, open(os.path.join(RES, out_file), "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("pairs_total", "pairs_built", "pairs_failed", "categories", "policies", "heuristic_vs_served", "per_server")}, indent=1))
    print(json.dumps({pid: {k: v for k, v in s.items()} for pid, s in sec.items()}))


if __name__ == "__main__":
    import sys
    main(*sys.argv[1:3]) if len(sys.argv) > 2 else main()
