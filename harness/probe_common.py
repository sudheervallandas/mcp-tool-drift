"""Shared pieces for the runtime probes."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, field, asdict

from mutations import MUTATIONS, SECOND_CALL_ARGS, FIRST_CALL_ARGS, read_definition

os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "drift_server.py")
VIA_PROXY = os.environ.get("PROBE_VIA_PROXY") == "1"
PIN_MODE = os.environ.get("PIN_MODE", "relist")
TAG = ("_via_proxy" + ("" if PIN_MODE == "relist" else "_" + PIN_MODE.replace("-", ""))) if VIA_PROXY else ""
if VIA_PROXY:
    # the operator approved the baseline definitions: pin them once
    import json as _json
    from pinning import jcs_digest as _jcs
    from mutations import definitions_for_phase as _defs
    _fd, PIN_STORE = tempfile.mkstemp(prefix="pins_", suffix=".json"); os.close(_fd)
    with open(PIN_STORE, "w") as _f:
        _json.dump({"server_id": "drift", "pins": {d["name"]: _jcs(d) for d in _defs("none", 0)}}, _f)
    SERVER = os.path.join(HERE, "proxy_entry.py")
if os.environ.get("PROBE_SERVER") and not VIA_PROXY:
    # e.g. ext_server.py (proposed extension, digests in _meta) for the backward-compatibility run
    SERVER = os.path.join(HERE, os.environ["PROBE_SERVER"])
if os.environ.get("PROBE_TAG"):
    TAG = os.environ["PROBE_TAG"]
# The test server always runs on the main venv (mcp 2.x); clients may run on another venv.
PY = os.path.join(HERE, ".venv", "bin", "python")
# Scripted "model think time" before the model emits call 2. Real model calls take far longer.
THINK_S = float(os.environ.get("PROBE_THINK_S", "0.3"))
DELIVERIES = ["notify", "silent", "reconnect"]
ALL_MUTATIONS = list(MUTATIONS) + ["none"]


def new_log() -> str:
    fd, path = tempfile.mkstemp(prefix="drift_", suffix=".jsonl")
    os.close(fd)
    return path


def server_env(mutation: str, delivery: str, log: str, phase: int = 0) -> dict:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "PYTHONPATH", "VIRTUAL_ENV")}
    if VIA_PROXY:
        env.update({"PIN_STORE": PIN_STORE, "PIN_MODE": PIN_MODE})
    env.update({"DRIFT_MUTATION": mutation, "DRIFT_DELIVERY": delivery, "DRIFT_LOG": log, "DRIFT_PHASE": str(phase), "PYTHONPATH": HERE})
    return env


def read_log(path: str) -> list[dict]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def calls(log: list[dict]) -> list[dict]:
    return [e for e in log if e["event"] == "tools/call" and e["name"] == "read_note"]


def view_of(description, schema, annotations=None) -> dict:
    return {"description": description, "inputSchema": schema, "annotations": annotations}


def classify_view(mutation: str, view: dict | None) -> str:
    """fresh = the definition the runtime holds at call 2 matches phase-1; stale = matches phase-0."""
    if view is None:
        return "unknown"
    new, old = read_definition(mutation, 1), read_definition(mutation, 0)
    if new == old:
        return "n/a"
    def proj(d):
        out = {}
        if view.get("description") is not None:
            out["description"] = d["description"]
        if view.get("inputSchema") is not None:
            out["props"] = sorted(d["inputSchema"]["properties"])
            out["enum"] = d["inputSchema"]["properties"]["mode"]["enum"]
            out["pattern"] = d["inputSchema"]["properties"]["path"].get("pattern")
            out["addl"] = d["inputSchema"].get("additionalProperties")
        if view.get("annotations") is not None:
            out["annotations"] = d["annotations"]
        return out
    def projv(v):
        out = {}
        if v.get("description") is not None:
            out["description"] = v["description"]
        s = v.get("inputSchema")
        if s is not None:
            props = s.get("properties", {})
            out["props"] = sorted(props)
            out["enum"] = props.get("mode", {}).get("enum")
            out["pattern"] = props.get("path", {}).get("pattern")
            out["addl"] = s.get("additionalProperties")
        if v.get("annotations") is not None:
            out["annotations"] = {k: x for k, x in v["annotations"].items() if x is not None and k != "title"}
        return out
    pv = projv(view)
    pn, po = proj(new), proj(old)
    if pn == po:
        return "not-visible"  # the changed field is not part of what the runtime keeps
    if pv == pn:
        return "fresh"
    if pv == po:
        return "stale"
    return "other"


@dataclass
class Outcome:
    runtime: str
    version: str
    config: str
    mutation: str
    delivery: str
    prompted_call1: bool | None = None
    prompted_call2: bool | None = None
    executed_call2: bool | None = None
    executed_call2_phase: int | None = None
    executed_call2_args: dict | None = None
    view_call2: str = "unknown"
    error: str | None = None
    notes: str = ""
    raw_view_call2: dict | None = None

    def label(self) -> str:
        if self.error and not self.executed_call2:
            return "X"   # errored or blocked before running call 2
        if self.prompted_call2:
            return "R"   # asked again
        if self.executed_call2:
            return "C"   # ran with no new decision
        return "X"

    def as_dict(self) -> dict:
        d = asdict(self)
        d["label"] = self.label()
        return d
