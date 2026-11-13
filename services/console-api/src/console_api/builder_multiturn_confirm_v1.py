"""V22 server-owned proposal witness and read-only human-save guard.

The parent persists a witness only after an actual signed candidate verification,
then binds it into the action's payload digest. This helper never confirms, saves,
repairs an output, upgrades assistant text, dispatches a Run or changes the DB.
"""

from __future__ import annotations

import asyncio
import re
from copy import deepcopy
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import JSON, and_, exists, func, or_, select

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_managed_client as client
from console_api import builder_managed_native_proof as native
from console_api import builder_multiturn_candidate_v1 as candidates
from console_api import builder_multiturn_tool_callbacks_v1 as records
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Role
from console_api.builder_contracts import BuilderToolCall, canonical_json, payload_digest
from console_api.capability_catalog import _identity, _token

PROTOCOL = "builder-human-tools-proposal-witness-v1"
GUARD_PROTOCOL = "builder-human-tools-confirmation-guard-v1"
WALL_SECONDS = 90
MAX_WITNESS_BYTES = sources.MAX_BYTES * 3
WITNESS_KEYS = {
    "protocol",
    "scope",
    "turn_id",
    "managed_run",
    "source_bundle",
    "planner_input",
    "compilation_evidence",
    "selection",
    "candidate",
    "candidate_digest",
    "executes_actions",
    "confirmable",
    "witness_digest",
}


def invalid():
    raise HTTPException(409, "Original managed proposal source changed or cannot be proved; nothing saved")


def same(first, second):
    if canonical_json(first) != canonical_json(second):
        invalid()


def checked_witness(value, *, version_service=None):
    if version_service is not None:
        return _version_service(version_service).checked_witness(value)
    if type(value) is not dict or set(value) != WITNESS_KEYS:
        invalid()
    if len(canonical_json(value).encode()) > MAX_WITNESS_BYTES:
        invalid()
    core = {k: v for k, v in value.items() if k != "witness_digest"}
    if (
        value["protocol"] != PROTOCOL
        or value["executes_actions"] is not False
        or value["confirmable"] is not False
        or value["witness_digest"] != payload_digest(core)
        or value["candidate_digest"] != payload_digest(value["candidate"])
    ):
        invalid()
    bundle, binding, plan = value["source_bundle"], value["managed_run"], value["planner_input"]
    sources.source_catalog(bundle)  # Validate complete original snapshot, not only its self hash.
    same(value["scope"], bundle["scope"])
    if (
        value["turn_id"] != bundle["current_turn_id"]
        or type(binding) is not dict
        or client.bound_profile(binding) != (records.PROFILE, records.POLICY)
        or binding.get("source_bundle_digest") != bundle["bundle_digest"]
        or binding.get("planner_input_digest") != payload_digest(plan)
        or type(binding.get("session_revision")) is not int
        or binding["session_revision"] != bundle["scope"]["session_revision"]
    ):
        invalid()
    if client.bound_resource(binding) is None or client.bound_native(binding) is None:
        invalid()
    records._bind_plan_input(bundle, plan)
    return value


def make_witness(initial, envelope, selection, candidate, *, current_execution=None, current_tools=None, version_service=None):
    if version_service is not None:
        return _version_service(version_service).make_witness(
            initial, envelope, selection, candidate, current_execution=current_execution, current_tools=current_tools
        )
    """Private pure constructor, called only with a fresh verified service source.

    Parent must typed-CAS this into the original Turn.input after candidate's last
    checks. No HTTP/native/body field can request an attachment to an action.
    """
    verified = candidates.validate_candidate(
        initial["bundle"],
        initial["planner_input"],
        envelope,
        selection,
        candidate,
        current_execution=current_execution,
        current_tools=current_tools,
    )
    value = {
        "protocol": PROTOCOL,
        "scope": deepcopy(initial["bundle"]["scope"]),
        "turn_id": initial["bundle"]["current_turn_id"],
        "managed_run": deepcopy(initial["binding"]),
        "source_bundle": deepcopy(initial["bundle"]),
        "planner_input": deepcopy(initial["planner_input"]),
        "compilation_evidence": deepcopy(envelope),
        "selection": deepcopy(selection),
        "candidate": verified,
        "candidate_digest": payload_digest(verified),
        "executes_actions": False,
        "confirmable": False,
    }
    return checked_witness({**value, "witness_digest": payload_digest(value)})


def bind_action_payload(payload, witness, *, version_service=None):
    if version_service is not None:
        return _version_service(version_service).bind_action_payload(payload, witness)
    """Parent-only finalize hook; returns a new payload requiring a new digest."""
    checked_witness(witness)
    if type(payload) is not dict:
        invalid()
    call = BuilderToolCall.model_validate(payload.get("call"))
    scope = witness["scope"]
    if (
        payload.get("tenant_id") != scope["tenant_id"]
        or payload.get("user_id") != scope["user_id"]
        or call.action.value != "save_draft"
        or call.agent_id != scope["agent_id"]
        or call.version != scope["version"]
        or call.request_id != "conversation-" + witness["turn_id"]
        or call.expected_revision != scope["agent_revision"]
    ):
        invalid()
    same(call.arguments, witness["candidate"])
    if payload_digest(payload.get("baseline")) != witness["managed_run"].get("baseline_digest"):
        invalid()
    if "managed_proposal" in payload:
        same(payload["managed_proposal"], witness)
    return {**deepcopy(payload), "managed_proposal": deepcopy(witness)}


def _utc(value):
    if not isinstance(value, datetime):
        invalid()
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _snapshot(sid, aid, op, *, version_service=None):
    active_records = records if version_service is None else _version_service(version_service)
    async with db.SessionLocal() as session:
        target = await sessions.owned_session(session, sid, op)
        await session.refresh(target)
        action = await sessions.owned_action(session, sid, aid, op)
        await session.refresh(action)
        if (
            action.state != "pending"
            or action.result is not None
            or target.pending_action_id != aid
            or action.payload_digest != payload_digest(action.payload)
            or not _utc(action.created_at) <= datetime.now(UTC) < _utc(action.expires_at)
        ):
            invalid()
        witness = checked_witness(action.payload.get("managed_proposal"), version_service=version_service)
        scope = witness["scope"]
        if (
            (scope["tenant_id"], scope["user_id"], scope["session_id"], scope["agent_id"], scope["version"])
            != (op.tenant, op.user, sid, target.agent_id, target.version)
            or type(target.revision) is not int
            or target.revision != scope["session_revision"] + 1
        ):
            invalid()
        bind_action_payload(action.payload, witness, version_service=version_service)
        rows = list(
            (
                await session.scalars(
                    select(db.BuilderConversationTurn)
                    .where(db.BuilderConversationTurn.session_id == sid)
                    .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                    .limit(sources.MAX_TURNS + 1)
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        if len(rows) > sources.MAX_TURNS or not rows or rows[-1].id != witness["turn_id"]:
            invalid()
        turn = rows[-1]
        if (
            turn.state != "completed"
            or type(turn.result) is not dict
            or turn.result.get("decision") != "propose"
            or turn.result.get("proposal_action_id") != aid
            or action.request_id != "conversation-" + turn.id
        ):
            invalid()
        same(turn.result.get("draft"), witness["candidate"])
        same(turn.input.get("managed_proposal_witness"), witness)
        same(turn.input.get("managed_run"), witness["managed_run"])
        same(turn.input.get("planner_input"), witness["planner_input"])
        baseline = await sessions.target_baseline(session, op, target.agent_id, target.version)
        same(baseline, action.payload.get("baseline"))
        original_rows = [reader._original_row(target, row) for row in rows]
        # Only this already-verified terminal proposal lifecycle differs from its
        # admitted source. No original human text/scope/history is synthesized.
        original = deepcopy(original_rows)
        original[-1]["state"], original[-1]["assistant_result"] = "planning", None
        sources.verify_bundle(witness["source_bundle"], scope, original, current_turn_id=turn.id, pending_action_id=None)
        same(turn.input.get("source_scope"), scope)
        resource, native_pins = client.bound_resource(witness["managed_run"]), client.bound_native(witness["managed_run"])
        terminal = {k: deepcopy(turn.result[k]) for k in ("protocol", "decision", "draft", "question", "evidence") if k in turn.result}
        native.validate(
            terminal,
            sid=sid,
            tid=turn.id,
            run_id=witness["managed_run"]["run_id"],
            definition_digest=witness["managed_run"]["definition_digest"],
            input_digest=payload_digest(witness["planner_input"]),
            op=op,
            resource_pins=resource,
            native_pins=native_pins,
            version=active_records.PROFILE,
        )
        # Raw fields are PRIVATE SQL-CAS material, never an HTTP response body.
        cas = {
            "session_revision": target.revision,
            "pending_action_id": aid,
            "target_agent_id": target.agent_id,
            "target_version": target.version,
            "action_id": aid,
            "action_state": action.state,
            "action_result": deepcopy(action.result),
            "action_payload": deepcopy(action.payload),
            "action_payload_digest": action.payload_digest,
            "turn_id": turn.id,
            "turn_state": turn.state,
            "turn_input": deepcopy(turn.input),
            "turn_input_digest": turn.input_digest,
            "turn_result": deepcopy(turn.result),
            "baseline": deepcopy(baseline),
            "original_rows": original_rows,
            "created_at": _utc(action.created_at).isoformat(),
            "expires_at": _utc(action.expires_at).isoformat(),
        }
        cas["history_storage"] = [
            {
                "id": row.id,
                "request_id": row.request_id,
                "input": deepcopy(row.input),
                "input_digest": row.input_digest,
                "state": row.state,
                "result": deepcopy(row.result),
                "created_at": _utc(row.created_at).isoformat(),
            }
            for row in rows
        ]
        basis = {
            "protocol": GUARD_PROTOCOL,
            "session_id": sid,
            "action_id": aid,
            "turn_id": turn.id,
            "tenant_id": op.tenant,
            "user_id": op.user,
            "source_bundle_digest": witness["source_bundle"]["bundle_digest"],
            "witness_digest": witness["witness_digest"],
            "candidate_digest": witness["candidate_digest"],
            "cas_digest": payload_digest(cas),
            "human_confirmation_required": True,
            "executes_actions": False,
        }
        return {"basis": basis, "cas": cas, "witness": deepcopy(witness)}


async def validate_confirmation(sid, aid, request, op, *, version_service=None):
    active_records = records if version_service is None else _version_service(version_service)
    active_candidates = candidates if version_service is None else active_records
    """Current ACL/source guard, not a save/confirmation receipt or ACL cache.

    Parent invokes only from the original human POST and immediately before the
    final local draft write, after other resource validation awaits; parent uses
    returned raw typed CAS predicates in the same transaction. New target/version,
    history/revision or proposal edits require a new explicit planning operation.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    token = _token(request)
    try:
        async with asyncio.timeout(WALL_SECONDS):
            await _identity(token, op)
            before = await _snapshot(sid, aid, op, version_service=version_service)
            witness = before["witness"]
            initial = {"bundle": witness["source_bundle"], "planner_input": witness["planner_input"], "binding": witness["managed_run"]}
            record = active_records.reconstruct_record(
                initial["bundle"], witness["compilation_evidence"]["record_arguments"], initial["planner_input"]
            )
            resources = await active_candidates.current_resources(initial, request, op, record)
            verified = active_candidates.validate_candidate(
                initial["bundle"],
                initial["planner_input"],
                witness["compilation_evidence"],
                witness["selection"],
                witness["candidate"],
                **resources,
            )
            await _identity(token, op)
            after = await _snapshot(sid, aid, op, version_service=version_service)
            same(before, after)
            current = await active_candidates.current_resources(initial, request, op, record)
            if not active_candidates._resources_equal(resources, current):
                invalid()
            await _identity(token, op)
            final = await _snapshot(sid, aid, op, version_service=version_service)
            same(before, final)
            return {**final, "verified_candidate": verified}
    except (sources.SourceError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise HTTPException(409, "Original managed proposal cannot be reverified; nothing saved") from exc
    except TimeoutError as exc:
        raise HTTPException(503, "Managed confirmation verification timed out; read original receipt without retry") from exc


async def requires_guard(session, sid, aid, op, *, version_service=None):
    active_records = records if version_service is None else _version_service(version_service)
    """Classify by owned original server Turn, never by optional witness presence.

    Removing a v22 witness must not restore a legacy confirmation route. Manual
    and old-profile actions retain their old path. This function grants nothing.
    """
    await sessions.owned_session(session, sid, op)
    action = await sessions.owned_action(session, sid, aid, op)
    match = re.fullmatch(r"conversation-([a-f0-9]{32})", action.request_id)
    if match is None:
        if "managed_proposal" in action.payload:
            invalid()
        return False
    turn = await session.scalar(
        select(db.BuilderConversationTurn)
        .where(
            db.BuilderConversationTurn.id == match[1],
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user,
        )
        .execution_options(populate_existing=True)
    )
    binding = turn.input.get("managed_run") if turn is not None and type(turn.input) is dict else None
    if version_service is None and type(binding) is dict and binding.get("agent_version") in {"managed-builder-v24", "managed-builder-v25"}:
        # Missing or forged optional witness must never downgrade a known new
        # managed origin into an unguarded legacy save. The parent selects the
        # full v24 verifier; if it has not, the legacy verifier safely refuses.
        from console_api import builder_multiturn_v24_service, builder_multiturn_v25_service

        selected = builder_multiturn_v24_service if binding["agent_version"] == "managed-builder-v24" else builder_multiturn_v25_service
        return await requires_guard(session, sid, aid, op, version_service=selected)
    if type(binding) is dict and binding.get("agent_version") == active_records.PROFILE:
        try:
            client.bound_profile(binding)
        except ValueError as exc:
            raise HTTPException(409, "Original managed profile is invalid") from exc
        return True
    if "managed_proposal" in action.payload:
        invalid()
    return False


def _json_condition(column, value):
    # Nullable JSON has SQL NULL and serialized JSON null storage forms. Both
    # represent the same source null, never bool/int/string aliases.
    return or_(column.is_(None), column == JSON.NULL) if value is None else column == value


def cas_predicate(guard, *, after_claim=False):
    """Private SQL expression for parent's final local write transaction.

    after_claim=True means parent has already incremented Session once and set
    exactly this action executing in its uncommitted transaction. The predicate
    itself does no update/save. Parent must still have performed fresh validation
    during this same human POST, then use this inside its actual SQL/CAS write.
    """
    if type(after_claim) is not bool:
        invalid()
    basis, cas = guard["basis"], guard["cas"]
    if basis.get("cas_digest") != payload_digest(cas) or basis.get("protocol") != GUARD_PROTOCOL:
        invalid()
    tenant, user, sid = basis["tenant_id"], basis["user_id"], basis["session_id"]
    session_exists = exists(
        select(db.BuilderSession.id).where(
            db.BuilderSession.id == sid,
            db.BuilderSession.tenant_id == tenant,
            db.BuilderSession.user_id == user,
            db.BuilderSession.agent_id == cas["target_agent_id"],
            db.BuilderSession.version == cas["target_version"],
            db.BuilderSession.revision == cas["session_revision"] + int(after_claim),
            db.BuilderSession.pending_action_id == cas["action_id"],
        )
    )
    action_exists = exists(
        select(db.BuilderActionRecord.id).where(
            db.BuilderActionRecord.id == cas["action_id"],
            db.BuilderActionRecord.session_id == sid,
            db.BuilderActionRecord.tenant_id == tenant,
            db.BuilderActionRecord.user_id == user,
            db.BuilderActionRecord.state == ("executing" if after_claim else "pending"),
            _json_condition(db.BuilderActionRecord.result, cas["action_result"]),
            db.BuilderActionRecord.payload == cas["action_payload"],
            db.BuilderActionRecord.payload_digest == cas["action_payload_digest"],
            db.BuilderActionRecord.created_at == datetime.fromisoformat(cas["created_at"]),
            db.BuilderActionRecord.expires_at == datetime.fromisoformat(cas["expires_at"]),
            db.BuilderActionRecord.expires_at > datetime.now(UTC),
        )
    )
    rows = []
    for row in cas["history_storage"]:
        rows.append(
            exists(
                select(db.BuilderConversationTurn.id).where(
                    db.BuilderConversationTurn.id == row["id"],
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.tenant_id == tenant,
                    db.BuilderConversationTurn.user_id == user,
                    db.BuilderConversationTurn.request_id == row["request_id"],
                    db.BuilderConversationTurn.input == row["input"],
                    db.BuilderConversationTurn.input_digest == row["input_digest"],
                    db.BuilderConversationTurn.state == row["state"],
                    _json_condition(db.BuilderConversationTurn.result, row["result"]),
                    db.BuilderConversationTurn.created_at == datetime.fromisoformat(row["created_at"]),
                )
            )
        )
    count = (
        select(func.count()).select_from(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid).scalar_subquery()
    )
    return and_(session_exists, action_exists, count == len(cas["history_storage"]), *rows)


def _version_service(value):
    # Only this fixed server module may select the additional implementation.
    # No HTTP/body/native field is accepted as a provider or a policy override.
    from console_api import builder_multiturn_v24_service, builder_multiturn_v25_service

    if value is not builder_multiturn_v24_service and value is not builder_multiturn_v25_service:
        invalid()
    return value
