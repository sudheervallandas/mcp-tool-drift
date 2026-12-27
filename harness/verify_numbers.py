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
