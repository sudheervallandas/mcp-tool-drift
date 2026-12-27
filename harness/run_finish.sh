#!/usr/bin/env bash
# Finish the interrupted defense run: naive-cache mode for the five runtimes, the latency bench, then round 2.
set -u
cd "$(dirname "$0")"
export DO_NOT_TRACK=1 PYDANTIC_AI_NO_VERSION_CHECK=1 PYDANTIC_AI_NO_BANNER=1 OPENAI_AGENTS_DISABLE_TRACING=1 LANGCHAIN_TRACING_V2=false
unset OPENAI_API_KEY GOOGLE_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY
mode=cached; sfx=_cached
for p in probe_openai_agents.py probe_pydantic_ai.py probe_agent_framework.py probe_google_adk.py; do
  echo "== proxy[$mode] $p $(date -Is)"; PIN_MODE=$mode PROBE_VIA_PROXY=1 unshare -rn .venv/bin/python $p > "../results/${p%.py}_via_proxy${sfx}.txt" 2>&1; echo "exit $?"; done
echo "== proxy[$mode] probe_langchain.py $(date -Is)"; PIN_MODE=$mode PROBE_VIA_PROXY=1 unshare -rn .venv-mcp1/bin/python probe_langchain.py > "../results/probe_langchain_via_proxy${sfx}.txt" 2>&1; echo "exit $?"
echo "== bench $(date -Is)"; unshare -rn .venv/bin/python bench_pinning.py > ../results/bench_pinning.txt 2>&1; echo "exit $?"
echo "defense done $(date -Is)"
bash run_round2.sh
echo "ALL DONE $(date -Is)"
