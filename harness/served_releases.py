"""Release-level variant of served_defs.py: run each maintained reference server at every
release tag in the churn window and pair consecutive tags (what a user who upgrades on
releases would see). Usage: served_releases.py <repo> [workers]"""
from __future__ import annotations
import concurrent.futures as cf, json, os, subprocess, sys
import served_defs as sd

SINCE, UNTIL = "2025-01-01", "2026-12-01"


def main():
    out = subprocess.run(["git", "-C", sd.REPO, "for-each-ref", "--sort=creatordate", "--format=%(refname:short) %(creatordate:short) %(objectname)", "refs/tags"],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    tags = [l.split() for l in out if l.strip()]
    tags = [(t, d, sd.git("rev-list", "-n1", t).strip()) for t, d, _ in tags if SINCE <= d <= UNTIL]
    jobs = sorted({(rev, s) for _, _, rev in tags for s in sd.ACTIVE})
    print(len(tags), "tags,", len(jobs), "revisions", flush=True)
    keys = {}
    with cf.ThreadPoolExecutor(sd.WORKERS) as ex:
        futs = {ex.submit(sd.extract, rev, s): (rev, s) for rev, s in jobs}
        for f in cf.as_completed(futs):
            keys[futs[f]] = f.result()
    pairs = []
    for (t0, d0, r0), (t1, d1, r1) in zip(tags, tags[1:]):
        for s in sd.ACTIVE:
            pairs.append({"from": t0, "to": t1, "from_date": d0, "to_date": d1, "server": s, "parent": r0, "commit": r1,
                          "parent_key": keys[(r0, s)], "commit_key": keys[(r1, s)], "heuristic_classes": []})
    json.dump({"window": [SINCE, UNTIL], "tags": [t for t, _, _ in tags], "pairs": pairs},
              open(os.path.join(sd.ROOT, "results", "served_release_pairs.json"), "w"), indent=1)
    print("ok", len(pairs))


if __name__ == "__main__":
    main()
