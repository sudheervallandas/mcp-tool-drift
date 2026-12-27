# MCP tool-definition drift: measurement harness

Agent runtimes decide whether an MCP tool may run from what the server says about it: its name, description, input schema and behaviour annotations. A server can change that definition after a user has approved the tool. This repository holds the harness used to measure whether a decision made on the old definition still applies once the definition has changed, and to test defenses that bind a decision to the definition it was made on.

Release `v0.2.0` adds three proxy modes with `list_changed` forwarding, a measurement of what the official MCP reference servers actually served across their commit and release history, a comparison of six pinning policies, a proposed backward-compatible MCP extension, and a full repeat of the baseline suite.

## What is in the harness

1. **A local test server** (`harness/drift_server.py`). It serves two tools, `read_note` and `delete_note`, and changes the `read_note` definition right after its first completed call. The change can be to the description, the annotations, an optional parameter or a schema constraint. It is delivered with a `notifications/tools/list_changed` notification, silently, or across a reconnect. The tool does nothing real: it returns a fixed string and logs the arguments it was called with.
2. **Runtime probes** (`harness/probe_*.py`). Five open-source runtimes are driven offline with a scripted model and a scripted approver, in the approval configurations each project documents. Each probe records whether the runtime asked again before the second call, carried the earlier decision over, or blocked the call.
3. **A definition-pinning proxy** (`harness/pinning_proxy.py`, `harness/pinning.py`, `harness/pin_tool.py`). The proxy sits between a client and one upstream server and stores a SHA-256 digest of each tool's canonical JSON (RFC 8785). A call whose current definition does not match its pin is refused before it reaches the server. `PIN_MODE` selects one of three modes:
   - `relist`: re-read the upstream `tools/list` before every call, and relay upstream `list_changed` notifications to the client.
   - `cached-notify`: compare against the last listing, drop it when the upstream sends `list_changed`, and relay that notification.
   - `cached`: the `v0.1.0` behaviour, kept as a baseline. It compares against the last listing, ignores notifications and does not relay them.

   `pin_tool.py` records or updates pins, which stands in for a user approving a changed definition. `bench_pinning.py` measures the added latency, the digest cost and false alarms from harmless re-serialization.
4. **A proposed protocol extension** (`harness/ext_server.py`, `harness/probe_ext.py`). The test server can advertise a `definitionDigest` for each tool and reject a `tools/call` whose `expectedDefinitionDigest` no longer matches, with JSON-RPC error `-32040`. Both fields travel in `_meta`. The probes also check that old and new clients and servers still work together.
5. **Served-definition churn** (`harness/served_defs.py`, `harness/served_releases.py`, `harness/classify_churn.py`, `harness/list_tools_client.py`). Each revision of the seven maintained servers in `modelcontextprotocol/servers` is built and run, and its `tools/list` response is saved. `classify_churn.py` then applies six pinning policies to those listings and to the mutation definitions, so the security gain and the extra re-prompts of each policy can be compared. `churn.py` is the earlier line-level estimate, kept for comparison.
6. **Source checks** (`harness/source_refs.py`, `audit/static_audit.json`). `source_refs.py` finds the installed source line behind each claim about runtime behaviour and fails if a line is missing. `audit/static_audit.json` records what an approval is keyed on in four MCP clients, read from source at pinned release tags.

## Main results in this release

- Outside the three ask-every-time controls, the earlier decision carried over to the changed tool in 318 of 360 security-relevant cases (88.3%). The controls asked again in all 72 of their cases.
- Re-list proxy: 0 of 432 drifted runtime calls reached the server, 54 of 54 unchanged calls went through, and the runtimes prompted exactly as without the proxy in 540 of 540 cases.
- Notification-aware cache: 329 of 432 drifted calls stopped; the 103 that got through were all silent changes. Prompt agreement 540 of 540.
- Naive cache (`v0.1.0`): 226 of 432 drifted calls stopped, 49 of 54 unchanged calls forwarded, prompt agreement 534 of 540.
- Median local `tools/call` latency: 0.68 ms direct, 1.60 ms naive cache, 1.73 ms notification-aware cache, 2.62 ms re-list.
- Served definitions: 679 of 685 commit-server pairs built on both sides. A full-definition pin would ask again after 89 of them (13.1%), and after 51 of 280 release-to-release upgrades (18.2%). Pinning only schema and annotations would ask again after 64 commits (9.4%) but misses every description change. The earlier line-level heuristic had 35.2% precision and 77.5% recall against the served definitions.
- Extension: a plain client that sent the approved digest saw 24 of 24 drifted calls rejected, including all 8 silent ones. Old and new clients and servers mixed cleanly in 30 of 30 cases each way, and all five runtimes prompted the same against the extended server as against the original in 540 of 540 cases.
- Repeatability: a second full run of the baseline suite prompted the same way in 540 of 540 cases.

## Ethics and scope

Every probe runs offline against the local test server in this repository, with networking disabled (`unshare -rn` in the run scripts), scripted model responses and no API keys. No third-party MCP server, hosted service or user is involved, and no model provider is called. The client audit only reads public source code. The served-definition scripts build public revisions of `modelcontextprotocol/servers`; the saved listings are included, so the churn analysis can be repeated without rebuilding them.

## Pinned versions

| Component | Version |
|---|---|
| OpenAI Agents SDK (`openai-agents`) | 0.30.0 |
| Pydantic AI (`pydantic-ai-slim`) | 2.84.0 |
| Microsoft Agent Framework (`agent-framework-core`) | 1.29.0 |
| Google ADK (`google-adk`) | 2.17.1 |
| LangChain (`langchain`) | 1.7.1 |
| `langchain-mcp-adapters` | 0.3.2 |
| MCP Python SDK | 2.4.1 (main environment), 1.30.0 (LangChain environment) |
| Python | 3.13 |

LangChain runs in a second environment because `langchain-mcp-adapters` 0.3.2 requires MCP 1.x. Full pins are in `harness/requirements-lock.txt` and `harness/requirements-lock-mcp1.txt`.

The client audit used shallow clones at these tags: Gemini CLI `v0.74.1`, Cline `v4.1.30`, Codex CLI `rust-v0.180.0` and Goose `v1.64.0`. The commits are recorded in `audit/static_audit.json`. The churn analysis uses `modelcontextprotocol/servers` at head `aeb33c4`.

## Check the reported numbers offline

`verify_numbers.py` needs only Python 3 and the files in this repository. From a fresh clone:

```
cd harness
python3 verify_numbers.py
```

It recomputes the measured numbers from the raw logs in `results/` and compares them with `paper/generated/numbers.tex` and `paper/generated/numbers_r2.tex`. A clean run ends with `TOTAL: 245 macros checked, 0 mismatches`.

To see the pinning step itself, set up the main environment first (see below), then pin the two tools the test server lists:

```
cd harness
PIN_STORE=/tmp/pins.json .venv/bin/python pin_tool.py read_note delete_note -- .venv/bin/python drift_server.py
```

It prints the digest stored for each tool and writes `/tmp/pins.json`.

## Rerun the experiments

You need Python 3.13 and a Linux system where `unshare -rn` works. Create the two environments:

```
cd harness
python3 -m venv .venv && .venv/bin/pip install -r requirements-lock.txt
python3 -m venv .venv-mcp1 && .venv-mcp1/bin/pip install -r requirements-lock-mcp1.txt
```

Then, still from `harness/`:

```
./run_probes.sh                   # five runtimes, each in its configurations
./run_defense.sh                  # proxy in three modes, then the cost benchmark
.venv/bin/python probe_ext.py     # proposed extension, plain client
PROBE_SERVER=ext_server.py PROBE_TAG=_ext ./run_probes.sh   # five runtimes vs. the extended server
PROBE_TAG=_rerun ./run_probes.sh  # repeat the baseline suite
.venv/bin/python race_af.py       # reload race in Microsoft Agent Framework
.venv/bin/python source_refs.py   # re-check cited source lines (needs the audit clones)
.venv/bin/python classify_churn.py   # pinning policies on the saved listings
.venv/bin/python classify_churn.py served_release_pairs.json tiered_pinning_releases.json
.venv/bin/python make_results.py  # summary, tables, figures and number macros
.venv/bin/python make_round2.py   # round-2 macros, tables and the cost/churn figure
python3 verify_numbers.py
```

To rebuild the served listings instead of using the saved ones, clone `modelcontextprotocol/servers` and run `served_defs.py <clone>` and `served_releases.py <clone>`. Those two steps need network access to install each revision's dependencies.

The probes overwrite the logs in `results/`. Counts should come out the same on a rerun. Latency numbers depend on the machine and will move a little.

`source_refs.py` reads the installed packages and the four client clones, which are not included here. Clone them into `audit/` under the names `gemini-cli`, `cline`, `codex` and `goose` at the tags above if you want to rerun it. The saved output is in `results/source_refs.json`.

## Layout

```
harness/                  test server, mutations, probes, pinning proxy, extension
                          server, benchmark, served-definition and source checks,
                          and the scripts that build and verify the numbers
harness/requirements-lock.txt       pinned packages for the main environment
harness/requirements-lock-mcp1.txt  pinned packages for the LangChain environment
results/                  raw probe logs (JSON and text), benchmark, churn,
                          served-definition listings and pairs, and summaries
results/served_defs/      saved tools/list responses for each built revision
results/round1/           proxy logs from v0.1.0, kept for comparison
audit/static_audit.json   findings of the static audit of four MCP clients
paper/generated/          number macros, tables and figures built from results/
LICENSE                   Apache License 2.0
```

## Licence

The code and results here are under the Apache License 2.0 (see `LICENSE`).

## Contact

Sudheer Kumar Vallandas, Independent Researcher. Questions are welcome as issues on this repository.
