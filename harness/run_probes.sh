#!/usr/bin/env bash
# Runs every dynamic probe with no network access (unshare -rn) and no API keys.
# PROBE_TAG (e.g. _rerun, _ext) suffixes the output files; PROBE_SERVER=ext_server.py runs against the extension server.
set -u
cd "$(dirname "$0")"
export DO_NOT_TRACK=1 PYDANTIC_AI_NO_VERSION_CHECK=1 PYDANTIC_AI_NO_BANNER=1 OPENAI_AGENTS_DISABLE_TRACING=1 LANGCHAIN_TRACING_V2=false
unset OPENAI_API_KEY GOOGLE_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY
mkdir -p ../results
run() { local venv=$1 probe=$2; echo "== $probe ($(date -Is))"; unshare -rn "$venv/bin/python" "$probe" > "../results/${probe%.py}${PROBE_TAG:-}.txt" 2>&1; echo "exit $?"; }
run .venv probe_openai_agents.py
run .venv probe_pydantic_ai.py
run .venv probe_agent_framework.py
run .venv probe_google_adk.py
run .venv-mcp1 probe_langchain.py
echo "done $(date -Is)"
