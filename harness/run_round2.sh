#!/usr/bin/env bash
# Round-2 runs after run_defense.sh: proposed-extension checks, the five runtimes against the
# extension server, and a full repeat of the baseline suite. Offline.
set -u
cd "$(dirname "$0")"
echo "== ext plain client $(date -Is)"; unshare -rn .venv/bin/python probe_ext.py > ../results/probe_ext.txt 2>&1; echo "exit $?"
echo "== runtimes vs ext server $(date -Is)"; PROBE_SERVER=ext_server.py PROBE_TAG=_ext bash run_probes.sh
echo "== baseline rerun $(date -Is)"; PROBE_TAG=_rerun bash run_probes.sh
echo "round2 done $(date -Is)"
