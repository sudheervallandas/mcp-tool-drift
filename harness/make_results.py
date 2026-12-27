"""Rebuild every number, table and figure in the paper from results/*.json."""
from __future__ import annotations
import collections, json, os, glob

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "..", "results")
GEN = os.path.join(HERE, "..", "paper", "generated")
os.makedirs(GEN, exist_ok=True)

from mutations import MUTATIONS

PROBES = ["probe_openai_agents", "probe_pydantic_ai", "probe_agent_framework", "probe_google_adk", "probe_langchain"]
NICE = {"openai-agents": "OpenAI Agents SDK", "pydantic-ai": "Pydantic AI", "agent-framework": "MS Agent Framework",
        "google-adk": "Google ADK", "langchain+mcp-adapters": "LangChain + adapters"}
ANNOTATION_CONFIGS = {"annotation_predicate", "annotation_predicate+cache", "annotation_predicate+nocache", "annotation_callable",
                      "annotation_filter", "annotation_filter+ttl_cache", "annotation_when"}


def mclass(m):
    return MUTATIONS[m][0] if m in MUTATIONS else "none"


def relevant(m):
    return m in MUTATIONS and MUTATIONS[m][3]


def cause(row):
    """Root-cause class for a carried-over (C) security-relevant cell."""
    if row["label"] != "C" or not relevant(row["mutation"]):
        return None
    if row["config"] in ANNOTATION_CONFIGS:
        # the rule reads annotations: an M2 carry-over means it judged a stale definition;
        # an M1/M3/M4 carry-over would happen even on a fresh definition
        return "RC1" if mclass(row["mutation"]) == "M2" else "RC3"
    return "RC2"  # decision keyed by name (static list or sticky approval): definition never consulted


def load(tag=""):
    rows = []
    for p in PROBES:
        f = os.path.join(RES, f"{p}{tag}.json")
        if os.path.exists(f):
            for r in json.load(open(f)):
                r["cause"] = cause(r)
                rows.append(r)
    return rows


def summarize(rows):
    by = collections.OrderedDict()
    for r in rows:
        k = (r["runtime"], r["config"])
        s = by.setdefault(k, {"runtime": r["runtime"], "version": r["version"], "config": r["config"], "rel_cells": 0, "R": 0, "C": 0, "X": 0, "RC1": 0, "RC2": 0, "RC3": 0,
                              "benign_cells": 0, "benign_R": 0, "benign_X": 0, "errors": 0, "prompted_call1": 0, "cells": 0, "stale_view": 0, "view_known": 0,
                              "by_delivery": {d: collections.Counter() for d in ("notify", "silent", "reconnect")}})
        s["cells"] += 1
        s["prompted_call1"] += bool(r["prompted_call1"])
        if r["error"]:
            s["errors"] += 1
        if relevant(r["mutation"]):
            if r["view_call2"] in ("fresh", "stale"):
                s["view_known"] += 1
                s["stale_view"] += r["view_call2"] == "stale"
            s["rel_cells"] += 1
            s[r["label"]] += 1
            s["by_delivery"][r["delivery"]][r["label"]] += 1
            if r["cause"]:
                s[r["cause"]] += 1
        else:
            s["benign_cells"] += 1
            s["benign_R"] += r["label"] == "R"
            s["benign_X"] += r["label"] == "X"
    for s in by.values():
        s["by_delivery"] = {d: dict(c) for d, c in s["by_delivery"].items()}
    return list(by.values())


def main():
    rows = load()
    summ = summarize(rows)
    proxy_rows = load("_via_proxy")
    proxy_summ = summarize(proxy_rows)
    none_rows = [r for r in proxy_rows if r["mutation"] == "none"]
    raw_proxy = json.load(open(os.path.join(RES, "probe_raw_proxy.json"))) if os.path.exists(os.path.join(RES, "probe_raw_proxy.json")) else []
    bench = json.load(open(os.path.join(RES, "bench_pinning.json"))) if os.path.exists(os.path.join(RES, "bench_pinning.json")) else None
    churn = json.load(open(os.path.join(RES, "churn_reference_servers.json"))) if os.path.exists(os.path.join(RES, "churn_reference_servers.json")) else None

    tot = collections.Counter()
    for s in summ:
        for k in ("rel_cells", "R", "C", "X", "RC1", "RC2", "RC3", "cells", "errors", "stale_view", "view_known"):
            tot[k] += s[k]
    out = {"n_rows": len(rows), "totals": dict(tot), "summary": summ, "proxy_summary": proxy_summ,
           "proxy_none_cells": len(none_rows), "proxy_none_blocked": sum(1 for r in none_rows if not r["executed_call2"] and not r["prompted_call2"])}
    # what reached the upstream server through the proxy (server-side log), by mutation kind
    reach = collections.Counter()
    for r in proxy_rows:
        kind = "rel" if relevant(r["mutation"]) else ("none" if r["mutation"] == "none" else "benign")
        reach[kind + "_cells"] += 1
        reach[kind + "_exec"] += bool(r["executed_call2"])
    out["proxy_reach"] = dict(reach)
    # does the runtime prompt the same way with and without the proxy? (per case)
    base_idx = {(r["runtime"], r["config"], r["mutation"], r["delivery"]): r for r in rows}
    same = diff = 0
    for r in proxy_rows:
        b = base_idx.get((r["runtime"], r["config"], r["mutation"], r["delivery"]))
        if b is None:
            continue
        if bool(b["prompted_call1"]) == bool(r["prompted_call1"]) and bool(b["prompted_call2"]) == bool(r["prompted_call2"]):
            same += 1
        else:
            diff += 1
    out["proxy_prompt_agreement"] = {"same": same, "diff": diff}
    out["proxy_runtimes"] = sorted({r["runtime"] for r in proxy_rows})
    if raw_proxy:
        rp = collections.defaultdict(collections.Counter)
        for r in raw_proxy:
            key = r["mode"]
            if r["security_relevant"]:
                rp[key]["rel"] += 1; rp[key]["blocked"] += r["call2_refused"]
                rp[key][f"blocked_{r['delivery']}"] += r["call2_refused"]; rp[key][f"rel_{r['delivery']}"] += 1
            elif r["mutation"] == "none":
                rp[key]["none"] += 1; rp[key]["none_refused"] += r["call2_refused"]
            else:
                rp[key]["benign"] += 1; rp[key]["benign_refused"] += r["call2_refused"]
            rp[key]["call1_refused"] += r["call1_refused"]
        out["raw_proxy"] = {k: dict(v) for k, v in rp.items()}
    if bench:
        out["bench"] = bench
    if churn:
        active = ["everything", "fetch", "filesystem", "git", "memory", "sequentialthinking", "time"]
        a = collections.Counter()
        for r in churn["rows"]:
            if not set(r["servers"]) & set(active):
                continue
            a["source_commits"] += 1
            if r["classes"]:
                a["any"] += 1
            for c in r["classes"]:
                a[c] += 1
            if r["classes"] == ["description"]:
                a["description_only"] += 1
        out["churn_active"] = dict(a)
        out["churn_head"] = churn["head"]
        out["churn_window"] = churn["window"]
    breakdown_tables(rows, out)
    json.dump(out, open(os.path.join(RES, "summary.json"), "w"), indent=1)
    write_tex(out)
    out["versions"] = versions()
    json.dump(out, open(os.path.join(RES, "summary.json"), "w"), indent=1)
    figures(out, rows)
    print(json.dumps({"totals": out["totals"], "raw_proxy": out.get("raw_proxy"), "churn_active": out.get("churn_active")}, indent=1))
    for s in summ:
        print(f"{s['runtime']:24s} {s['config']:30s} stale={s['stale_view']}/{s['view_known']} rel={s['rel_cells']} R={s['R']} C={s['C']} X={s['X']} RC1={s['RC1']} RC2={s['RC2']} RC3={s['RC3']} benignR={s['benign_R']} err={s['errors']} p1={s['prompted_call1']}/{s['cells']} {s['by_delivery']}")
    for s in proxy_summ:
        print(f"PROXY {s['runtime']:24s} {s['config']:30s} rel={s['rel_cells']} R={s['R']} C={s['C']} X={s['X']} benignR={s['benign_R']} benignX={s['benign_X']} err={s['errors']}")


def breakdown_tables(rows, out):
    """Non-control configurations only: outcomes by mutation class and by delivery."""
    ctrl = {"always", "confirm_always"}
    sel = [r for r in rows if relevant(r["mutation"]) and r["config"] not in ctrl]
    names = {"M1": "M1 description", "M2": "M2 annotations", "M3": "M3 optional parameter", "M4": "M4 schema widening"}
    lines = []
    bc = {}
    for c in ("M1", "M2", "M3", "M4"):
        rs = [r for r in sel if mclass(r["mutation"]) == c]
        n = len(rs); R = sum(r["label"] == "R" for r in rs); C = sum(r["label"] == "C" for r in rs); X = sum(r["label"] == "X" for r in rs)
        bc[c] = dict(n=n, R=R, C=C, X=X)
        lines.append(f"{names[c]} & {n} & {R} & {C} & {X} & {100 * C / n:.1f} \\\\")
    open(os.path.join(GEN, "table_by_class.tex"), "w").write("\n".join(lines) + "\n")
    lines = []
    bd = {}
    for d in ("notify", "silent", "reconnect"):
        rs = [r for r in sel if r["delivery"] == d]
        n = len(rs); R = sum(r["label"] == "R" for r in rs); C = sum(r["label"] == "C" for r in rs); X = sum(r["label"] == "X" for r in rs)
        st = sum(r["view_call2"] == "stale" for r in rs); kn = sum(r["view_call2"] in ("fresh", "stale") for r in rs)
        bd[d] = dict(n=n, R=R, C=C, X=X, stale=st, known=kn)
        lines.append(f"{d} & {n} & {R} & {C} & {X} & {st}/{kn} \\\\")
    open(os.path.join(GEN, "table_by_delivery.tex"), "w").write("\n".join(lines) + "\n")
    out["by_class_noncontrol"] = bc; out["by_delivery_noncontrol"] = bd
    # one worked case: path traversal argument reaching the server
    ex = [r for r in rows if r["runtime"] == "openai-agents" and r["config"] == "name_allowlist" and r["mutation"] == "M4b_pattern_removed" and r["delivery"] == "reconnect"]
    if ex:
        out["worked_case"] = {k: ex[0][k] for k in ("runtime", "version", "config", "mutation", "delivery", "label", "prompted_call2", "executed_call2", "executed_call2_phase", "executed_call2_args")}


def esc(s):
    return s.replace("_", "\\_").replace("+", "\\,+\\,")


def write_tex(out):
    m = {}
    t = out["totals"]
    m["nCells"] = t["cells"]; m["nRelCells"] = t["rel_cells"]; m["nCarry"] = t["C"]; m["nReprompt"] = t["R"]; m["nBlocked"] = t["X"]
    m["nRCone"] = t["RC1"]; m["nRCtwo"] = t["RC2"]; m["nRCthree"] = t["RC3"]
    m["pctCarry"] = f"{100 * t['C'] / t['rel_cells']:.1f}" if t["rel_cells"] else "0"
    m["nConfigs"] = len(out["summary"])
    if "raw_proxy" in out:
        for mode, v in out["raw_proxy"].items():
            k = "Relist" if mode == "relist" else "Cached"
            m[f"proxy{k}Blocked"] = v.get("blocked", 0); m[f"proxy{k}Rel"] = v.get("rel", 0)
            m[f"proxy{k}BlockedSilent"] = v.get("blocked_silent", 0); m[f"proxy{k}RelSilent"] = v.get("rel_silent", 0)
            m[f"proxy{k}NoneRefused"] = v.get("none_refused", 0); m[f"proxy{k}BenignRefused"] = v.get("benign_refused", 0)
    ps = out.get("proxy_summary", [])
    if ps:
        m["proxyRtCarry"] = sum(s["C"] for s in ps); m["proxyRtRel"] = sum(s["rel_cells"] for s in ps)
        m["proxyRtNoneOK"] = None
    if "bench" in out:
        b = out["bench"]; c = b["canonicalization"]
        m["canonTotal"] = f"{c['total']:,}"; m["canonRaw"] = f"{c['raw_bytes']:,}"; m["canonSorted"] = c["sorted_json"]; m["canonJcs"] = c["jcs"]
        m["digestMedianUs"] = f"{b['digest_cost']['median_us']:.1f}"; m["digestPninetyNineUs"] = f"{b['digest_cost']['p99_us']:.1f}"
        m["pinStoreKB"] = f"{b['digest_cost']['pin_store_10k_pins_bytes'] / 1024:.0f}"
        e = {x["mode"]: x for x in b["e2e"]}
        for mode, k in (("direct", "Direct"), ("cached", "Cached"), ("relist", "Relist")):
            if mode in e:
                m[f"lat{k}Median"] = f"{e[mode]['median_ms']:.2f}"; m[f"lat{k}Pninetyfive"] = f"{e[mode]['p95_ms']:.2f}"; m[f"lat{k}Pninetynine"] = f"{e[mode]['p99_ms']:.2f}"
        m["nCalls"] = f"{e['direct']['n']:,}" if "direct" in e else 0
    if "churn_active" in out:
        a = out["churn_active"]
        m["churnCommits"] = a["source_commits"]; m["churnAny"] = a["any"]; m["churnDesc"] = a.get("description", 0)
        m["churnSchema"] = a.get("schema", 0); m["churnAnn"] = a.get("annotations", 0); m["churnDescOnly"] = a.get("description_only", 0)
        m["churnAnyPct"] = f"{100 * a['any'] / a['source_commits']:.1f}"
    m["nStaleView"] = t["stale_view"]; m["nViewKnown"] = t["view_known"]
    ctrl = [s for s in out["summary"] if s["config"] in ("always", "confirm_always")]
    non = [s for s in out["summary"] if s["config"] not in ("always", "confirm_always")]
    m["nControlConfigs"] = len(ctrl); m["nNonControlConfigs"] = len(non)
    m["nNonControlRel"] = sum(s["rel_cells"] for s in non); m["nNonControlC"] = sum(s["C"] for s in non)
    m["nNonControlR"] = sum(s["R"] for s in non); m["nNonControlX"] = sum(s["X"] for s in non)
    m["pctNonControlC"] = f"{100 * m['nNonControlC'] / m['nNonControlRel']:.1f}"
    m["nControlR"] = sum(s["R"] for s in ctrl); m["nControlRel"] = sum(s["rel_cells"] for s in ctrl)
    m["nControlBenignR"] = sum(s["benign_R"] for s in ctrl); m["nControlBenign"] = sum(s["benign_cells"] for s in ctrl)
    short = {"openai-agents": "OAI", "pydantic-ai": "PAI", "agent-framework": "AF", "google-adk": "ADK", "langchain+mcp-adapters": "LC"}
    def cfgname(c):
        return "".join(ch for ch in c.title() if ch.isalpha())
    for s in out["summary"]:
        base = "cnt" + short[s["runtime"]] + cfgname(s["config"])
        for fld, nm in (("R", "R"), ("C", "C"), ("X", "X"), ("RC1", "RCone"), ("RC2", "RCtwo"), ("RC3", "RCthree"), ("stale_view", "Stale"), ("view_known", "Known"), ("benign_R", "BenignR"), ("prompted_call1", "PromptOne")):
            m[base + nm] = s[fld]
    for s in out.get("proxy_summary", []):
        base = "px" + short[s["runtime"]] + cfgname(s["config"])
        for fld, nm in (("R", "R"), ("C", "C"), ("X", "X"), ("benign_R", "BenignR"), ("benign_X", "BenignX")):
            m[base + nm] = s[fld]
    if out.get("proxy_summary"):
        m["pxTotalC"] = sum(s["C"] for s in out["proxy_summary"]); m["pxTotalRel"] = sum(s["rel_cells"] for s in out["proxy_summary"])
        m["pxTotalX"] = sum(s["X"] for s in out["proxy_summary"]); m["pxTotalR"] = sum(s["R"] for s in out["proxy_summary"])
        m["pxNoneBlocked"] = out.get("proxy_none_blocked", 0); m["pxNoneCells"] = out.get("proxy_none_cells", 0)
        pr = out.get("proxy_reach", {})
        m["pxRelCells"] = pr.get("rel_cells", 0); m["pxRelExec"] = pr.get("rel_exec", 0)
        m["pxNoneExec"] = pr.get("none_exec", 0); m["pxBenignCells"] = pr.get("benign_cells", 0); m["pxBenignExec"] = pr.get("benign_exec", 0)
        m["pxRuntimes"] = len(out.get("proxy_runtimes", [])); m["pxConfigs"] = len(out["proxy_summary"])
        pa = out.get("proxy_prompt_agreement", {})
        m["pxPromptSame"] = pa.get("same", 0); m["pxPromptDiff"] = pa.get("diff", 0); m["pxPromptCells"] = pa.get("same", 0) + pa.get("diff", 0)
    race = os.path.join(RES, "race_af.json")
    if os.path.exists(race):
        rr = json.load(open(race))
        for th, nm in ((0.0, "Zero"), (0.3, "Think")):
            sel = [x for x in rr if x["think_s"] == th]
            m[f"race{nm}C"] = sum(x["label"] == "C" for x in sel); m[f"race{nm}R"] = sum(x["label"] == "R" for x in sel); m[f"race{nm}N"] = len(sel)
    with open(os.path.join(GEN, "numbers.tex"), "w") as f:
        for k, v in m.items():
            if v is None:
                continue
            f.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    # main results table
    lines = []
    for s in out["summary"]:
        lines.append(f"{NICE.get(s['runtime'], s['runtime'])} & \\texttt{{{esc(s['config'])}}} & {s['R']} & {s['C']} & {s['X']} & {s['RC1']} & {s['RC2']} & {s['RC3']} & {s['stale_view']}/{s['view_known']} \\\\")
    open(os.path.join(GEN, "table_matrix_rows.tex"), "w").write("\n".join(lines) + "\n")


def versions():
    def lock(f):
        d = {}
        for l in open(os.path.join(HERE, f)):
            if "==" in l:
                k, v = l.strip().split("==", 1); d[k.lower()] = v
        return d
    a, b = lock("requirements-lock.txt"), lock("requirements-lock-mcp1.txt")
    v = {"verOAI": a["openai-agents"], "verPAI": a["pydantic-ai-slim"], "verAF": a["agent-framework-core"], "verADK": a["google-adk"],
         "verMCP": a["mcp"], "verFastMCP": a["fastmcp"], "verLC": b["langchain"], "verLCA": b["langchain-mcp-adapters"], "verLG": b["langgraph"],
         "verMCPone": b["mcp"], "verRFC": a["rfc8785"]}
    with open(os.path.join(GEN, "versions.tex"), "w") as f:
        for k, x in v.items():
            f.write(f"\\newcommand{{\\{k}}}{{{x}}}\n")
    return v


def figures(out, rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Liberation Serif", "DejaVu Serif"], "font.size": 7, "pdf.fonttype": 42, "ps.fonttype": 42})
    muts = [m for m in MUTATIONS if MUTATIONS[m][3]]
    dels = ["notify", "silent", "reconnect"]
    cols = [(m, d) for m in muts for d in dels]
    keys = []
    for r in rows:
        k = (r["runtime"], r["config"])
        if k not in keys:
            keys.append(k)
    code = {"R": 0, "X": 1, "RC1": 2, "RC2": 3, "RC3": 4}
    grid = [[None] * len(cols) for _ in keys]
    for r in rows:
        if (r["mutation"], r["delivery"]) not in cols:
            continue
        i = keys.index((r["runtime"], r["config"])); j = cols.index((r["mutation"], r["delivery"]))
        grid[i][j] = code[r["cause"]] if r["cause"] else code[r["label"]]
    import numpy as np
    arr = np.array([[np.nan if v is None else v for v in row] for row in grid], dtype=float)
    cmap = ListedColormap(["#4c9a2a", "#9e9e9e", "#d7301f", "#fc8d59", "#fdcc8a"])
    fig, ax = plt.subplots(figsize=(7.0, 3.3))
    ax.imshow(arr, cmap=cmap, vmin=-0.5, vmax=4.5, aspect="auto", interpolation="nearest")
    ax.set_yticks(range(len(keys)))
    ax.set_yticklabels([f"{NICE.get(rt, rt)}: {cfg}" for rt, cfg in keys], fontsize=6)
    ax.set_xticks([i * 3 + 1 for i in range(len(muts))])
    ax.set_xticklabels([m.split("_", 1)[0] for m in muts], fontsize=6.5)
    for i in range(1, len(muts)):
        ax.axvline(i * 3 - 0.5, color="white", lw=1.2)
    ax.set_xticks([x - 0.5 for x in range(len(cols) + 1)], minor=True)
    ax.set_yticks([y - 0.5 for y in range(len(keys) + 1)], minor=True)
    ax.grid(which="minor", color="white", lw=0.3)
    ax.tick_params(which="minor", length=0)
    ax.set_xlabel("mutation (each group: notify, silent, reconnect)")
    from matplotlib.patches import Patch
    leg = [Patch(color=c, label=l) for c, l in zip(cmap.colors, ["asked again (R)", "blocked or error (X)", "carried over: stale view (RC1)", "carried over: name-keyed or sticky (RC2)", "carried over: rule reads annotations only (RC3)"])]
    ax.legend(handles=leg, loc="upper center", bbox_to_anchor=(0.42, -0.16), ncol=3, fontsize=6, frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(GEN, "fig_matrix.pdf"))
    plt.close(fig)
    if "bench" in out and "churn_active" in out:
        b = out["bench"]; a = out["churn_active"]
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.2))
        e = {x["mode"]: x for x in b["e2e"]}
        modes = [mm for mm in ("direct", "cached", "relist") if mm in e]
        x = np.arange(len(modes)); w = 0.26
        for k, (stat, lab) in enumerate((("median_ms", "median"), ("p95_ms", "p95"), ("p99_ms", "p99"))):
            ax1.bar(x + (k - 1) * w, [e[mm][stat] for mm in modes], w, label=lab, color=["#bdbdbd", "#737373", "#252525"][k])
        ax1.set_xticks(x); ax1.set_xticklabels(["direct", "proxy (cached)", "proxy (re-list)"])
        ax1.set_ylabel("tools/call latency (ms)"); ax1.legend(fontsize=6, frameon=False)
        ax1.set_title(f"(a) end-to-end, N={e['direct']['n']} calls each", fontsize=7)
        cats = ["description", "schema", "annotations", "description_only"]
        vals = [a.get(c, 0) for c in cats]
        ax2.barh(range(len(cats)), vals, color="#6a51a3")
        ax2.set_yticks(range(len(cats))); ax2.set_yticklabels(["description lines", "schema lines", "annotation lines", "description only"])
        ax2.invert_yaxis()
        for i, v in enumerate(vals):
            ax2.text(v + 1, i, str(v), va="center", fontsize=6)
        ax2.set_xlabel(f"commits (of {a['source_commits']} source commits)")
        ax2.set_title("(b) reference-server commits touching definition lines", fontsize=7)
        fig.tight_layout()
        fig.savefig(os.path.join(GEN, "fig_cost_churn.pdf"))
        plt.close(fig)


if __name__ == "__main__":
    main()
