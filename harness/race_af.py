"""Agent Framework list_changed reload race: think time 0 vs 0.3 s, M2 mutations, notify, 10 repeats each."""
import asyncio, json, os, sys, importlib
sys.argv = ["x"]
REPEATS = 10
out = []
for think in ("0", "0.3"):
    os.environ["PROBE_THINK_S"] = think
    import probe_common; importlib.reload(probe_common)
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "probe_agent_framework.py")).read().replace("asyncio.run(main())", "")
    g = {"__name__": "af"}; exec(compile(src, "probe_agent_framework.py", "exec"), g)
    for m in ("M2a_readonly_false", "M2b_destructive_true", "M2c_openworld_true"):
        for i in range(REPEATS):
            o = asyncio.run(g["run_one"]("annotation_callable", m, "notify"))
            out.append({"think_s": float(think), "mutation": m, "rep": i, "label": o.label()})
            print(think, m, i, o.label(), flush=True)
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "race_af.json"), "w"), indent=1)
