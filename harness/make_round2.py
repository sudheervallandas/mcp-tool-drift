"""Round-2 numbers, tables and figure: proxy modes, extension, repeatability, tiered pinning.
Writes paper/generated/numbers_r2.tex, table_proxy_modes.tex, table_tiered.tex,
table_release_tiered.tex and fig_cost_churn.pdf (replaces the Round-1 figure). Run after make_results.py."""
from __future__ import annotations
import collections, json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from mutations import MUTATIONS

HERE = os.path.dirname(os.path.abspath(__file__)); RES = os.path.join(HERE, "..", "results"); GEN = os.path.join(HERE, "..", "paper", "generated")
PROBES = ["probe_openai_agents", "probe_pydantic_ai", "probe_agent_framework", "probe_google_adk", "probe_langchain"]
MODES = [("relist", "", "Relist"), ("cached-notify", "_cachednotify", "CachedNotify"), ("cached", "_cached", "Cached")]
rel = lambda m: m in MUTATIONS and MUTATIONS[m][3]
J = lambda f: json.load(open(os.path.join(RES, f)))


def rows(tag):
    out = []
    for p in PROBES:
        f = os.path.join(RES, f"{p}{tag}.json")
        if os.path.exists(f):
            out += json.load(open(f))
    return out


def key(r):
    return (r["runtime"], r["config"], r["mutation"], r["delivery"])


def same_prompts(a, b):
    return bool(a["prompted_call1"]) == bool(b["prompted_call1"]) and bool(a["prompted_call2"]) == bool(b["prompted_call2"])


def agreement(base, other):
    idx = {key(r): r for r in base}
    same = diff = 0; diffs = []
    for r in other:
        b = idx.get(key(r))
        if b is None:
            continue
        if same_prompts(b, r):
            same += 1
        else:
            diff += 1; diffs.append(key(r))
    return same, diff, diffs


PN = {"P0": "Pzero", "P1": "Pone", "P2": "Ptwo", "P3": "Pthree", "P4": "Pfour", "P3m": "Pthreem", "PA": "Pann"}


def fmt(v):
    if isinstance(v, float):
        return f"{v:.2f}"
    if isinstance(v, int) and abs(v) >= 1000:
        return f"{v:,}"
    return str(v)


def main():
    m, out = {}, {}
    base = rows("")
    # 1. runtimes through the proxy, three modes
    for mode, tag, nm in MODES:
        px = rows("_via_proxy" + tag)
        if not px:
            continue
        pr = [r for r in px if rel(r["mutation"])]; pn = [r for r in px if r["mutation"] == "none"]; pb = [r for r in px if r["mutation"] == "B1_typo_fix"]
        s, d, diffs = agreement(base, px)
        by_del = {dl: sum(bool(r["executed_call2"]) for r in pr if r["delivery"] == dl) for dl in ("notify", "silent", "reconnect")}
        out[mode] = {"rel": len(pr), "rel_exec": sum(bool(r["executed_call2"]) for r in pr), "none": len(pn), "none_exec": sum(bool(r["executed_call2"]) for r in pn),
                     "benign": len(pb), "benign_exec": sum(bool(r["executed_call2"]) for r in pb), "same": s, "diff": d, "diffs": diffs, "rel_exec_by_delivery": by_del,
                     "errors": sum(bool(r["error"]) for r in px), "configs": len({(r["runtime"], r["config"]) for r in px})}
        o = out[mode]
        m[f"pm{nm}RelCells"] = o["rel"]; m[f"pm{nm}RelExec"] = o["rel_exec"]; m[f"pm{nm}RelStopped"] = o["rel"] - o["rel_exec"]
        m[f"pm{nm}NoneCells"] = o["none"]; m[f"pm{nm}NoneExec"] = o["none_exec"]
        m[f"pm{nm}BenignCells"] = o["benign"]; m[f"pm{nm}BenignExec"] = o["benign_exec"]
        m[f"pm{nm}Same"] = s; m[f"pm{nm}Diff"] = d; m[f"pm{nm}Cells"] = s + d
        for dl, v in by_del.items():
            m[f"pm{nm}Exec{dl.capitalize()}"] = v
    # 2. plain client through the proxy
    raw = J("probe_raw_proxy.json")
    for mode, _, nm in MODES:
        rr = [r for r in raw if r["mode"] == mode]
        rl = [r for r in rr if r["security_relevant"]]
        m[f"raw{nm}Rel"] = len(rl); m[f"raw{nm}Blocked"] = sum(r["call2_refused"] for r in rl)
        for dl in ("notify", "silent", "reconnect"):
            m[f"raw{nm}Blocked{dl.capitalize()}"] = sum(r["call2_refused"] for r in rl if r["delivery"] == dl)
        m[f"raw{nm}BenignRefused"] = sum(r["call2_refused"] for r in rr if not r["security_relevant"] and r["mutation"] != "none")
        m[f"raw{nm}NoneRefused"] = sum(r["call2_refused"] for r in rr if r["mutation"] == "none")
    # 3. latency, four modes
    b = J("bench_pinning.json"); e = {x["mode"]: x for x in b["e2e"]}
    for mode, nm in (("direct", "Direct"), ("cached", "Cached"), ("cached-notify", "CachedNotify"), ("relist", "Relist")):
        m[f"lr{nm}Median"] = f"{e[mode]['median_ms']:.2f}"; m[f"lr{nm}Pninetynine"] = f"{e[mode]['p99_ms']:.2f}"
    # 4. proposed extension
    if os.path.exists(os.path.join(RES, "probe_ext.json")):
        ex = J("probe_ext.json"); er = ex["rows"]
        def sel(st, kind):
            return [r for r in er if r["setting"] == st and (r["security_relevant"] if kind == "rel" else (r["mutation"] == "none" if kind == "none" else (not r["security_relevant"] and r["mutation"] != "none")))]
        ee = sel("ext_client+ext_server", "rel")
        m["extRel"] = len(ee); m["extStale"] = sum(r["call2"]["stale_error"] for r in ee); m["extReached"] = sum(r["tool_calls"] >= 2 for r in ee)
        m["extStaleSilent"] = sum(r["call2"]["stale_error"] for r in ee if r["delivery"] == "silent")
        m["extNoneOk"] = sum(not r["call2"]["is_error"] for r in sel("ext_client+ext_server", "none")); m["extNone"] = len(sel("ext_client+ext_server", "none"))
        m["extBenignStale"] = sum(r["call2"]["stale_error"] for r in sel("ext_client+ext_server", "benign"))
        lc = [r for r in er if r["setting"] == "legacy_client+ext_server"]; ls = [r for r in er if r["setting"] == "ext_client+legacy_server"]
        m["extLegacyClientCells"] = len(lc); m["extLegacyClientOk"] = sum(not r["call1"]["is_error"] and not r["call2"]["is_error"] for r in lc)
        m["extLegacyServerCells"] = len(ls); m["extLegacyServerOk"] = sum(not r["call1"]["is_error"] and not r["call2"]["is_error"] for r in ls)
        m["extLatNoField"] = f"{ex['latency']['ext_server_no_field']['median_ms']:.2f}"; m["extLatDigest"] = f"{ex['latency']['ext_server_with_digest']['median_ms']:.2f}"
        m["extCode"] = str(ex["stale_code"]).replace("-", "$-$")
        out["ext"] = {k: v for k, v in m.items() if k.startswith("ext")}
    rt_ext = rows("_ext")
    if rt_ext:
        s, d, diffs = agreement(base, rt_ext)
        m["extRtSame"] = s; m["extRtDiff"] = d; m["extRtCells"] = s + d; m["extRtErrors"] = sum(bool(r["error"]) for r in rt_ext)
        m["extRtExecSame"] = sum(1 for r in rt_ext if bool({key(x): x for x in base}[key(r)]["executed_call2"]) == bool(r["executed_call2"]))
        out["ext_runtimes"] = {"same": s, "diff": d, "diffs": diffs}
    rr = rows("_rerun")
    if rr:
        s, d, diffs = agreement(base, rr)
        bi = {key(x): x for x in base}
        m["rerunSame"] = s; m["rerunDiff"] = d; m["rerunCells"] = s + d
        m["rerunLabelSame"] = sum(1 for r in rr if bi[key(r)]["label"] == r["label"])
        out["rerun"] = {"same": s, "diff": d, "diffs": diffs}
    # 5. tiered pinning on served definitions
    tp = J("tiered_pinning.json")
    m["sdPairs"] = tp["pairs_total"]; m["sdBuilt"] = tp["pairs_built"]; m["sdFailed"] = tp["pairs_failed"]
    cats = tp["categories"]; n = tp["pairs_built"]
    names = {"no served change": "None", "tools added/removed only": "AddRemove", "title/icons only": "Display", "schema metadata only": "Meta",
             "description whitespace/punctuation only": "Cosmetic", "description wording only": "Wording", "schema/annotation change": "Schema"}
    for c, nm in names.items():
        m[f"sdCat{nm}"] = cats.get(c, 0)
    m["sdChangedExisting"] = tp["policies"]["P1"]["commits_reprompt"]
    for pid, p in tp["policies"].items():
        m[f"sd{PN[pid]}Commits"] = p["commits_reprompt"]; m[f"sd{PN[pid]}Pct"] = f"{100 * p['commits_reprompt'] / n:.1f}"; m[f"sd{PN[pid]}Tools"] = p["tool_reprompts"]
    m["sdPthreemDiff"] = tp["policies"]["P1"]["commits_reprompt"] - tp["policies"]["P3m"]["commits_reprompt"]
    for pid, s in tp["security"].items():
        m[f"sec{PN[pid]}Caught"] = s["caught"]; m[f"sec{PN[pid]}Rel"] = s["rel_cases"]; m[f"sec{PN[pid]}Pct"] = f"{100 * s['caught'] / s['rel_cases']:.1f}"
        m[f"sec{PN[pid]}BenignRe"] = s["benign_reprompt"]; m[f"sec{PN[pid]}Benign"] = s["benign_cases"]
    h = tp["heuristic_vs_served"]
    m["hTp"], m["hFp"], m["hFn"], m["hTn"] = h.get("tp", 0), h.get("fp", 0), h.get("fn", 0), h.get("tn", 0)
    m["hPrecision"] = f"{100 * m['hTp'] / max(1, m['hTp'] + m['hFp']):.1f}"; m["hRecall"] = f"{100 * m['hTp'] / max(1, m['hTp'] + m['hFn']):.1f}"
    trel = J("tiered_pinning_releases.json") if os.path.exists(os.path.join(RES, "tiered_pinning_releases.json")) else None
    if trel:
        m["relPairs"] = trel["pairs_total"]; m["relBuilt"] = trel["pairs_built"]; m["relFailed"] = trel["pairs_failed"]
        m["relTags"] = len(J("served_release_pairs.json")["tags"])
        nr = trel["pairs_built"]
        for pid, p in trel["policies"].items():
            m[f"rel{PN[pid]}Pairs"] = p["commits_reprompt"]; m[f"rel{PN[pid]}Pct"] = f"{100 * p['commits_reprompt'] / nr:.1f}"
        for c, nm in names.items():
            m[f"relCat{nm}"] = trel["categories"].get(c, 0)
    with open(os.path.join(GEN, "numbers_r2.tex"), "w") as f:
        for k, v in m.items():
            f.write(f"\\newcommand{{\\{k}}}{{{fmt(v)}}}\n")
    # tables
    with open(os.path.join(GEN, "table_proxy_modes.tex"), "w") as f:
        for mode, tag, nm in MODES:
            if mode not in out:
                continue
            lab = {"relist": "Re-list per call", "cached-notify": "Cached, notification-aware", "cached": "Cached, naive (v0.1.0)"}[mode]
            f.write(f"{lab} & {m[f'raw{nm}Blocked']}/{m[f'raw{nm}Rel']} & {m[f'pm{nm}RelStopped']}/{m[f'pm{nm}RelCells']} & {m[f'pm{nm}NoneExec']}/{m[f'pm{nm}NoneCells']} & {m[f'pm{nm}Same']}/{m[f'pm{nm}Cells']} & {m[f'lr{nm}Median']} \\\\\n")
    order = [("PA", "Annotations only"), ("P4", "Structure only"), ("P2", "Schema + annotations"), ("P3m", "P3 + schema metadata ignored"), ("P3", "Normalized descriptions"), ("P1", "Full digest")]
    with open(os.path.join(GEN, "table_tiered.tex"), "w") as f:
        for pid, lab in order:
            byc = tp["security"][pid]["by_class"]
            cl = " & ".join(f"{byc[c][0]}/{byc[c][1]}" for c in ("M1", "M2", "M3", "M4"))
            relc = f" & {m[f'rel{PN[pid]}Pairs']} ({m[f'rel{PN[pid]}Pct']}\\%)" if trel else ""
            f.write(f"{pid} {lab} & {cl} & {m[f'sec{PN[pid]}Caught']}/{m[f'sec{PN[pid]}Rel']} & {m[f'sd{PN[pid]}Commits']} ({m[f'sd{PN[pid]}Pct']}\\%){relc} \\\\\n")
    # figure: (a) latency by mode, (b) security vs benign re-prompts
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Liberation Serif", "Times New Roman", "DejaVu Serif"], "pdf.fonttype": 42, "font.size": 8})
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.0, 2.3))
    labs = [("direct", "direct"), ("cached", "cached\n(naive)"), ("cached-notify", "cached\n(notify-aware)"), ("relist", "re-list")]
    med = [e[k]["median_ms"] for k, _ in labs]; p99 = [e[k]["p99_ms"] for k, _ in labs]
    xs = range(len(labs))
    a1.bar([x - 0.18 for x in xs], med, 0.36, label="median", color="#4c72b0"); a1.bar([x + 0.18 for x in xs], p99, 0.36, label="p99", color="#dd8452")
    a1.set_xticks(list(xs)); a1.set_xticklabels([l for _, l in labs]); a1.set_ylabel("tools/call latency (ms)"); a1.legend(frameon=False); a1.set_title("(a) local stdio latency", fontsize=8)
    for pid, lab in order:
        x = 100 * tp["policies"][pid]["commits_reprompt"] / n; y = 100 * tp["security"][pid]["caught"] / tp["security"][pid]["rel_cases"]
        a2.scatter([x], [y], color="#4c72b0", zorder=3)
        # P1, P3 and P3m all catch every case and sit close together, so their labels are placed apart
        off = {"P1": (4, -9), "P3": (-4, 5), "P3m": (-16, 4), "P2": (4, -9), "P4": (4, 3), "PA": (4, 3)}.get(pid, (4, 3))
        a2.annotate(pid, (x, y), textcoords="offset points", xytext=off, fontsize=7, ha="left" if off[0] > 0 else "right")
    a2.set_xlabel("commits that would re-prompt (%% of %d)" % n); a2.set_ylabel("drifted cases caught (%)"); a2.set_ylim(-5, 108); a2.set_xlim(-0.8, 15)
    a2.set_title("(b) security vs. commit re-prompts", fontsize=8); a2.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(os.path.join(GEN, "fig_cost_churn.pdf")); plt.close(fig)
    json.dump({"macros": m, "detail": out}, open(os.path.join(RES, "summary_round2.json"), "w"), indent=1)
    print(json.dumps(m, indent=0))


if __name__ == "__main__":
    main()
