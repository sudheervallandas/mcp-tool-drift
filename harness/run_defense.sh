#!/usr/bin/env bash
# Defense runs: pinning proxy with a plain client, every runtime probe through the proxy,
# then the cost benchmark (run last, alone, so latency is not disturbed). Offline.
set -u
cd "$(dirname "$0")"
export DO_NOT_TRACK=1 PYDANTIC_AI_NO_VERSION_CHECK=1 PYDANTIC_AI_NO_BANNER=1 OPENAI_AGENTS_DISABLE_TRACING=1 LANGCHAIN_TRACING_V2=false
unset OPENAI_API_KEY GOOGLE_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY
echo "== raw proxy $(date -Is)"; unshare -rn .venv/bin/python probe_raw_proxy.py > ../results/probe_raw_proxy.txt 2>&1; echo "exit $?"
for p in probe_openai_agents.py probe_pydantic_ai.py probe_agent_framework.py probe_google_adk.py; do
  echo "== proxy $p $(date -Is)"; PROBE_VIA_PROXY=1 unshare -rn .venv/bin/python $p > "../results/${p%.py}_via_proxy.txt" 2>&1; echo "exit $?"; done
echo "== proxy probe_langchain.py $(date -Is)"; PROBE_VIA_PROXY=1 unshare -rn .venv-mcp1/bin/python probe_langchain.py > ../results/probe_langchain_via_proxy.txt 2>&1; echo "exit $?"
echo "== bench $(date -Is)"; unshare -rn .venv/bin/python bench_pinning.py > ../results/bench_pinning.txt 2>&1; echo "exit $?"
echo "done $(date -Is)"
