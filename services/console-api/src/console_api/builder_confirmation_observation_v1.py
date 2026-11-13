"""Read-only human confirmation observation; no route, save, confirm or Run.

A digest detects mutation, not authenticity. Only a freshly authenticated parent
may transport this private observation to Runtime with its existing origin proof.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select

from . import builder_sessions as sessions
from . import db
from .auth import Operator, Role
from .builder_contracts import BuilderToolCall, payload_digest
from .capability_catalog import _identity, _token

PROTOCOL = "builder-confirmation-observation-v1"
FULL = ("system_prompt", "model_alias", "harness", "config")


def invalid():
    raise HTTPException(409, "Original confirmation source changed; read its original receipt")


def _parent_source(turn, action, aid, tid, parent_run_id):
    original = turn.input or {}
    protocol = original.get("semantic_extract_protocol")
    if protocol not in {
        "builder-semantic-extract-v5",
        "builder-semantic-extract-v6",
        "builder-semantic-extract-v7",
        "builder-semantic-extract-v8",
        "builder-semantic-extract-v9",
    }:
        binding = original.get("managed_run") or {}
        if (
            (turn.result or {}).get("proposal_action_id") != aid
            or binding.get("run_id") != parent_run_id
            or action.request_id != "conversation-" + tid
        ):
            invalid()
        return
    from . import builder_semantic_versions_v1 as versions

    try:
        selected = versions.of_turn(original)
    except (ValueError, KeyError, TypeError):
        invalid()
    preview = original.get("semantic_preview_v1")
    parent = original.get("semantic_managed_parent_v1")
    witness = action.payload.get("semantic_intent_witness_v1")
    keys = {"protocol", "run_id", "semantic_contract_digest", "source_bundle_digest", "candidate_digest"}
    if (
        selected.PROTOCOL != protocol
        or type(preview) is not dict
        or type(parent) is not dict
        or set(parent) != keys
        or type(witness) is not dict
        or parent.get("protocol") != "builder-semantic-managed-parent-v1"
        or parent.get("run_id") != parent_run_id
        or re.fullmatch(r"run_[a-f0-9]{20,32}", parent_run_id) is None
        or action.request_id != "semantic-" + tid
        or (turn.result or {}).get("action_id") != aid
        or preview.get("extract_protocol") != selected.PROTOCOL
        or type(preview.get("binding")) is not dict
        or preview["binding"].get("protocol") != selected.PROTOCOL
        or preview.get("semantic_contract_digest") != selected.contract_digest()
        or parent["semantic_contract_digest"] != selected.contract_digest()
        or parent["source_bundle_digest"] != payload_digest(preview.get("source_bundle"))
        or parent["candidate_digest"] != preview.get("candidate_digest")
        or parent["candidate_digest"] != payload_digest(preview.get("candidate"))
        or preview.get("preview_digest") != payload_digest({k: v for k, v in preview.items() if k != "preview_digest"})
        or witness.get("protocol") != "builder-semantic-human-intent-witness-v1"
        or witness.get("human") != {"tenant_id": action.payload.get("tenant_id"), "user_id": action.payload.get("user_id")}
        or witness.get("source_bundle") != preview.get("source_bundle")
        or witness.get("semantic_managed_parent_v1") != parent
        or witness.get("preview") != preview
        or witness.get("turn_id") != tid
        or witness.get("human_intent_confirmed") is not True
        or witness.get("witness_digest") != payload_digest({k: v for k, v in witness.items() if k != "witness_digest"})
        or payload_digest(witness.get("candidate")) != parent["candidate_digest"]
        or payload_digest(action.payload.get("call", {}).get("arguments")) != parent["candidate_digest"]
    ):
        invalid()


async def observe(
    sid: str, aid: str, tid: str, *, request, op: Operator, expected_payload_digest: str, expected_parent_run_id: str, session_factory=None
) -> dict:
    """Recheck current identity/assignment and read the original ledger only.

    Does not fetch external resources or grant subsequent execution. A caller
    starting a new operation must recheck resource authorization independently.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    token = _token(request)
    await _identity(token, op)
    factory = session_factory or db.SessionLocal
    async with factory() as s:
        owner = await sessions.owned_session(s, sid, op)
        action = await sessions.owned_action(s, sid, aid, op)
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if turn is None:
            raise HTTPException(404, "Original Builder turn unavailable")
        if (
            turn.state != "completed"
            or action.payload_digest != expected_payload_digest
            or payload_digest(action.payload) != expected_payload_digest
        ):
            invalid()
        _parent_source(turn, action, aid, tid, expected_parent_run_id)
        call = BuilderToolCall.model_validate(action.payload.get("call"))
        if (
            call.action.value != "save_draft"
            or call.agent_id != owner.agent_id
            or call.version != owner.version
            or action.payload.get("tenant_id") != op.tenant
            or action.payload.get("user_id") != op.user
            or call.request_id != action.request_id
        ):
            invalid()
        current = await sessions.target_baseline(s, op, owner.agent_id, owner.version)
        state = action.state if action.state in {"pending", "completed", "canceled", "failed", "unknown"} else "unknown"
        if state == "pending" and datetime.now(UTC) >= action.expires_at:
            state = "expired"
        revision = None
        if state == "completed":
            result = action.result
            if (
                type(result) is not dict
                or current is None
                or type(result.get("revision")) is not int
                or result["revision"] != call.expected_revision + 1
                or result.get("agent_id") != owner.agent_id
                or result.get("version") != owner.version
                or result.get("tenant") != op.tenant
                or result.get("status") != "draft"
                or any(k not in result or k not in current for k in FULL)
            ):
                invalid()
            if (
                current["revision"] != result["revision"]
                or current["status"] != "draft"
                or payload_digest({k: result[k] for k in FULL}) != payload_digest(call.arguments)
                or payload_digest({k: current[k] for k in FULL}) != payload_digest(call.arguments)
            ):
                state = "conflict"
            else:
                revision = result["revision"]
        elif state == "pending" and owner.pending_action_id != aid:
            state = "conflict"
        original_ledger = payload_digest(
            {
                "session": {
                    "agent": owner.agent_id,
                    "version": owner.version,
                    "revision": owner.revision,
                    "pending": owner.pending_action_id,
                },
                "action": {
                    "request": action.request_id,
                    "state": action.state,
                    "payload": action.payload,
                    "digest": action.payload_digest,
                    "result": action.result,
                    "expires": action.expires_at.isoformat(),
                },
                "turn": {"input": turn.input, "digest": turn.input_digest, "state": turn.state, "result": turn.result},
            }
        )
        await _identity(token, op)
        # A distinct session avoids SQLAlchemy identity-map or an old read
        # transaction masking concurrent committed changes after identity refresh.
        async with factory() as fresh:
            latest_owner = await sessions.owned_session(fresh, sid, op)
            latest_action = await sessions.owned_action(fresh, sid, aid, op)
            latest_turn = await fresh.scalar(
                select(db.BuilderConversationTurn).where(
                    db.BuilderConversationTurn.id == tid,
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.tenant_id == op.tenant,
                    db.BuilderConversationTurn.user_id == op.user,
                )
            )
            if latest_turn is None:
                invalid()
            latest_ledger = payload_digest(
                {
                    "session": {
                        "agent": latest_owner.agent_id,
                        "version": latest_owner.version,
                        "revision": latest_owner.revision,
                        "pending": latest_owner.pending_action_id,
                    },
                    "action": {
                        "request": latest_action.request_id,
                        "state": latest_action.state,
                        "payload": latest_action.payload,
                        "digest": latest_action.payload_digest,
                        "result": latest_action.result,
                        "expires": latest_action.expires_at.isoformat(),
                    },
                    "turn": {
                        "input": latest_turn.input,
                        "digest": latest_turn.input_digest,
                        "state": latest_turn.state,
                        "result": latest_turn.result,
                    },
                }
            )
            if latest_ledger != original_ledger:
                invalid()
            latest_current = await sessions.target_baseline(fresh, op, owner.agent_id, owner.version)
            if payload_digest(latest_current) != payload_digest(current):
                state, revision = "conflict", None
        if state == "pending" and datetime.now(UTC) >= action.expires_at:
            state = "expired"
        core = {
            "protocol": PROTOCOL,
            "tenant_id": op.tenant,
            "user_id": op.user,
            "session_id": sid,
            "turn_id": tid,
            "parent_run_id": expected_parent_run_id,
            "action_id": aid,
            "payload_digest": expected_payload_digest,
            "candidate_digest": payload_digest(call.arguments),
            "agent_id": owner.agent_id,
            "version": owner.version,
            "state": state,
            "saved_revision": revision,
            "authorizes_actions": False,
            "executes_actions": False,
            "requires_resource_reauthorization": True,
        }
        return {**core, "observation_digest": payload_digest(core)}
