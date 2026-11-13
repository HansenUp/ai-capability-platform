"""Durable synthetic semantic planning and explicit human intent confirmation.

The upstream model only extracts. Current owned sources, actual catalog and
human-confirmed full diff are separately proved; actual draft save stays in the
existing action-confirm service with this module's mandatory before-write guard.
"""

from __future__ import annotations

import os
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import JSON, and_, exists, func, or_, select, update

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_human_source_reader_v1 as reader
from console_api import builder_planning_context as contexts
from console_api import builder_semantic_preview_v1 as previews
from console_api import builder_semantic_versions_v1 as versions
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role, require
from console_api.builder_contracts import DraftPayload, canonical_json, payload_digest
from console_api.capability_catalog import CatalogRoute, _identity, _runtime_base, _token

PROTOCOL = "builder-semantic-service-v1"
WITNESS = "builder-semantic-human-intent-witness-v1"
KEY = "semantic_preview_v1"
WITNESS_KEY = "semantic_intent_witness_v1"
router = APIRouter(prefix="/builder/semantic/sessions", route_class=CatalogRoute)
_transport = None
FULL4 = ("system_prompt", "model_alias", "harness", "config")


class PlanInput(sessions.StrictInput):
    request_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    expected_revision: int = Field(ge=0)


class IntentInput(sessions.StrictInput):
    request_id: str = Field(min_length=1, max_length=128)
    preview_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    template_profile_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class CancelInput(sessions.StrictInput):
    input_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


def fail(code="BUILDER_SEMANTIC_SOURCE_CHANGED"):
    raise HTTPException(409, {"code": code, "message": "Read the original request; nothing saved"})


def _turn_version(value):
    try:
        return versions.of_turn(value)
    except (ValueError, ImportError):
        fail("BUILDER_SEMANTIC_VERSION_CHANGED")


def same(a, b):
    if canonical_json(a) != canonical_json(b):
        fail()


def view(turn):
    return {
        "id": turn.id,
        "request_id": turn.request_id,
        "state": turn.state,
        "input": turn.input,
        "result": turn.result,
        "input_digest": turn.input_digest,
        "semantic_preview": (turn.input or {}).get(KEY),
        "created_at": turn.created_at.isoformat(),
    }


def template_application(preview):
    """A separate explicit template proposal; never repair raw model output."""
    raw = preview["candidate_preview"]
    if raw is None:
        return {"raw_candidate": None, "candidate": None, "template_additions": [], "template_profile_digest": None, "next_step": "clarify"}
    candidate = deepcopy(raw)
    additions = []
    for key, value in preview["current_profile"]["config"].items():
        if key in candidate["config"]:
            if canonical_json(candidate["config"][key]) != canonical_json(value):
                return {
                    "raw_candidate": deepcopy(raw),
                    "candidate": None,
                    "template_additions": [],
                    "template_profile_digest": None,
                    "next_step": "clarify",
                }
        else:
            additions.append({"path": ["config", key], "value": deepcopy(value), "source": "fresh_verified_local_profile"})
            candidate["config"][key] = deepcopy(value)
    # Missing template is the sole permitted resource incompatibility resolved
    # by this separately visible proposal. Other conflicts never become patches.
    if preview["clarification_reason"] not in {None, "explicit_execution_template_configuration_required"}:
        candidate = None
    return {
        "raw_candidate": deepcopy(raw),
        "candidate": candidate,
        "template_additions": additions,
        "template_profile_digest": payload_digest(preview["current_profile"]) if additions else None,
        "next_step": "explicit_human_intent_confirmation" if candidate is not None else "clarify",
    }


def make_preview(bundle, extraction, *, context, baseline, raw_response, provider_binding):
    preview = previews.build_preview(bundle, extraction, current_context=context, baseline=baseline)
    application = template_application(preview)
    if application["candidate"] is not None:
        DraftPayload.model_validate(application["candidate"])
    body = {
        "protocol": PROTOCOL,
        "source_bundle": deepcopy(bundle),
        "extraction": deepcopy(extraction),
        "binding": deepcopy(provider_binding),
        "raw_response": deepcopy(raw_response),
        "resource_preview": preview,
        **application,
        "candidate_digest": payload_digest(application["candidate"]),
        "human_intent_confirmed": False,
        "saveable": False,
        "authorizes_actions": False,
    }
    if extraction.get("protocol") in {versions.V4, versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
        body.update(
            extract_protocol=extraction["protocol"], semantic_contract_digest=versions.get(extraction["protocol"]).contract_digest()
        )
    return {**body, "preview_digest": payload_digest(body)}


def storage(rows):
    return [
        {
            "id": row.id,
            "request_id": row.request_id,
            "input": deepcopy(row.input),
            "input_digest": row.input_digest,
            "state": row.state,
            "result": deepcopy(row.result),
        }
        for row in rows
    ]


async def rows_for(s, sid):
    rows = list(
        (
            await s.scalars(
                select(db.BuilderConversationTurn)
                .where(db.BuilderConversationTurn.session_id == sid)
                .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                .limit(sources.MAX_TURNS + 1)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    if not rows or len(rows) > sources.MAX_TURNS:
        fail()
    return rows


def _json(column, value):
    return or_(column.is_(None), column == JSON.NULL) if value is None else column == value


def history_predicate(sid, tenant, user, rows):
    predicates = []
    for row in rows:
        predicates.append(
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
                    _json(db.BuilderConversationTurn.result, row["result"]),
                )
            )
        )
    count = (
        select(func.count()).select_from(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid).scalar_subquery()
    )
    return and_(count == len(rows), *predicates)


def planning_projection(target, rows, expected):
    """Only normalize this server-owned post-preview lifecycle transition.

    Every original request/scope/baseline/digest remains checked by the existing
    reader. Actual raw storage is independently included in final typed SQL CAS.
    """
    copy_session = db.BuilderSession(
        id=target.id,
        tenant_id=target.tenant_id,
        user_id=target.user_id,
        agent_id=target.agent_id,
        version=target.version,
        revision=expected["scope"]["session_revision"],
        pending_action_id=None,
    )
    for key in (
        "startup_request_id",
        "startup_message",
        "startup_input_digest",
        "startup_planning_protocol",
        "startup_planning_contract_digest",
    ):
        setattr(copy_session, key, getattr(target, key))
    copies = []
    for row in rows:
        current = row.id == expected["current_turn_id"]
        copies.append(
            db.BuilderConversationTurn(
                id=row.id,
                request_id=row.request_id,
                session_id=row.session_id,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                input=deepcopy(row.input),
                input_digest=row.input_digest,
                state="planning" if current else row.state,
                result=None if current else deepcopy(row.result),
            )
        )
    return copy_session, copies


async def current_context(sid, request, op):
    # Catalog query is a fixed profile lookup; no original human text is truncated.
    return await contexts.build_context(sid, "local-qwen", contexts.scoped_request(request, {}), op)


@router.get("/{sid}/turns")
async def history(sid: str, request: Request, response: Response, op: Operator = Depends(require(Role.ADMIN))):
    await _identity(_token(request), op)
    response.headers["Cache-Control"] = "no-store"
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        rows = list(
            (
                await s.scalars(
                    select(db.BuilderConversationTurn)
                    .where(db.BuilderConversationTurn.session_id == sid)
                    .order_by(db.BuilderConversationTurn.created_at, db.BuilderConversationTurn.id)
                    .limit(sources.MAX_TURNS + 1)
                )
            ).all()
        )
        if len(rows) > sources.MAX_TURNS or any((row.tenant_id, row.user_id, row.session_id) != (op.tenant, op.user, sid) for row in rows):
            fail()
        return {"protocol": PROTOCOL, "session": sessions.session_view(target), "turns": [view(row) for row in rows], "complete": True}


@router.post("/{sid}/turns")
async def plan(sid: str, body: PlanInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    token = _token(request)
    await _identity(token, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        existing = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.session_id == sid, db.BuilderConversationTurn.request_id == body.request_id
            )
        )
        intent = body.model_dump()
        if existing is not None:
            if existing.input.get("semantic_protocol") != PROTOCOL:
                fail()
            same(existing.input_digest, payload_digest(intent))
            return {"turn": view(existing), "replayed": True}
        if target.startup_request_id:
            first = await s.scalar(
                select(db.BuilderConversationTurn.id).where(
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.request_id == "start-" + target.startup_request_id,
                )
            )
            if first is None and (body.request_id != "start-" + target.startup_request_id or body.message != target.startup_message):
                fail("BUILDER_SEMANTIC_ORIGINAL_START_REQUIRED")
        if target.startup_request_id and body.request_id == "start-" + target.startup_request_id:
            from console_api import builder_conversation_start as startup

            protocol = startup.pinned_protocol(target)
            if protocol is None:
                fail("BUILDER_SEMANTIC_STARTUP_ROUTE_MISMATCH")
            semantic = versions.get(protocol)
        else:
            semantic = versions.get(os.environ.get("CONSOLE_BUILDER_SEMANTIC_VERSION", versions.NEW_PROTOCOL))
        baseline = await sessions.target_baseline(s, op, target.agent_id, target.version)
        if body.expected_revision != (baseline["revision"] if baseline else 0) or target.pending_action_id is not None:
            fail()
        count = await s.scalar(
            select(func.count()).select_from(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid)
        )
        active = await s.scalar(
            select(db.BuilderConversationTurn.id).where(
                db.BuilderConversationTurn.session_id == sid, db.BuilderConversationTurn.state.in_(["planning", "unknown"])
            )
        )
        if count >= sources.MAX_TURNS or active is not None:
            fail("BUILDER_SEMANTIC_PENDING_OR_UNKNOWN")
        from console_api import builder_conversation_start as startup

        revision = target.revision
        claim = await s.execute(
            update(db.BuilderSession)
            .where(
                db.BuilderSession.id == sid,
                db.BuilderSession.revision == revision,
                db.BuilderSession.pending_action_id.is_(None),
                *startup.startup_predicates(target),
            )
            .values(revision=revision + 1)
            .execution_options(synchronize_session=False)
        )
        if claim.rowcount != 1:
            fail()
        tid = uuid4().hex
        original = {
            **intent,
            "baseline": deepcopy(baseline),
            "source_scope": reader.source_scope_for_creation(target, baseline, claimed_session_revision=revision + 1),
            "semantic_protocol": PROTOCOL,
            "semantic_extract_protocol": semantic.PROTOCOL,
            "semantic_extract_contract_digest": semantic.contract_digest(),
        }
        turn = db.BuilderConversationTurn(
            id=tid,
            session_id=sid,
            tenant_id=op.tenant,
            user_id=op.user,
            request_id=body.request_id,
            input=original,
            input_digest=payload_digest(intent),
            state="planning",
            result=None,
        )
        s.add(turn)
        await s.commit()
    provider_result = None
    try:
        async with db.SessionLocal() as s:
            bundle = await reader.read_source_bundle(s, sid, tid, op)
        context = await current_context(sid, request, op)
        if semantic.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            from console_api import builder_semantic_runtime_v5 as runtime_v5

            packet = runtime_v5.build_request(bundle, baseline, context, op.role.name, protocol=semantic.PROTOCOL)
            async with db.SessionLocal() as s:
                rows = await rows_for(sid=sid, s=s)
                current = rows[-1]
                newinput = {**deepcopy(current.input), runtime_v5.REQUEST_KEY: packet}
                claimed = await s.execute(
                    update(db.BuilderConversationTurn)
                    .where(
                        db.BuilderConversationTurn.id == tid,
                        history_predicate(sid, op.tenant, op.user, storage(rows)),
                        exists(
                            select(db.BuilderSession.id).where(
                                db.BuilderSession.id == sid,
                                db.BuilderSession.revision == bundle["scope"]["session_revision"],
                                db.BuilderSession.pending_action_id.is_(None),
                                *startup.startup_predicates(target),
                            )
                        ),
                    )
                    .values(input=newinput)
                    .execution_options(synchronize_session=False)
                )
                if claimed.rowcount != 1:
                    fail()
                await s.commit()
                original = newinput
            value = await runtime_v5.extract(packet, token, op)
        else:
            async with httpx.AsyncClient(timeout=130, transport=_transport, follow_redirects=False) as client:
                response = await client.post(
                    _runtime_base() + "/v1/builder/semantic-extract",
                    headers={"Authorization": "Bearer " + token},
                    json={"bundle": bundle, "protocol": semantic.PROTOCOL},
                )
            if response.status_code != 200:
                raise HTTPException(502, "Semantic provider failed; original request retained")
            value = response.json()
        provider_result = deepcopy(value)
        semantic = _turn_version(original)
        if (
            type(value) is not dict
            or value.get("protocol") != semantic.PROTOCOL
            or value.get("outcome") != "completed"
            or value.get("creates_run") is not (semantic.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9})
            or value.get("authorizes_actions") is not False
        ):
            fail()
        same(value.get("source_bundle_digest"), sources.digest(bundle))
        same(value.get("semantic_contract_digest"), semantic.contract_digest())
        calls = value["raw_response"]["choices"][0]["message"]["tool_calls"]
        if type(calls) is not list or len(calls) != 1 or calls[0]["function"]["name"] != semantic.native_function()["name"]:
            fail()
        same(semantic.parse_model_arguments(calls[0]["function"]["arguments"]), value["extraction"])
        same(
            semantic.bind_untrusted_extraction(
                bundle,
                value["extraction"],
                **(
                    {"baseline": runtime_v5.values(baseline)}
                    if semantic.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}
                    else {}
                ),
                **({"context": context} if semantic.PROTOCOL in {versions.V7, versions.V8, versions.V9} else {}),
            ),
            value["binding"],
        )
        preview = make_preview(
            bundle,
            value["extraction"],
            context=context,
            baseline=baseline,
            raw_response=value["raw_response"],
            provider_binding=value["binding"],
        )
        await _identity(token, op)
        async with db.SessionLocal() as s:
            await reader.recheck_source_bundle(bundle, s, sid, tid, op)
            target = await sessions.owned_session(s, sid, op)
            rows = await rows_for(s, sid)
            turn = rows[-1]
            newinput = {**deepcopy(turn.input), KEY: preview}
            if semantic.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
                newinput[runtime_v5.PARENT_KEY] = {
                    "protocol": "builder-semantic-managed-parent-v1",
                    "run_id": packet["run_id"],
                    "semantic_contract_digest": semantic.contract_digest(),
                    "source_bundle_digest": sources.digest(bundle),
                    "candidate_digest": preview["candidate_digest"],
                }
            result = None
            state = "planning"
            if preview["candidate"] is None:
                state = "completed"
                result = {
                    "decision": "clarify",
                    "question": value["extraction"].get("question")
                    or "Please clarify the original configuration and compatible execution profile.",
                    "semantic_preview_digest": preview["preview_digest"],
                }
            claimed = await s.execute(
                update(db.BuilderConversationTurn)
                .where(
                    db.BuilderConversationTurn.id == tid,
                    history_predicate(sid, op.tenant, op.user, storage(rows)),
                    exists(
                        select(db.BuilderSession.id).where(
                            db.BuilderSession.id == sid,
                            db.BuilderSession.revision == bundle["scope"]["session_revision"],
                            db.BuilderSession.pending_action_id.is_(None),
                        )
                    ),
                )
                .values(input=newinput, state=state, result=result)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount != 1:
                fail()
            await s.commit()
            await s.refresh(turn)
            return {"turn": view(turn), "replayed": False}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, HTTPException) as exc:
        async with db.SessionLocal() as s:
            await s.execute(
                update(db.BuilderConversationTurn)
                .where(
                    db.BuilderConversationTurn.id == tid,
                    db.BuilderConversationTurn.state == "planning",
                    db.BuilderConversationTurn.input == original,
                    _json(db.BuilderConversationTurn.result, None),
                )
                .values(
                    state="unknown",
                    result={
                        "decision": "unavailable",
                        "code": "BUILDER_SEMANTIC_RESULT_UNKNOWN",
                        "provider_result": provider_result,
                        "retry_automatically": False,
                    },
                )
            )
            await s.commit()
        if isinstance(exc, HTTPException) and exc.status_code in {401, 403}:
            raise
        raise HTTPException(
            503,
            {"code": "BUILDER_SEMANTIC_RESULT_UNKNOWN", "turn_id": tid, "message": "Read the original request; do not retry automatically"},
        ) from None


@router.post("/{sid}/turns/{tid}/intent-confirm")
async def confirm_intent(sid: str, tid: str, body: IntentInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    token = _token(request)
    await _identity(token, op)
    context = await current_context(sid, request, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.id == tid,
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
            )
        )
        if turn is None or turn.input.get("semantic_protocol") != PROTOCOL:
            fail()
        existing = await s.scalar(
            select(db.BuilderActionRecord).where(
                db.BuilderActionRecord.session_id == sid, db.BuilderActionRecord.request_id == "semantic-" + tid
            )
        )
        if existing is not None:
            old = existing.payload.get(WITNESS_KEY)
            if type(old) is not dict or old.get("turn_id") != tid:
                fail()
            same(old.get("intent"), body.model_dump())
            same(existing.payload_digest, payload_digest(existing.payload))
            return {"action": sessions.action_view(existing), "session": sessions.session_view(target), "replayed": True}
        selected = _turn_version(turn.input)
        preview = turn.input.get(KEY)
        if type(preview) is not dict:
            fail()
        same(preview["extraction"]["protocol"], selected.PROTOCOL)
        same(body.preview_digest, preview["preview_digest"])
        same(body.candidate_digest, preview["candidate_digest"])
        same(body.template_profile_digest, preview["template_profile_digest"])
        same(preview["preview_digest"], payload_digest({k: v for k, v in preview.items() if k != "preview_digest"}))
        bundle = preview["source_bundle"]
        await reader.recheck_source_bundle(bundle, s, sid, tid, op)
        baseline = await sessions.target_baseline(s, op, target.agent_id, target.version)
        fresh = make_preview(
            bundle,
            preview["extraction"],
            context=context,
            baseline=baseline,
            raw_response=preview["raw_response"],
            provider_binding=preview["binding"],
        )
        same(fresh, preview)
        if fresh["candidate"] is None:
            fail()
        rows = await rows_for(s, sid)
        witnessed_rows = storage(rows)
        action = await sessions.create_proposal(
            sid,
            sessions.ProposalInput(
                request_id="semantic-" + tid,
                expected_revision=bundle["scope"]["agent_revision"],
                draft=DraftPayload.model_validate(fresh["candidate"]),
                message="Explicit human confirmation of semantic preview and displayed template additions",
            ),
            op,
            s,
        )
        record = await s.get(db.BuilderActionRecord, action["action"]["id"])
        if record is None:
            fail()
        witness = {
            "protocol": WITNESS,
            "preview": deepcopy(preview),
            "intent": body.model_dump(),
            "human": {"tenant_id": op.tenant, "user_id": op.user},
            "turn_id": tid,
            "source_bundle": deepcopy(bundle),
            "candidate": deepcopy(fresh["candidate"]),
            "before_intent_history": witnessed_rows,
            "human_intent_confirmed": True,
        }
        if selected.PROTOCOL in {versions.V4, versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            witness.update(extract_protocol=selected.PROTOCOL, semantic_contract_digest=selected.contract_digest())
        if selected.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            from console_api import builder_semantic_runtime_v5 as runtime_v5

            parent = turn.input.get(runtime_v5.PARENT_KEY)
            if type(parent) is not dict or parent.get("candidate_digest") != preview["candidate_digest"]:
                fail()
            witness[runtime_v5.PARENT_KEY] = deepcopy(parent)
        witness["witness_digest"] = payload_digest(witness)
        record.payload = {**deepcopy(record.payload), WITNESS_KEY: witness}
        record.payload_digest = payload_digest(record.payload)
        final_result = {
            "decision": "propose",
            "action_id": record.id,
            "semantic_preview_digest": preview["preview_digest"],
            "human_intent_confirmed": True,
            "saved": False,
        }
        claimed = await s.execute(
            update(db.BuilderConversationTurn)
            .where(db.BuilderConversationTurn.id == tid, history_predicate(sid, op.tenant, op.user, witnessed_rows))
            .values(state="completed", result=final_result)
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            fail()
        await _identity(token, op)
        await s.commit()
        await s.refresh(record)
        await s.refresh(target)
        return {"action": sessions.action_view(record), "session": sessions.session_view(target), "replayed": False}


async def requires_guard(s, sid, aid, op):
    action = await sessions.owned_action(s, sid, aid, op)
    rows = list((await s.scalars(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))).all())
    linked = any(
        row.input.get("semantic_protocol") == PROTOCOL and type(row.result) is dict and row.result.get("action_id") == aid for row in rows
    )
    required = WITNESS_KEY in action.payload or action.request_id.startswith("semantic-") or linked
    if required and WITNESS_KEY not in action.payload:
        fail("BUILDER_SEMANTIC_WITNESS_REQUIRED")
    return required


async def validate_confirmation(sid, aid, request, op):
    """Fresh external reads before parent draft-write; returns PRIVATE typed CAS."""
    await _identity(_token(request), op)
    context = await current_context(sid, request, op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        action = await sessions.owned_action(s, sid, aid, op)
        witness = action.payload.get(WITNESS_KEY)
        if type(witness) is not dict or witness.get("protocol") != WITNESS:
            fail()
        same(witness["witness_digest"], payload_digest({k: v for k, v in witness.items() if k != "witness_digest"}))
        same(witness["human"], {"tenant_id": op.tenant, "user_id": op.user})
        same(action.payload_digest, payload_digest(action.payload))
        same(action.payload["call"]["arguments"], witness["candidate"])
        bundle = witness["source_bundle"]
        if target.revision != bundle["scope"]["session_revision"] + 1 or target.pending_action_id != aid or action.state != "pending":
            fail()
        rows = await rows_for(s, sid)
        turn = next((r for r in rows if r.id == witness["turn_id"]), None)
        if turn is None or turn.state != "completed" or turn.input.get("semantic_protocol") != PROTOCOL:
            fail()
        same(
            turn.result,
            {
                "decision": "propose",
                "action_id": aid,
                "semantic_preview_digest": witness["preview"]["preview_digest"],
                "human_intent_confirmed": True,
                "saved": False,
            },
        )
        selected = _turn_version(turn.input)
        same(witness["preview"]["extraction"]["protocol"], selected.PROTOCOL)
        if selected.PROTOCOL in {versions.V4, versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            same(witness.get("extract_protocol"), selected.PROTOCOL)
            same(witness.get("semantic_contract_digest"), selected.contract_digest())
        if selected.PROTOCOL in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
            from console_api import builder_semantic_runtime_v5 as runtime_v5

            same(turn.input.get(runtime_v5.PARENT_KEY), witness.get(runtime_v5.PARENT_KEY))
        same(turn.input.get(KEY), witness["preview"])
        original_storage = storage(rows)
        for item in original_storage:
            if item["id"] == turn.id:
                item["state"], item["result"] = "planning", None
        same(original_storage, witness["before_intent_history"])
        projected_target, projected_rows = planning_projection(target, rows, bundle)
        baseline = await sessions.target_baseline(s, op, target.agent_id, target.version)
        rebuilt = reader.build_source_bundle(projected_target, projected_rows[-1], projected_rows, baseline)
        same(rebuilt, bundle)
        fresh = make_preview(
            bundle,
            witness["preview"]["extraction"],
            context=context,
            baseline=baseline,
            raw_response=witness["preview"]["raw_response"],
            provider_binding=witness["preview"]["binding"],
        )
        same(fresh, witness["preview"])
        from console_api import builder_conversation_start as startup

        cas = {
            "startup": startup.startup_snapshot(target),
            "session_revision": target.revision,
            "agent_id": target.agent_id,
            "version": target.version,
            "action_payload": deepcopy(action.payload),
            "action_payload_digest": action.payload_digest,
            "action_result": deepcopy(action.result),
            "history": storage(rows),
            "created_at": action.created_at.isoformat(),
            "expires_at": action.expires_at.isoformat(),
        }
        return {
            "protocol": WITNESS,
            "sid": sid,
            "aid": aid,
            "tenant": op.tenant,
            "user": op.user,
            "cas": cas,
            "cas_digest": payload_digest(cas),
        }


def cas_predicate(guard, *, after_claim=False):
    same(guard["cas_digest"], payload_digest(guard["cas"]))
    if guard.get("protocol") != WITNESS or type(after_claim) is not bool:
        fail()
    c = guard["cas"]
    from console_api import builder_conversation_start as startup

    return and_(
        exists(
            select(db.BuilderSession.id).where(
                db.BuilderSession.id == guard["sid"],
                db.BuilderSession.tenant_id == guard["tenant"],
                db.BuilderSession.user_id == guard["user"],
                db.BuilderSession.agent_id == c["agent_id"],
                db.BuilderSession.version == c["version"],
                db.BuilderSession.revision == c["session_revision"] + int(after_claim),
                db.BuilderSession.pending_action_id == guard["aid"],
                *startup.startup_predicates(c["startup"]),
            )
        ),
        exists(
            select(db.BuilderActionRecord.id).where(
                db.BuilderActionRecord.id == guard["aid"],
                db.BuilderActionRecord.session_id == guard["sid"],
                db.BuilderActionRecord.tenant_id == guard["tenant"],
                db.BuilderActionRecord.user_id == guard["user"],
                db.BuilderActionRecord.state == ("executing" if after_claim else "pending"),
                db.BuilderActionRecord.payload == c["action_payload"],
                db.BuilderActionRecord.payload_digest == c["action_payload_digest"],
                _json(db.BuilderActionRecord.result, c["action_result"]),
                db.BuilderActionRecord.created_at == datetime.fromisoformat(c["created_at"]),
                db.BuilderActionRecord.expires_at == datetime.fromisoformat(c["expires_at"]),
                db.BuilderActionRecord.expires_at > datetime.now(UTC),
            )
        ),
        history_predicate(guard["sid"], guard["tenant"], guard["user"], c["history"]),
    )


@router.post("/{sid}/turns/{tid}/cancel")
async def cancel(sid: str, tid: str, body: CancelInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    """Explicit logical abandonment only; no remote physical-stop claim."""
    await _identity(_token(request), op)
    async with db.SessionLocal() as s:
        target = await sessions.owned_session(s, sid, op)
        rows = await rows_for(s, sid)
        turn = next((row for row in rows if row.id == tid), None)
        if turn is None or turn.input.get("semantic_protocol") != PROTOCOL:
            fail()
        same(turn.input_digest, body.input_digest)
        if turn.state == "cancelled":
            return {"turn": view(turn), "replayed": True}
        is_v5 = turn.input.get("semantic_extract_protocol") in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}
        if (
            turn.state not in {"planning", "unknown"}
            or target.pending_action_id is not None
            or (turn.state == "planning" and KEY not in turn.input and not is_v5)
        ):
            fail()
        previous = deepcopy(turn.result)
        changed = await s.execute(
            update(db.BuilderConversationTurn)
            .where(
                db.BuilderConversationTurn.id == tid,
                history_predicate(sid, op.tenant, op.user, storage(rows)),
                exists(
                    select(db.BuilderSession.id).where(
                        db.BuilderSession.id == sid,
                        db.BuilderSession.revision == target.revision,
                        db.BuilderSession.pending_action_id.is_(None),
                    )
                ),
            )
            .values(
                state="cancelled",
                result={
                    "decision": "cancelled",
                    "previous_result": previous,
                    "logical_only": True,
                    "physical_stop_verified": False,
                    "creates_run": is_v5,
                    **(
                        {
                            "runtime_run_id": (turn.input.get("semantic_managed_request_v1") or {}).get("run_id"),
                            "runtime_admission_status": "unknown",
                        }
                        if is_v5
                        else {}
                    ),
                },
            )
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            fail()
        await s.commit()
        await s.refresh(turn)
        return {"turn": view(turn), "replayed": False}
