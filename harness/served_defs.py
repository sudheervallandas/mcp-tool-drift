"""Served-definition churn: build and run each official reference server at each revision in
the churn window and record exactly what it serves in tools/list.

For every (commit, server) pair that churn.py selects (non-merge commit, 2025-01-01..2026-12-01,
changing non-test source of one of the seven maintained servers), the server is run at the
commit's first parent and at the commit, and both tools/list results are saved. classify_churn.py
then diffs them field by field.

TypeScript servers: the server folder is exported with git archive, its direct dependencies are
pinned to the versions in that revision's root package-lock.json and installed (cached per
dependency set), the entry point is bundled with esbuild (no type check) and run with node.
Python servers: run with uv from that revision's own uv.lock (uv run --frozen).
The tool list is read by a plain MCP client (mcp 1.30, .venv-mcp1). Offline after installs.
Usage: served_defs.py <repo> [workers]
"""
from __future__ import annotations
import concurrent.futures as cf, hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
REPO = os.path.abspath(sys.argv[1])
WORKERS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
WORK = os.path.join(ROOT, "work-churn")
CACHE = os.path.join(ROOT, "results", "served_defs")
NM = os.path.join(WORK, "nm")
ESBUILD = os.path.join(WORK, "tools", "node_modules", ".bin", "esbuild")
LISTER = os.path.join(HERE, "list_tools_client.py")
PY1 = os.path.join(HERE, ".venv-mcp1", "bin", "python")
TS = {"everything", "filesystem", "memory", "sequentialthinking"}
PYS = {"fetch": "mcp-server-fetch", "git": "mcp-server-git", "time": "mcp-server-time"}
ACTIVE = sorted(TS | set(PYS))
os.makedirs(CACHE, exist_ok=True); os.makedirs(NM, exist_ok=True)
nm_lock = threading.Lock(); nm_locks: dict[str, threading.Lock] = {}


def git(*a, text=True):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=text, check=True).stdout


def src_file(p):
    return re.match(r"src/[^/]+/.+\.(ts|py)$", p) and not re.search(r"(__tests__|/tests?/|\.test\.|\.spec\.|test_)", p)


def pinned_deps(rev, server):
    pkg = json.loads(git("show", f"{rev}:src/{server}/package.json"))
    deps = dict(pkg.get("dependencies", {}))
    try:
        lock = json.loads(git("show", f"{rev}:package-lock.json")).get("packages", {})
    except subprocess.CalledProcessError:
        lock = {}
    out = {}
    for d, rng in sorted(deps.items()):
        v = (lock.get(f"src/{server}/node_modules/{d}") or lock.get(f"node_modules/{d}") or {}).get("version")
        out[d] = v if v and not rng.startswith(("file:", "workspace:")) else rng
    return out


def rev_key(rev, server):
    """Identical key => identical served definitions (same source files, same pinned deps)."""
    files = git("ls-tree", "-r", rev, f"src/{server}")
    keep = [l for l in files.splitlines() if not re.search(r"(__tests__|/tests?/|\.test\.|\.spec\.|test_|\.md$|Dockerfile|LICENSE)", l.split("\t")[-1])]
    extra = json.dumps(pinned_deps(rev, server)) if server in TS else ""
    return server + "-" + hashlib.sha256(("\n".join(keep) + extra).encode()).hexdigest()[:16]


def ensure_nm(deps):
    h = hashlib.sha256(json.dumps(deps, sort_keys=True).encode()).hexdigest()[:16]
    d = os.path.join(NM, h)
    with nm_lock:
        lk = nm_locks.setdefault(h, threading.Lock())
    with lk:
        if not os.path.exists(os.path.join(d, ".ok")):
            os.makedirs(d, exist_ok=True)
            json.dump({"name": "nm", "private": True, "type": "module", "dependencies": deps}, open(os.path.join(d, "package.json"), "w"))
            r = subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--ignore-scripts", "--omit=dev", "--loglevel=error"], cwd=d, capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                raise RuntimeError("npm install failed: " + r.stderr[-500:])
            open(os.path.join(d, ".ok"), "w").close()
    return d


def entry_for(sdir):
    for c in ("index.ts", "src/index.ts"):
        if os.path.exists(os.path.join(sdir, c)):
            return c
    raise RuntimeError("no index.ts")


def run_ts(rev, server, tmp):
    deps = pinned_deps(rev, server)
    nm = ensure_nm(deps)
    sdir = os.path.join(tmp, "src", server)
    os.symlink(os.path.join(nm, "node_modules"), os.path.join(sdir, "node_modules"))
    out = os.path.join(sdir, "dist", "index.mjs")
    r = subprocess.run([ESBUILD, entry_for(sdir), "--bundle", "--platform=node", "--format=esm", "--packages=external", "--log-level=error", f"--outfile={out}"], cwd=sdir, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("esbuild: " + r.stderr[-500:])
    for f in os.listdir(sdir):  # runtime assets the build script copies next to the output (instructions.md, docs/)
        src = os.path.join(sdir, f)
        if f.endswith((".md", ".json")) and os.path.isfile(src):
            shutil.copy(src, os.path.join(sdir, "dist", f))
        elif f == "docs" and os.path.isdir(src):
            shutil.copytree(src, os.path.join(sdir, "dist", "docs"), dirs_exist_ok=True)
    allowed = os.path.join(tmp, "allowed"); os.makedirs(allowed, exist_ok=True)
    args = {"everything": ["stdio"], "filesystem": [allowed], "memory": [], "sequentialthinking": []}[server]
    env = {"PATH": os.environ["PATH"], "HOME": tmp, "MEMORY_FILE_PATH": os.path.join(tmp, "memory.jsonl")}
    return list_tools(["node", out, *args], sdir, env), {"deps": deps}


def run_py(rev, server, tmp):
    sdir = os.path.join(tmp, "src", server)
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", tmp), "UV_CACHE_DIR": os.path.join(WORK, "uv-cache"), "UV_PYTHON_INSTALL_DIR": os.path.join(WORK, "uv-python"), "UV_SKIP_WHEEL_FILENAME_CHECK": "1"}
    r = subprocess.run(["uv", "sync", "--frozen", "--no-dev", "--quiet"], cwd=sdir, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        r = subprocess.run(["uv", "sync", "--no-dev", "--quiet"], cwd=sdir, env=env, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError("uv sync: " + r.stderr[-500:])
    exe = os.path.join(sdir, ".venv", "bin", PYS[server])
    args = []
    if server == "git":
        repo = os.path.join(tmp, "gitrepo"); subprocess.run(["git", "init", "-q", repo], check=True); args = ["--repository", repo]
    if server == "time":
        args = ["--local-timezone", "UTC"]
    try:
        return list_tools([exe, *args], sdir, env), {}
    except RuntimeError:
        if args:
            return list_tools([exe], sdir, env), {"note": "ran without args"}
        raise


def list_tools(cmd, cwd, env):
    r = subprocess.run([PY1, LISTER, json.dumps({"cmd": cmd, "cwd": cwd, "env": env})], capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError("list: " + (r.stderr or r.stdout)[-600:])
    return json.loads(r.stdout)


def extract(rev, server):
    key = rev_key(rev, server)
    path = os.path.join(CACHE, key + ".json")
    if os.path.exists(path):
        return key
    tmp = tempfile.mkdtemp(prefix=f"sd_{server}_", dir=WORK)
    rec = {"key": key, "server": server, "rev": rev}
    try:
        if not git("ls-tree", rev, f"src/{server}").strip():
            rec.update({"ok": True, "absent": True, "protocol": None, "tools": []})  # server folder not there yet
            json.dump(rec, open(path, "w"), indent=1, sort_keys=True)
            return key
        arch = subprocess.run(["git", "-C", REPO, "archive", rev, f"src/{server}"], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=arch, check=True)
        res, meta = (run_ts if server in TS else run_py)(rev, server, tmp)
        rec.update({"ok": True, "protocol": res["protocol"], "tools": res["tools"], **meta})
    except Exception as e:
        rec.update({"ok": False, "error": repr(e)[-800:]})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    json.dump(rec, open(path, "w"), indent=1, sort_keys=True)
    return key


def main():
    churn = json.load(open(os.path.join(ROOT, "results", "churn_reference_servers.json")))
    pairs = []
    for r in churn["rows"]:
        for s in r["servers"]:
            if s in ACTIVE:
                parent = git("rev-parse", r["commit"] + "^").strip()
                pairs.append({"commit": r["commit"], "parent": parent, "server": s, "heuristic_classes": r["classes"]})
    jobs = sorted({(p[k], p["server"]) for p in pairs for k in ("commit", "parent")})
    print(len(pairs), "pairs,", len(jobs), "revisions", flush=True)
    keys = {}
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(extract, rev, s): (rev, s) for rev, s in jobs}
        for i, f in enumerate(cf.as_completed(futs)):
            keys[futs[f]] = f.result()
            if i % 50 == 0:
                print(i, "done", flush=True)
    for p in pairs:
        p["parent_key"] = keys[(p["parent"], p["server"])]; p["commit_key"] = keys[(p["commit"], p["server"])]
    json.dump({"repo": churn["repo"], "head": churn["head"], "window": churn["window"], "pairs": pairs}, open(os.path.join(ROOT, "results", "served_pairs.json"), "w"), indent=1)
    print("ok")


if __name__ == "__main__":
    main()
