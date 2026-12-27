"""Tool-definition pinning: canonical digest + pin store + check.

digest(tool) = SHA-256 over the RFC 8785 (JCS) canonical JSON of
  {name, description, inputSchema, outputSchema, annotations}
with absent members left out. An approval (or allowlist entry) is stored against
(server_id, tool_name, digest). A call is allowed to reuse it only if the tool's
current digest equals the pinned one; otherwise the caller must ask again.
If the current definition cannot be read, the check fails closed.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import rfc8785

PINNED_FIELDS = ("name", "description", "inputSchema", "outputSchema", "annotations")


def definition_view(tool: dict) -> dict:
    """The fields that define what a tool claims to do. Accepts wire-format (camelCase) dicts."""
    return {k: tool[k] for k in PINNED_FIELDS if k in tool and tool[k] is not None}


def jcs_digest(tool: dict) -> str:
    return hashlib.sha256(rfc8785.dumps(definition_view(tool))).hexdigest()


def sorted_json_digest(tool: dict) -> str:
    """json.dumps(sort_keys=True) digest, the style several runtimes use internally."""
    return hashlib.sha256(json.dumps(definition_view(tool), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def raw_bytes_digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class PinStore:
    pins: dict[tuple[str, str], str] = field(default_factory=dict)

    def pin(self, server_id: str, tool: dict) -> str:
        d = jcs_digest(tool)
        self.pins[(server_id, tool["name"])] = d
        return d

    def check(self, server_id: str, name: str, current: dict | None) -> str:
        """Return 'ok', 'unpinned', 'changed' or 'unreadable'."""
        if current is None:
            return "unreadable"
        pinned = self.pins.get((server_id, name))
        if pinned is None:
            return "unpinned"
        return "ok" if jcs_digest(current) == pinned else "changed"
