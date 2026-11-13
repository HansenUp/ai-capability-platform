"""Minimal Console-state audit projections; never archive prompts, tokens or config bodies."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from console_api.db import AgentVersion


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def release_snapshot(version: AgentVersion, config_digest: str) -> dict[str, Any]:
    """Summarize persisted release state without copying sensitive free text or ACL identities."""
    allowlist = sorted(set(version.canary_allowlist or []))
    return {
        "version": version.version,
        "status": version.status,
        "model_alias": version.model_alias,
        "harness": version.harness,
        "config_digest": config_digest,
        "canary_percent": version.canary_percent,
        "allowlist_count": len(allowlist),
        "allowlist_digest": _digest(allowlist),
    }


def rollback_snapshot(target: dict[str, Any], affected: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Include every affected state in a digest, with a bounded detail list for large histories."""
    ordered = sorted(affected, key=lambda value: value["version"])
    return {
        "target": target,
        "affected_versions": ordered[:100],
        "affected_total": len(ordered),
        "truncated": len(ordered) > 100,
        "affected_digest": _digest(ordered),
    }
