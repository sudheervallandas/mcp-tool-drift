# MCP tool-definition drift: measurement harness

Agent runtimes decide whether an MCP tool may run from what the server says about it: its name, description, input schema and behaviour annotations. A server can change that definition after a user has approved the tool. This repository holds the harness used to measure whether a decision made on the old definition still applies once the definition has changed, and to test a small proxy that pins each tool's definition.

The harness has four parts:

1. **A local test server** (`harness/drift_server.py`). It serves two tools, `read_note` and `delete_note`, and changes the `read_note` definition right after its first completed call. The change can be to the description, the annotations, an optional parameter or a schema constraint. It is delivered with a `notifications/tools/list_changed` notification, silently, or across a reconnect. The tool does nothing real: it returns a fixed string and logs the arguments it was called with.
2. **Runtime probes** (`harness/probe_*.py`). Five open-source runtimes are driven offline with a scripted model and a scripted approver, in the approval configurations each project documents. Each probe records whether the runtime asked again before the second call, carried the earlier decision over, or blocked the call.
3. **A definition-pinning proxy** (`harness/pinning_proxy.py`, `harness/pinning.py`, `harness/pin_tool.py`). The proxy sits between a client and one upstream server and stores a SHA-256 digest of each tool's canonical JSON (RFC 8785). A call whose current definition does not match its pin is refused before it reaches the server. `pin_tool.py` records or updates pins, which stands in for a user approving a changed definition. The same probes are run again through the proxy, and `bench_pinning.py` measures the added latency, the digest cost and false alarms from harmless re-serialization.
4. **Source checks and churn** (`harness/source_refs.py`, `harness/churn.py`, `audit/static_audit.json`). `source_refs.py` finds the installed source line behind each claim about runtime behaviour and fails if a line is missing. `audit/static_audit.json` records what an approval is keyed on in four MCP clients, read from source at pinned release tags. `churn.py` estimates how often commits to the official MCP reference servers touch definition code.

## Ethics and scope

Every probe runs offline against the local test server in this repository, with networking disabled (`unshare -rn` in the run scripts), scripted model responses and no API keys. No third-party MCP server, hosted service or user is involved, and no model provider is called. The client audit only reads public source code.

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

The client audit used shallow clones at these tags: Gemini CLI `v0.74.1`, Cline `v4.1.30`, Codex CLI `rust-v0.180.0` and Goose `v1.64.0`. The commits are recorded in `audit/static_audit.json`. The churn estimate uses `modelcontextprotocol/servers` at head `aeb33c4`.

## Check the reported numbers offline

`verify_numbers.py` needs only Python 3 and the files in this repository. From a fresh clone:

```
cd harness
python3 verify_numbers.py
```

It recomputes every measured number from the raw logs in `results/` and compares them with `paper/generated/numbers.tex`. A clean run ends with `checked 68 macros; mismatches: 0`.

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
./run_defense.sh                  # proxy runs, then the cost benchmark
.venv/bin/python race_af.py       # reload race in Microsoft Agent Framework
.venv/bin/python churn.py <clone of modelcontextprotocol/servers>
.venv/bin/python source_refs.py   # re-check cited source lines (needs the audit clones)
.venv/bin/python make_results.py  # summary, tables, figures and number macros
python3 verify_numbers.py
```

The probes overwrite the logs in `results/`. Counts should come out the same on a rerun. Latency numbers depend on the machine and will move a little.

`source_refs.py` reads the installed packages and the four client clones, which are not included here. Clone them into `audit/` under the names `gemini-cli`, `cline`, `codex` and `goose` at the tags above if you want to rerun it. The saved output is in `results/source_refs.json`.

## Layout

```
harness/                  test server, mutations, probes, pinning proxy, benchmark,
                          churn and source checks, and the scripts that build and
                          verify the numbers
harness/requirements-lock.txt       pinned packages for the main environment
harness/requirements-lock-mcp1.txt  pinned packages for the LangChain environment
results/                  raw probe logs (JSON and text), benchmark, churn and
                          source-reference output, and summary.json
audit/static_audit.json   findings of the static audit of four MCP clients
paper/generated/          number macros, tables and figures built from results/
LICENSE                   Apache License 2.0
```

## Licence

The code and results here are under the Apache License 2.0 (see `LICENSE`).

## Contact

Sudheer Kumar Vallandas, Independent Researcher. Questions are welcome as issues on this repository.
