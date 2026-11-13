"""Internal fresh owned ORM reader for a new explicit multi-turn profile.

No route, token storage, Run dispatch or mutation. The caller must authenticate
the current JWT before/after awaits and retain final transactional typed CAS.
Legacy rows are not rewritten into apparently proved human sources.
"""

from __future__ import annotations

from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy import select

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_sessions, db
from console_api.builder_contracts import payload_digest

FULL4 = ("system_prompt", "model_alias", "harness", "config")
HUMAN_REQUEST_KEYS = {"planning_mode", "request_id", "message", "expected_revision", "revise_proposal_id", "revise_proposal_digest"}


def fail(reason):
    raise HTTPException(409, {"code": "BUILDER_HUMAN_SOURCE_UNAVAILABLE", "reason_code": reason, "no_effect": False})


def _baseline_values(baseline, agent, version):
    if baseline is None:
        return 0, payload_digest(None)
    if (
        type(baseline) is not dict
        or baseline.get("agent_id") != agent
        or baseline.get("version") != version
        or type(baseline.get("revision")) is not int
        or baseline["revision"] < 1
        or any(key not in baseline for key in FULL4)
    ):
        fail("BASELINE_SOURCE_INVALID")
    try:
        return baseline["revision"], payload_digest({key: baseline[key] for key in FULL4})
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(
            409, {"code": "BUILDER_HUMAN_SOURCE_UNAVAILABLE", "reason_code": "BASELINE_JSON_INVALID", "no_effect": False}
        ) from exc


def source_scope_for_creation(session, current_baseline, *, claimed_session_revision):
    """Parent writes this in the same transaction as original Turn creation."""
    if not isinstance(session, db.BuilderSession) or type(claimed_session_revision) is not int or claimed_session_revision < 1:
        fail("SESSION_SOURCE_INVALID")
    agent_revision, baseline_digest = _baseline_values(current_baseline, session.agent_id, session.version)
    return {
        "tenant_id": session.tenant_id,
        "user_id": session.user_id,
        "session_id": session.id,
        "agent_id": session.agent_id,
        "version": session.version,
        "session_revision": claimed_session_revision,
        "agent_revision": agent_revision,
        "baseline_digest": baseline_digest,
    }


def _original_row(target, turn):
    if not isinstance(turn, db.BuilderConversationTurn):
        fail("TURN_SOURCE_INVALID")
    if (turn.tenant_id, turn.user_id, turn.session_id) != (target.tenant_id, target.user_id, target.id):
        fail("FOREIGN_HUMAN_SOURCE")
    value = turn.input
    if type(value) is not dict or type(value.get("source_scope")) is not dict:
        fail("LEGACY_SOURCE_PROOF_MISSING")
    scope = value["source_scope"]
    if set(scope) != sources.SCOPE_KEYS:
        fail("ORIGINAL_SCOPE_INVALID")
    # Reconstruct only the original request allowlist. Turn.input later contains
    # server metadata and is deliberately not the original intent fingerprint.
    request = {key: value[key] for key in HUMAN_REQUEST_KEYS if key in value}
    if (
        request.get("request_id") != turn.request_id
        or type(request.get("message")) is not str
        or type(request.get("expected_revision")) is not int
        or request["expected_revision"] < 0
        or payload_digest(request) != turn.input_digest
    ):
        fail("ORIGINAL_HUMAN_REQUEST_CHANGED")
    if any(
        scope.get(key) != expected or type(scope.get(key)) is not str
        for key, expected in {
            "tenant_id": target.tenant_id,
            "user_id": target.user_id,
            "session_id": target.id,
            "agent_id": target.agent_id,
            "version": target.version,
        }.items()
    ):
        fail("ORIGINAL_TARGET_CHANGED")
    if "baseline" not in value:
        fail("ORIGINAL_BASELINE_PROOF_MISSING")
    revision, digest = _baseline_values(value["baseline"], target.agent_id, target.version)
    if (
        type(scope["agent_revision"]) is not int
        or scope["agent_revision"] != revision
        or type(scope["baseline_digest"]) is not str
        or scope["baseline_digest"] != digest
        or request["expected_revision"] != revision
    ):
        fail("ORIGINAL_BASELINE_CHANGED")
    return {
        "turn_id": turn.id,
        "request_id": turn.request_id,
        "tenant_id": turn.tenant_id,
        "user_id": turn.user_id,
        "session_id": turn.session_id,
        "agent_id": scope["agent_id"],
        "version": scope["version"],
        "session_revision": scope["session_revision"],
        "state": turn.state,
        "message": request["message"],
        "turn_input_digest": turn.input_digest,
        "assistant_result": deepcopy(turn.result),
    }


def build_source_bundle(session, current_turn, all_original_dbturns, current_baseline):
    """Map complete actual ORM rows; never query or make an authorization grant."""
    if not isinstance(session, db.BuilderSession) or not isinstance(current_turn, db.BuilderConversationTurn):
        fail("SESSION_SOURCE_INVALID")
    if type(all_original_dbturns) is not list or not all_original_dbturns:
        fail("COMPLETE_HISTORY_REQUIRED")
    if all_original_dbturns[-1].id != current_turn.id:
        fail("CURRENT_TURN_ORDER_CHANGED")
    try:
        if session.startup_request_id:
            from console_api import builder_conversation_start as startup
            from console_api import builder_semantic_versions_v1 as versions
            initial = next((row for row in all_original_dbturns
                            if row.request_id == "start-" + session.startup_request_id), None)
            protocol = startup.pinned_protocol(session)
            if initial is None or protocol is None or versions.of_turn(initial.input).PROTOCOL != protocol:
                fail("ORIGINAL_STARTUP_PROTOCOL_CHANGED")
            if initial.input.get("message") != session.startup_message:
                fail("ORIGINAL_STARTUP_MESSAGE_CHANGED")
        scope = source_scope_for_creation(session, current_baseline, claimed_session_revision=session.revision)
        rows = [_original_row(session, row) for row in all_original_dbturns]
        current = _original_row(session, current_turn)
        if sources.canonical(current) != sources.canonical(rows[-1]):
            fail("CURRENT_TURN_CHANGED")
        if sources.canonical(current_turn.input["source_scope"]) != sources.canonical(scope):
            fail("CURRENT_SOURCE_SCOPE_CHANGED")
        return sources.build_bundle(scope, rows, current_turn_id=current_turn.id, pending_action_id=session.pending_action_id)
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        reason = exc.code if isinstance(exc, sources.SourceError) else "SOURCE_JSON_INVALID"
        raise HTTPException(409, {"code": "BUILDER_HUMAN_SOURCE_UNAVAILABLE", "reason_code": reason, "no_effect": False}) from exc


async def read_source_bundle(db_session, sid, tid, op):
    """Fresh current assignment and ALL owner rows, not the legacy last-four view.

    This does not validate the end-user JWT; the parent owns that verified scope.
    No cross-tenant hidden row is omitted and then treated as a complete history.
    """
    target = await builder_sessions.owned_session(db_session, sid, op)
    await db_session.refresh(target)
    if (target.id, target.tenant_id, target.user_id) != (sid, op.tenant, op.user):
        raise HTTPException(404, "Builder session unavailable")
    rows = list(
        (
            await db_session.scalars(
                select(db.BuilderConversationTurn)
                .where(db.BuilderConversationTurn.session_id == sid)
                .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                .limit(sources.MAX_TURNS + 1)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    if len(rows) > sources.MAX_TURNS:
        fail("COMPLETE_HISTORY_EXCEEDS_BOUND")
    current = next((row for row in rows if row.id == tid), None)
    if current is None:
        fail("CURRENT_TURN_MISSING")
    baseline = await builder_sessions.target_baseline(db_session, op, target.agent_id, target.version)
    return build_source_bundle(target, current, rows, baseline)


async def recheck_source_bundle(expected, db_session, sid, tid, op):
    """Fresh read; a digest from an earlier await is never an authorization cache."""
    current = await read_source_bundle(db_session, sid, tid, op)
    if sources.canonical(expected) != sources.canonical(current):
        fail("SOURCE_CHANGED_AFTER_AWAIT")
    return current
