"""Benign-churn estimate from the git history of the official MCP reference servers.

For each non-merge commit in the window that changes a server's non-test source file
(.ts/.py under src/<server>/), classify its changed lines (+/-) with a line-level heuristic:
  annotations : readOnlyHint / destructiveHint / idempotentHint / openWorldHint / annotations
  description : description: / description= / .describe( / docstring-style tool text
  schema      : inputSchema / zod builders / pydantic Field / properties / required
A commit counts once per class. This approximates how often a definition-pinning check
would ask again; it is not an exact diff of served definitions.
"""
from __future__ import annotations
import json, os, re, subprocess, sys, collections

REPO = sys.argv[1]
SINCE, UNTIL = "2025-01-01", "2026-12-01"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "churn_reference_servers.json")
RX = {
    "annotations": re.compile(r"readOnlyHint|destructiveHint|idempotentHint|openWorldHint|\bannotations\b|read_only_hint|destructive_hint"),
    "description": re.compile(r"\bdescription\s*[:=]|\.describe\(|\btitle\s*:"),
    "schema": re.compile(r"inputSchema|input_schema|\bz\.(object|string|number|boolean|array|enum|optional|union|literal|record)|Field\(|\bproperties\b|\brequired\b|zod"),
}

def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout

def src_file(p):
    if not re.match(r"src/[^/]+/.+\.(ts|py)$", p):
        return False
    return not re.search(r"(__tests__|/tests?/|\.test\.|\.spec\.|test_)", p)

head = git("rev-parse", "HEAD").strip()
commits = git("log", f"--since={SINCE}", f"--until={UNTIL}", "--no-merges", "--format=%H", "--", "src").split()
per = collections.defaultdict(lambda: collections.Counter())
rows = []
for c in commits:
    files = [f for f in git("show", "--format=", "--name-only", c).split("\n") if f and src_file(f)]
    if not files:
        continue
    diff = git("show", "--format=", "-U0", c, "--", *files)
    changed = [l[1:] for l in diff.split("\n") if (l.startswith("+") or l.startswith("-")) and not l.startswith(("+++", "---"))]
    classes = sorted(k for k, rx in RX.items() if any(rx.search(l) for l in changed))
    servers = sorted({f.split("/")[1] for f in files})
    rows.append({"commit": c, "servers": servers, "classes": classes})
    for s in servers:
        per[s]["source_commits"] += 1
        for k in classes:
            per[s][k] += 1
        if not classes:
            per[s]["none"] += 1
tot = collections.Counter()
for r in rows:
    tot["source_commits"] += 1
    for k in r["classes"]:
        tot[k] += 1
    if r["classes"] == ["description"]:
        tot["description_only"] += 1
    if not r["classes"]:
        tot["none"] += 1
    if r["classes"]:
        tot["any_definition_class"] += 1
json.dump({"repo": "modelcontextprotocol/servers", "head": head, "window": [SINCE, UNTIL], "all_commits_touching_src": len(commits),
           "totals": dict(tot), "per_server": {k: dict(v) for k, v in sorted(per.items())}, "rows": rows}, open(OUT, "w"), indent=1)
print(json.dumps({"head": head, "all": len(commits), "totals": dict(tot), "per_server": {k: dict(v) for k, v in sorted(per.items())}}, indent=1))
