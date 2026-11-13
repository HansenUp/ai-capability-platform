"""Bounded complete conversation provenance, not authentication or authorization.

The caller supplies fresh owned database rows. Assistant results are preserved
as data, and never enter the selectable human source set. No history truncation.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

PROTOCOL = "builder-owned-human-source-bundle-v1"
MAX_TURNS = 64
MAX_BYTES = 262144
SCOPE_KEYS = {"tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision", "agent_revision", "baseline_digest"}
TURN_KEYS = {
    "turn_id",
    "request_id",
    "tenant_id",
    "user_id",
    "session_id",
    "agent_id",
    "version",
    "session_revision",
    "state",
    "message",
    "turn_input_digest",
    "assistant_result",
}


class SourceError(ValueError):
    code = "BUILDER_HUMAN_SOURCE_INVALID"


def canonical(value):
    def check(node, depth=0):
        if depth > 32:
            raise SourceError("Source JSON depth exceeds bound")
        if type(node) is dict:
            if any(type(k) is not str for k in node):
                raise SourceError("Invalid JSON key")
            for item in node.values():
                check(item, depth + 1)
        elif type(node) is list:
            for item in node:
                check(item, depth + 1)
        elif node is not None and type(node) not in (str, int, float, bool):
            raise SourceError("Not JSON")

    check(value)
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise SourceError("Invalid JSON") from exc
    if len(text.encode()) > MAX_BYTES:
        raise SourceError("Complete source exceeds bound; no truncation")
    return text


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def _text(value):
    if type(value) is not str or not value.strip():
        raise SourceError("Nonempty string required")
    return value


def _sha(value):
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise SourceError("Source input digest required")


def build_bundle(scope, turns, *, current_turn_id, pending_action_id):
    """Bind full fresh ledger and current revision; no token or ACL decisions here.

    Historical revision is the actual revision claimed by that original Turn,
    not a rewritten current revision. Rows must be complete in database order.
    Parent source reader must query all rows and retain original input digests.
    """
    if type(scope) is not dict or set(scope) != SCOPE_KEYS:
        raise SourceError("Scope shape")
    for k in SCOPE_KEYS - {"session_revision", "agent_revision"}:
        _text(scope[k])
    if type(scope["session_revision"]) is not int or scope["session_revision"] < 1:
        raise SourceError("Current revision required")
    if type(scope["agent_revision"]) is not int or scope["agent_revision"] < 0:
        raise SourceError("Current Agent revision required")
    _sha(scope["baseline_digest"])
    if pending_action_id is not None:
        raise SourceError("Resolve original pending proposal first")
    if type(turns) is not list or not 1 <= len(turns) <= MAX_TURNS:
        raise SourceError("Complete bounded history required")
    ids, requests, previous_revision = set(), set(), 0
    for index, row in enumerate(turns):
        if type(row) is not dict or set(row) != TURN_KEYS:
            raise SourceError("Original Turn shape")
        for key in ("tenant_id", "user_id", "session_id", "agent_id", "version"):
            if type(row[key]) is not str or row[key] != scope[key]:
                raise SourceError("Foreign human source")
        for key, seen in (("turn_id", ids), ("request_id", requests)):
            if _text(row[key]) in seen:
                raise SourceError("Duplicate original reference")
            seen.add(row[key])
        rev = row["session_revision"]
        if type(rev) is not int or not previous_revision < rev <= scope["session_revision"]:
            raise SourceError("Historical source revision differs")
        previous_revision = rev
        if not 1 <= len(_text(row["message"])) <= 2000:
            raise SourceError("Original human message exceeds bound")
        _sha(row["turn_input_digest"])
        if index == len(turns) - 1:
            if (
                row["turn_id"] != current_turn_id
                or row["state"] != "planning"
                or rev != scope["session_revision"]
                or row["assistant_result"] is not None
            ):
                raise SourceError("Current planning source differs")
        else:
            if row["state"] not in {"completed", "failed", "cancelled"}:
                raise SourceError("Unresolved original Turn blocks new planning")
            if row["assistant_result"] is not None and type(row["assistant_result"]) is not dict:
                raise SourceError("Assistant result shape")
            result = row["assistant_result"]
            if result and result.get("decision") == "clarify":
                question = result.get("question")
                if type(question) is not str or not question.strip() or len(question) > 1000:
                    raise SourceError("Original clarification question required")
    # Only the uninterrupted necessary-clarification chain is selectable. Keep
    # failed/cancelled/proposed historical rows verbatim, without reviving edits.
    eligible = [turns[-1]["turn_id"]]
    for row in reversed(turns[:-1]):
        result = row["assistant_result"]
        if row["state"] != "completed" or not result or result.get("decision") != "clarify":
            break
        eligible.insert(0, row["turn_id"])
    body = {
        "protocol": PROTOCOL,
        "scope": deepcopy(scope),
        "current_turn_id": current_turn_id,
        "turns": deepcopy(turns),
        "eligible_human_turn_ids": eligible,
        "assistant_text_is_authorization": False,
        "authorizes_actions": False,
    }
    return {**body, "bundle_digest": digest(body)}


def verify_bundle(bundle, scope, turns, *, current_turn_id, pending_action_id):
    """Compare against fresh owned source, not against a caller's cached digest."""
    fresh = build_bundle(scope, turns, current_turn_id=current_turn_id, pending_action_id=pending_action_id)
    if canonical(bundle) != canonical(fresh):
        raise SourceError("Current owned source changed")
    return fresh


def source_catalog(bundle):
    """Caller must verify_bundle against fresh owned rows before use."""
    if type(bundle) is not dict:
        raise SourceError("Bundle shape")
    try:
        rebuilt = build_bundle(bundle["scope"], bundle["turns"], current_turn_id=bundle["current_turn_id"], pending_action_id=None)
    except (KeyError, TypeError) as exc:
        raise SourceError("Bundle shape") from exc
    if canonical(rebuilt) != canonical(bundle):
        raise SourceError("Bundle derived provenance differs")
    expected = digest({k: v for k, v in bundle.items() if k != "bundle_digest"})
    if bundle.get("protocol") != PROTOCOL or bundle.get("bundle_digest") != expected:
        raise SourceError("Bundle integrity differs")
    items = []
    for row in bundle["turns"]:
        if row["turn_id"] not in bundle["eligible_human_turn_ids"]:
            continue
        value = {
            "bundle_digest": expected,
            "turn_id": row["turn_id"],
            "turn_input_digest": row["turn_input_digest"],
            "message": row["message"],
        }
        items.append({**value, "source_ref": digest(value)[:16]})
    if len({x["source_ref"] for x in items}) != len(items):
        raise SourceError("Short source reference collision")
    return {"protocol": "builder-human-source-catalog-v1", "bundle_digest": expected, "items": items, "selection_is_authorization": False}


def contract_digest():
    return digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "eligibility": "current-human-plus-contiguous-completed-clarifications;never-assistant-or-cancelled-edit",
        }
    )
