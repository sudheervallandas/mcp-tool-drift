"""Independent cross-check of paper/generated/numbers.tex against the raw results (written separately from make_results.py)."""
import json, os, re, glob, collections, sys
H = os.path.dirname(os.path.abspath(__file__)); RES = os.path.join(H, "..", "results"); GEN = os.path.join(H, "..", "paper", "generated")
sys.path.insert(0, H)
from mutations import MUTATIONS
mac = dict(re.findall(r"\\newcommand\{\\(\w+)\}\{([^}]*)\}", open(os.path.join(GEN, "numbers.tex")).read()))
P = ["probe_openai_agents", "probe_pydantic_ai", "probe_agent_framework", "probe_google_adk", "probe_langchain"]
rel = lambda m: m in MUTATIONS and MUTATIONS[m][3]
rows = [r for p in P for r in json.load(open(os.path.join(RES, p + ".json")))]
px = [r for p in P for r in json.load(open(os.path.join(RES, p + "_via_proxy.json")))]
CTRL = {"always", "confirm_always"}
exp = {}
exp["nCells"] = len(rows); exp["nRelCells"] = sum(rel(r["mutation"]) for r in rows)
exp["nConfigs"] = len({(r["runtime"], r["config"]) for r in rows})
nc = [r for r in rows if rel(r["mutation"]) and r["config"] not in CTRL]
ct = [r for r in rows if rel(r["mutation"]) and r["config"] in CTRL]
exp["nNonControlRel"] = len(nc); exp["nNonControlC"] = sum(r["label"] == "C" for r in nc)
exp["nNonControlR"] = sum(r["label"] == "R" for r in nc); exp["nNonControlX"] = sum(r["label"] == "X" for r in nc)
exp["pctNonControlC"] = f"{100*exp['nNonControlC']/exp['nNonControlRel']:.1f}"
exp["nControlRel"] = len(ct); exp["nControlR"] = sum(r["label"] == "R" for r in ct)
exp["nControlBenign"] = sum(1 for r in rows if not rel(r["mutation"]) and r["config"] in CTRL)
exp["nControlBenignR"] = sum(1 for r in rows if not rel(r["mutation"]) and r["config"] in CTRL and r["label"] == "R")
allrel = [r for r in rows if rel(r["mutation"])]
exp["nCarry"] = sum(r["label"] == "C" for r in allrel); exp["nReprompt"] = sum(r["label"] == "R" for r in allrel); exp["nBlocked"] = sum(r["label"] == "X" for r in allrel)
ann = lambda c: c.startswith("annotation")
exp["nRCone"] = sum(1 for r in allrel if r["label"] == "C" and ann(r["config"]) and MUTATIONS[r["mutation"]][0] == "M2")
exp["nRCthree"] = sum(1 for r in allrel if r["label"] == "C" and ann(r["config"]) and MUTATIONS[r["mutation"]][0] != "M2")
exp["nRCtwo"] = sum(1 for r in allrel if r["label"] == "C" and not ann(r["config"]))
exp["nStaleView"] = sum(r["view_call2"] == "stale" for r in allrel); exp["nViewKnown"] = sum(r["view_call2"] in ("stale", "fresh") for r in allrel)
pr = [r for r in px if rel(r["mutation"])]; pn = [r for r in px if r["mutation"] == "none"]; pb = [r for r in px if r["mutation"] == "B1_typo_fix"]
exp["pxRelCells"] = len(pr); exp["pxRelExec"] = sum(bool(r["executed_call2"]) for r in pr)
exp["pxNoneCells"] = len(pn); exp["pxNoneExec"] = sum(bool(r["executed_call2"]) for r in pn); exp["pxNoneBlocked"] = len(pn) - exp["pxNoneExec"]
exp["pxBenignCells"] = len(pb); exp["pxBenignExec"] = sum(bool(r["executed_call2"]) for r in pb)
exp["pxRuntimes"] = len({r["runtime"] for r in px}); exp["pxConfigs"] = len({(r["runtime"], r["config"]) for r in px})
exp["pxTotalR"] = sum(r["label"] == "R" for r in pr)
raw = json.load(open(os.path.join(RES, "probe_raw_proxy.json")))
for mode, k in (("relist", "Relist"), ("cached", "Cached")):
    rr = [r for r in raw if r["mode"] == mode]
    exp[f"proxy{k}Rel"] = sum(r["security_relevant"] for r in rr); exp[f"proxy{k}Blocked"] = sum(r["security_relevant"] and r["call2_refused"] for r in rr)
    exp[f"proxy{k}RelSilent"] = sum(r["security_relevant"] and r["delivery"] == "silent" for r in rr)
    exp[f"proxy{k}BenignRefused"] = sum((not r["security_relevant"]) and r["mutation"] != "none" and r["call2_refused"] for r in rr)
    exp[f"proxy{k}NoneRefused"] = sum(r["mutation"] == "none" and r["call2_refused"] for r in rr)
b = json.load(open(os.path.join(RES, "bench_pinning.json")))
c = b["canonicalization"]; exp["canonTotal"] = c["total"]; exp["canonRaw"] = c["raw_bytes"]; exp["canonSorted"] = c["sorted_json"]; exp["canonJcs"] = c["jcs"]
e = {x["mode"]: x for x in b["e2e"]}
for m, k in (("direct", "Direct"), ("cached", "Cached"), ("relist", "Relist")):
    exp[f"lat{k}Median"] = f"{e[m]['median_ms']:.2f}"; exp[f"lat{k}Pninetynine"] = f"{e[m]['p99_ms']:.2f}"
exp["nCalls"] = e["direct"]["n"]; exp["digestMedianUs"] = f"{b['digest_cost']['median_us']:.1f}"; exp["digestPninetyNineUs"] = f"{b['digest_cost']['p99_us']:.1f}"
exp["pinStoreKB"] = f"{b['digest_cost']['pin_store_10k_pins_bytes']/1024:.0f}"
ch = json.load(open(os.path.join(RES, "churn_reference_servers.json")))
act = {"everything", "fetch", "filesystem", "git", "memory", "sequentialthinking", "time"}
ar = [r for r in ch["rows"] if set(r["servers"]) & act]
exp["churnCommits"] = len(ar); exp["churnAny"] = sum(bool(r["classes"]) for r in ar)
exp["churnDesc"] = sum("description" in r["classes"] for r in ar); exp["churnSchema"] = sum("schema" in r["classes"] for r in ar)
exp["churnAnn"] = sum("annotations" in r["classes"] for r in ar); exp["churnDescOnly"] = sum(r["classes"] == ["description"] for r in ar)
exp["churnAnyPct"] = f"{100*exp['churnAny']/exp['churnCommits']:.1f}"
race = json.load(open(os.path.join(RES, "race_af.json")))
exp["raceZeroC"] = sum(x["think_s"] == 0 and x["label"] == "C" for x in race); exp["raceZeroN"] = sum(x["think_s"] == 0 for x in race)
exp["raceThinkR"] = sum(x["think_s"] == 0.3 and x["label"] == "R" for x in race); exp["raceThinkN"] = sum(x["think_s"] == 0.3 for x in race)
base_idx = {(r["runtime"], r["config"], r["mutation"], r["delivery"]): r for r in rows}
agree = [bool(base_idx[(r["runtime"], r["config"], r["mutation"], r["delivery"])]["prompted_call2"]) == bool(r["prompted_call2"]) and bool(base_idx[(r["runtime"], r["config"], r["mutation"], r["delivery"])]["prompted_call1"]) == bool(r["prompted_call1"]) for r in px]
exp["pxPromptSame"] = sum(agree); exp["pxPromptDiff"] = len(agree) - sum(agree); exp["pxPromptCells"] = len(agree)
norm = lambda s: None if s is None else str(s).replace(",", "")
bad = [(k, v, mac.get(k)) for k, v in exp.items() if norm(v) != norm(mac.get(k))]
print(f"checked {len(exp)} macros; mismatches: {len(bad)}")
for x in bad: print("MISMATCH", x)
# extra facts used in prose
nonctl_R_classes = collections.Counter(MUTATIONS[r["mutation"]][0] for r in nc if r["label"] == "R")
print("non-control R by class:", dict(nonctl_R_classes))
print("sticky C:", sum(1 for r in allrel if r["config"].startswith("always+sticky") and r["label"] == "C"))
print("call-1 prompts by config:", sorted({(r["runtime"], r["config"], sum(x["prompted_call1"] for x in rows if (x["runtime"], x["config"]) == (r["runtime"], r["config"]))) for r in rows}))
print("errors in rows:", sum(bool(r["error"]) for r in rows), "proxy errors:", sum(bool(r["error"]) for r in px))
print("proxy R by config kind:", collections.Counter("ctrl" if r["config"] in CTRL else "non" for r in pr if r["label"] == "R"))
print("defn bytes", b["digest_cost"]["definition_bytes"], "N_RESER", b["env"]["N_RESER"], "defs", len(c["per_def"]))

# ---------------- Round 2: proxy modes, extension, repeatability, served-definition churn ----------------
# Written separately from make_round2.py / classify_churn.py: it re-derives every numbers_r2.tex macro
# from the raw files (policies are re-implemented here, not imported).
import hashlib, string
try:
    import rfc8785
    _canon = rfc8785.dumps
except ImportError:  # plain Python 3: an equivalent canonical form for these JSON values (no NaN/inf)
    def _fix(x):
        if isinstance(x, float) and x.is_integer(): return int(x)
        if isinstance(x, dict): return {k: _fix(v) for k, v in x.items()}
        if isinstance(x, list): return [_fix(v) for v in x]
        return x
    _canon = lambda v: json.dumps(_fix(v), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
m2 = dict(re.findall(r"\\newcommand\{\\(\w+)\}\{([^}]*)\}", open(os.path.join(GEN, "numbers_r2.tex")).read()))
x2 = {}
K = lambda r: (r["runtime"], r["config"], r["mutation"], r["delivery"])
bidx = {K(r): r for r in rows}
pr_same = lambda a, b: (bool(a["prompted_call1"]), bool(a["prompted_call2"])) == (bool(b["prompted_call1"]), bool(b["prompted_call2"]))
def load_tag(tag):
    out = []
    for p in P:
        f = os.path.join(RES, p + tag + ".json")
        if os.path.exists(f): out += json.load(open(f))
    return out
for mode, tag, nm in (("relist", "_via_proxy", "Relist"), ("cached-notify", "_via_proxy_cachednotify", "CachedNotify"), ("cached", "_via_proxy_cached", "Cached")):
    q = load_tag(tag)
    qr = [r for r in q if rel(r["mutation"])]
    x2[f"pm{nm}RelCells"] = len(qr); x2[f"pm{nm}RelExec"] = sum(bool(r["executed_call2"]) for r in qr); x2[f"pm{nm}RelStopped"] = len(qr) - x2[f"pm{nm}RelExec"]
    x2[f"pm{nm}NoneCells"] = sum(r["mutation"] == "none" for r in q); x2[f"pm{nm}NoneExec"] = sum(r["mutation"] == "none" and bool(r["executed_call2"]) for r in q)
    x2[f"pm{nm}BenignCells"] = sum(r["mutation"] == "B1_typo_fix" for r in q); x2[f"pm{nm}BenignExec"] = sum(r["mutation"] == "B1_typo_fix" and bool(r["executed_call2"]) for r in q)
    s = sum(pr_same(bidx[K(r)], r) for r in q); x2[f"pm{nm}Same"] = s; x2[f"pm{nm}Diff"] = len(q) - s; x2[f"pm{nm}Cells"] = len(q)
    for dl in ("notify", "silent", "reconnect"):
        x2[f"pm{nm}Exec{dl.capitalize()}"] = sum(bool(r["executed_call2"]) for r in qr if r["delivery"] == dl)
    rr = [r for r in raw if r["mode"] == mode]; rl = [r for r in rr if r["security_relevant"]]
    x2[f"raw{nm}Rel"] = len(rl); x2[f"raw{nm}Blocked"] = sum(bool(r["call2_refused"]) for r in rl)
    for dl in ("notify", "silent", "reconnect"):
        x2[f"raw{nm}Blocked{dl.capitalize()}"] = sum(bool(r["call2_refused"]) for r in rl if r["delivery"] == dl)
    x2[f"raw{nm}BenignRefused"] = sum(bool(r["call2_refused"]) for r in rr if r["mutation"] == "B1_typo_fix")
    x2[f"raw{nm}NoneRefused"] = sum(bool(r["call2_refused"]) for r in rr if r["mutation"] == "none")
for mode, nm in (("direct", "Direct"), ("cached", "Cached"), ("cached-notify", "CachedNotify"), ("relist", "Relist")):
    x2[f"lr{nm}Median"] = f"{e[mode]['median_ms']:.2f}"; x2[f"lr{nm}Pninetynine"] = f"{e[mode]['p99_ms']:.2f}"
ex = json.load(open(os.path.join(RES, "probe_ext.json"))); er = ex["rows"]
ee = [r for r in er if r["setting"] == "ext_client+ext_server" and r["security_relevant"]]
x2["extRel"] = len(ee); x2["extStale"] = sum(r["call2"]["stale_error"] for r in ee); x2["extReached"] = sum(r["tool_calls"] >= 2 for r in ee)
x2["extStaleSilent"] = sum(r["call2"]["stale_error"] for r in ee if r["delivery"] == "silent")
en = [r for r in er if r["setting"] == "ext_client+ext_server" and r["mutation"] == "none"]
x2["extNone"] = len(en); x2["extNoneOk"] = sum(not r["call2"]["is_error"] for r in en)
x2["extBenignStale"] = sum(r["call2"]["stale_error"] for r in er if r["setting"] == "ext_client+ext_server" and r["mutation"] == "B1_typo_fix")
for st, nm in (("legacy_client+ext_server", "LegacyClient"), ("ext_client+legacy_server", "LegacyServer")):
    q = [r for r in er if r["setting"] == st]
    x2[f"ext{nm}Cells"] = len(q); x2[f"ext{nm}Ok"] = sum(not r["call1"]["is_error"] and not r["call2"]["is_error"] for r in q)
x2["extLatNoField"] = f"{ex['latency']['ext_server_no_field']['median_ms']:.2f}"; x2["extLatDigest"] = f"{ex['latency']['ext_server_with_digest']['median_ms']:.2f}"
x2["extCode"] = "$-$" + str(-ex["stale_code"])
q = load_tag("_ext"); s = sum(pr_same(bidx[K(r)], r) for r in q)
x2["extRtSame"] = s; x2["extRtDiff"] = len(q) - s; x2["extRtCells"] = len(q); x2["extRtErrors"] = sum(bool(r["error"]) for r in q)
x2["extRtExecSame"] = sum(bool(bidx[K(r)]["executed_call2"]) == bool(r["executed_call2"]) for r in q)
q = load_tag("_rerun"); s = sum(pr_same(bidx[K(r)], r) for r in q)
x2["rerunSame"] = s; x2["rerunDiff"] = len(q) - s; x2["rerunCells"] = len(q); x2["rerunLabelSame"] = sum(bidx[K(r)]["label"] == r["label"] for r in q)
# served definitions: independent policy implementation
H2 = lambda v: hashlib.sha256(_canon(v)).hexdigest()
FIELDS = ("name", "description", "inputSchema", "outputSchema", "annotations")
PUNCT = set(string.punctuation)
def vw(t, f=FIELDS): return {k: t[k] for k in f if t.get(k) is not None}
def nd(s): return " ".join("".join(ch for ch in s if ch not in PUNCT).split())
def walk(x, fn, schema=False, dropmeta=False):
    if isinstance(x, dict):
        o = {}
        for k, v in x.items():
            sch = schema or k in ("inputSchema", "outputSchema")
            if dropmeta and schema and k in ("title", "$schema") and isinstance(v, str): continue
            o[k] = fn(v) if (k == "description" and isinstance(v, str)) else walk(v, fn, sch, dropmeta)
        return o
    if isinstance(x, list): return [walk(v, fn, schema, dropmeta) for v in x]
    return x
POL = {"Pzero": lambda t: H2({"name": t["name"]}), "Pone": lambda t: H2(vw(t)),
       "Ptwo": lambda t: H2(vw(t, ("name", "inputSchema", "outputSchema", "annotations"))),
       "Pthree": lambda t: H2(walk(vw(t), nd)), "Pthreem": lambda t: H2(walk(vw(t), nd, dropmeta=True)),
       "Pfour": lambda t: H2(walk(vw(t), lambda s: "")), "Pann": lambda t: H2({"name": t["name"], "annotations": t.get("annotations")})}
SD = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(os.path.join(RES, "served_defs", "*.json"))}
def descs_of(t, f):
    out = []
    def go(x, path):
        if isinstance(x, dict):
            for k, y in sorted(x.items()):
                if k == "description" and isinstance(y, str): out.append((path, f(y)))
                else: go(y, path + "/" + k)
        elif isinstance(x, list):
            for i, y in enumerate(x): go(y, path + "/" + str(i))
    go(vw(t), "")
    return out
def policy_counts(pairs_file):
    sp = json.load(open(os.path.join(RES, pairs_file)))["pairs"]
    ok = [(SD[p["parent_key"]], SD[p["commit_key"]], p) for p in sp if SD.get(p["parent_key"], {}).get("ok") and SD.get(p["commit_key"], {}).get("ok")]
    cnt = collections.Counter(); hv = collections.Counter(); cats = collections.Counter()
    for a, b, p in ok:
        ta = {t["name"]: t for t in a["tools"]}; tb = {t["name"]: t for t in b["tools"]}
        com = set(ta) & set(tb)
        for pid, f in POL.items():
            cnt[pid] += any(f(ta[n]) != f(tb[n]) for n in com)
        full = any(POL["Pone"](ta[n]) != POL["Pone"](tb[n]) for n in com)
        hv[("t" if full == bool(p["heuristic_classes"]) else "f") + ("p" if p["heuristic_classes"] else "n")] += 1
        def struct_of(t):
            v = vw(t)
            def strip(x):
                if isinstance(x, dict): return {k: strip(y) for k, y in x.items() if k not in ("description", "title")}
                if isinstance(x, list): return [strip(y) for y in x]
                return x
            return (strip({k: v.get(k) for k in ("inputSchema", "outputSchema")}), v.get("annotations"))
        if not full:
            cats["Display" if any(ta[n] != tb[n] for n in com) else ("AddRemove" if set(ta) != set(tb) else "None")] += 1
        elif any(struct_of(ta[n]) != struct_of(tb[n]) for n in com):
            cats["Schema"] += 1
        elif any(descs_of(ta[n], nd) != descs_of(tb[n], nd) for n in com):
            cats["Wording"] += 1
        elif any(descs_of(ta[n], lambda s: s) != descs_of(tb[n], lambda s: s) for n in com):
            cats["Cosmetic"] += 1
        else:
            cats["Meta"] += 1
    return len(sp), len(ok), cnt, hv, cats
n_all, n_ok, cnt, hv, cats = policy_counts("served_pairs.json")
x2["sdPairs"] = n_all; x2["sdBuilt"] = n_ok; x2["sdFailed"] = n_all - n_ok
for pid in POL:
    x2[f"sd{pid}Commits"] = cnt[pid]; x2[f"sd{pid}Pct"] = f"{100*cnt[pid]/n_ok:.1f}"
x2["sdChangedExisting"] = cnt["Pone"]; x2["sdPthreemDiff"] = cnt["Pone"] - cnt["Pthreem"]
x2["hTp"], x2["hFp"], x2["hFn"], x2["hTn"] = hv["tp"], hv["fp"], hv["fn"], hv["tn"]
x2["hPrecision"] = f"{100*hv['tp']/(hv['tp']+hv['fp']):.1f}"; x2["hRecall"] = f"{100*hv['tp']/(hv['tp']+hv['fn']):.1f}"
for c in ("Schema", "Wording", "Meta", "Cosmetic", "None", "AddRemove", "Display"):
    x2[f"sdCat{c}"] = cats[c]
x2["sdCatNoneAddDisplay"] = cats["None"] + cats["AddRemove"] + cats["Display"]
r_all, r_ok, rc, _, rcats = policy_counts("served_release_pairs.json")
x2["relPairs"] = r_all; x2["relBuilt"] = r_ok; x2["relFailed"] = r_all - r_ok; x2["relTags"] = len(json.load(open(os.path.join(RES, "served_release_pairs.json")))["tags"])
for pid in POL:
    x2[f"rel{pid}Pairs"] = rc[pid]; x2[f"rel{pid}Pct"] = f"{100*rc[pid]/r_ok:.1f}"
# security side: policies applied to the mutation definitions, weighted by the drifted runtime cases
from mutations import read_definition
base_def = read_definition("none", 0)
pxr = [r for r in px if rel(r["mutation"])]
for pid, f in POL.items():
    x2[f"sec{pid}Rel"] = len(pxr); x2[f"sec{pid}Caught"] = sum(f(read_definition(r["mutation"], 1)) != f(base_def) for r in pxr)
    x2[f"sec{pid}Pct"] = f"{100*x2[f'sec{pid}Caught']/len(pxr):.1f}"
    pb2 = [r for r in px if r["mutation"] == "B1_typo_fix"]
    x2[f"sec{pid}Benign"] = len(pb2); x2[f"sec{pid}BenignRe"] = sum(f(read_definition("B1_typo_fix", 1)) != f(base_def) for r in pb2)
# category split for None/AddRemove/Display is checked as a sum (the three are told apart by table, not prose)
mm = dict(m2); mm["sdCatNoneAddDisplay"] = str(sum(int(m2.get(k, "0").replace(",", "")) for k in ("sdCatNone", "sdCatAddRemove", "sdCatDisplay")))
bad2 = [(k, v, mm.get(k)) for k, v in x2.items() if norm(v) != norm(mm.get(k))]
unchecked = sorted(set(m2) - set(x2))
print(f"round 2: checked {len(x2)} macros; mismatches: {len(bad2)}; macros not re-derived: {unchecked}")
for z in bad2: print("MISMATCH r2", z)
print(f"TOTAL: {len(exp) + len(x2)} macros checked, {len(bad) + len(bad2)} mismatches")
