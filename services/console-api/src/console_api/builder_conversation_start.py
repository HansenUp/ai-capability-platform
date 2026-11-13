"""Natural-language entry with one durable intent and one initial planning claim.

Session creation is not Agent creation. A crash before the initial turn is recorded
stays unknown; neither a repeated POST nor GET silently invokes the planner again.
"""

import os
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import builder_conversation as conversation
from . import builder_sessions as sessions
from . import db
from .auth import Operator, Role, require
from .builder_contracts import payload_digest
from .capability_catalog import CatalogRoute, _identity, _token

router = APIRouter(prefix="/builder/conversation-starts", route_class=CatalogRoute)
PROTOCOL = "builder-conversation-start-v1"


class Start(sessions.StrictInput):
    request_id: Annotated[UUID, Field(strict=False)]
    planning_mode: Literal["managed-runtime-v1"] | None = None
    planning_protocol: (
        Literal[
            "builder-semantic-extract-v5",
            "builder-semantic-extract-v6",
            "builder-semantic-extract-v7",
            "builder-semantic-extract-v8",
            "builder-semantic-extract-v9",
        ]
        | None
    ) = None
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("nonblank initial requirement required")
        return value


def session_id(request_id: UUID, op: Operator):
    return payload_digest({"protocol": PROTOCOL, "tenant_id": op.tenant, "user_id": op.user, "request_id": str(request_id)})


async def identity(request, op):
    if request.query_params:
        raise HTTPException(400, "conversation start scope overrides not accepted")
    await _identity(_token(request), op)


def pinned_protocol(row):
    from console_api import builder_semantic_versions_v1 as versions

    protocol = row.startup_planning_protocol
    if protocol is None:
        if row.startup_planning_contract_digest is not None:
            raise HTTPException(409, "Legacy startup cannot carry semantic contract metadata")
        return None
    if protocol not in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
        raise HTTPException(409, "Original startup protocol unavailable")
    selected = versions.get(protocol)
    if row.startup_planning_contract_digest != selected.contract_digest():
        raise HTTPException(409, "Original startup semantic contract changed")
    return protocol


def choose_new_protocol(body):
    from console_api import builder_semantic_versions_v1 as versions

    configured = os.environ.get("CONSOLE_BUILDER_SEMANTIC_VERSION", versions.NEW_PROTOCOL)
    if configured not in {versions.V3, versions.V4, versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}:
        raise HTTPException(503, "Current startup planning protocol unavailable")
    chosen = (
        configured
        if configured in {versions.V5, versions.V6, versions.V7, versions.V8, versions.V9}
        and body.planning_mode is None
        and not body.message.lstrip().startswith("/")
        else None
    )
    if body.planning_protocol is not None and body.planning_protocol != chosen:
        raise HTTPException(409, "Explicit startup protocol is not the currently enabled route")
    return chosen


def startup_snapshot(row):
    fields = (
        "tenant_id",
        "user_id",
        "agent_id",
        "version",
        "startup_request_id",
        "startup_message",
        "startup_input_digest",
        "startup_planning_protocol",
        "startup_planning_contract_digest",
    )
    return {key: getattr(row, key) for key in fields}


def startup_predicates(row):
    """Bind the observed original startup route across asynchronous reads."""
    values = row if type(row) is dict else startup_snapshot(row)
    return [
        getattr(db.BuilderSession, key).is_(None) if value is None else getattr(db.BuilderSession, key) == value
        for key, value in values.items()
    ]


async def observed(request_id: UUID, op: Operator, replayed=True):
    sid = session_id(request_id, op)
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        if row.startup_request_id != str(request_id) or row.agent_id != "agent-" + sid[:32] or row.version != "1":
            raise HTTPException(409, "startup session binding invalid")
        turn = await s.scalar(
            select(db.BuilderConversationTurn).where(
                db.BuilderConversationTurn.session_id == sid,
                db.BuilderConversationTurn.tenant_id == op.tenant,
                db.BuilderConversationTurn.user_id == op.user,
                db.BuilderConversationTurn.request_id == "start-" + str(request_id),
            )
        )
        if turn is not None and (turn.input.get("message") != row.startup_message or turn.input.get("expected_revision") != 0):
            raise HTTPException(409, "initial turn binding invalid")
        protocol = pinned_protocol(row)
        if protocol is not None and turn is not None:
            from console_api import builder_semantic_service_v1 as semantic_service
            from console_api import builder_semantic_versions_v1 as versions

            try:
                original_protocol = versions.of_turn(turn.input).PROTOCOL
            except ValueError as exc:
                raise HTTPException(409, "Original startup Turn contract differs") from exc
            if turn.input.get("semantic_protocol") != semantic_service.PROTOCOL or original_protocol != protocol:
                raise HTTPException(409, "Original startup Turn protocol differs")
            displayed_turn = semantic_service.view(turn)
        else:
            if turn is not None and turn.input.get("semantic_protocol") is not None:
                raise HTTPException(409, "Legacy startup cannot be reinterpreted as semantic")
            displayed_turn = conversation.view(turn) if turn is not None else None
        state = turn.state if turn is not None else "unknown"
        if state == "cancelled":
            state = "failed"
        if state not in {"completed", "failed", "planning", "unknown"}:
            state = "unknown"
        return {
            "protocol": PROTOCOL,
            "request_id": str(request_id),
            "session_id": sid,
            "tenant_id": op.tenant,
            "user_id": op.user,
            "agent_id": row.agent_id,
            "version": row.version,
            "state": state,
            "session": sessions.session_view(row),
            "turn": displayed_turn,
            "replayed": replayed,
            **({"planning_protocol": protocol} if protocol is not None else {}),
        }


@router.get("/{request_id}")
async def read(request_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await identity(request, op)
    return await observed(request_id, op)


@router.post("")
async def start(body: Start, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await identity(request, op)
    sid = session_id(body.request_id, op)
    intent_digest = payload_digest(body.model_dump(mode="json", exclude_none=True))
    created = False
    async with db.SessionLocal() as s:
        existing = await s.get(db.BuilderSession, sid)
        if existing is not None:
            if existing.tenant_id != op.tenant or existing.user_id != op.user or existing.startup_input_digest != intent_digest:
                raise HTTPException(409, "startup identifier already bound to different intent")
            pinned_protocol(existing)
        else:
            chosen_protocol = choose_new_protocol(body)
            from console_api import builder_semantic_versions_v1 as versions

            agent = "agent-" + sid[:32]
            if await s.scalar(select(db.Agent.id).where(db.Agent.tenant_id == op.tenant, db.Agent.agent_id == agent)) is not None:
                raise HTTPException(409, "generated target already exists; cannot treat startup as an edit")
            stamp = sessions.now()
            row = db.BuilderSession(
                id=sid,
                tenant_id=op.tenant,
                user_id=op.user,
                agent_id=agent,
                version="1",
                pending_action_id=None,
                revision=1,
                created_at=stamp,
                updated_at=stamp,
                startup_request_id=str(body.request_id),
                startup_message=body.message,
                startup_input_digest=intent_digest,
                startup_planning_protocol=chosen_protocol,
                startup_planning_contract_digest=versions.get(chosen_protocol).contract_digest() if chosen_protocol else None,
            )
            s.add(row)
            try:
                await s.commit()
                created = True
            except IntegrityError:
                await s.rollback()
                other = await s.get(db.BuilderSession, sid)
                if other is None or other.startup_input_digest != intent_digest or other.tenant_id != op.tenant or other.user_id != op.user:
                    raise HTTPException(409, "concurrent startup intent conflict") from None
    if created:
        try:
            if chosen_protocol is not None:
                from console_api import builder_semantic_service_v1 as semantic_service

                await semantic_service.plan(
                    sid,
                    semantic_service.PlanInput(request_id="start-" + str(body.request_id), message=body.message, expected_revision=0),
                    request,
                    op,
                )
            else:
                await conversation.plan(
                    sid,
                    conversation.TurnInput(
                        request_id="start-" + str(body.request_id),
                        message=body.message,
                        expected_revision=0,
                        planning_mode=body.planning_mode,
                    ),
                    request,
                    op,
                )
        except HTTPException as exc:
            if exc.status_code in {401, 403, 404}:
                raise
            # The session/turn is durable. Never infer that a rejected HTTP reply
            # means no work occurred; observe it without calling the planner again.
    return await observed(body.request_id, op, replayed=not created)


@router.post("/{request_id}/cancel")
async def cancel(request_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    await identity(request, op)
    sid = session_id(request_id, op)
    turn_request_id = "start-" + str(request_id)
    cancel_id = None
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        if (
            row.startup_request_id != str(request_id)
            or row.agent_id != "agent-" + sid[:32]
            or row.version != "1"
            or not isinstance(row.startup_message, str)
        ):
            raise HTTPException(409, "startup binding invalid; read authoritative session")
        historical = {"request_id": str(request_id), "message": row.startup_message}
        managed = {**historical, "planning_mode": "managed-runtime-v1"}
        protocol = pinned_protocol(row)
        explicit_semantic = {**historical, "planning_protocol": protocol}
        if row.startup_input_digest not in {payload_digest(historical), payload_digest(managed), payload_digest(explicit_semantic)}:
            raise HTTPException(409, "startup intent digest invalid; no cancellation applied")
        query = select(db.BuilderConversationTurn).where(
            db.BuilderConversationTurn.session_id == sid,
            db.BuilderConversationTurn.tenant_id == op.tenant,
            db.BuilderConversationTurn.user_id == op.user,
            db.BuilderConversationTurn.request_id == turn_request_id,
        )
        turn = await s.scalar(query)
        if turn is None:
            claimed = await s.execute(
                update(db.BuilderSession)
                .where(
                    db.BuilderSession.id == sid,
                    db.BuilderSession.revision == row.revision,
                    db.BuilderSession.pending_action_id.is_(None),
                    *startup_predicates(row),
                )
                .values(revision=row.revision + 1)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount == 1:
                stamp = sessions.now()
                if protocol is not None:
                    from console_api import builder_human_source_reader_v1 as reader
                    from console_api import builder_semantic_service_v1 as semantic_service
                    from console_api import builder_semantic_versions_v1 as versions

                    if row.pending_action_id is not None or await sessions.target_baseline(s, op, row.agent_id, row.version) is not None:
                        raise HTTPException(409, "Unissued startup target changed")
                    body = semantic_service.PlanInput(request_id=turn_request_id, message=row.startup_message, expected_revision=0)
                    original = body.model_dump()
                    fingerprint = payload_digest(original)
                    inputs = {
                        **original,
                        "baseline": None,
                        "source_scope": reader.source_scope_for_creation(row, None, claimed_session_revision=row.revision + 1),
                        "semantic_protocol": semantic_service.PROTOCOL,
                        "semantic_extract_protocol": protocol,
                        "semantic_extract_contract_digest": versions.get(protocol).contract_digest(),
                        "startup_zero_dispatch_v1": {
                            "protocol": "builder-semantic-startup-zero-dispatch-v1",
                            "request_id": str(request_id),
                            "source_input_digest": fingerprint,
                        },
                    }
                    result = {
                        "decision": "cancelled",
                        "logical_only": True,
                        "physical_stop_verified": False,
                        "creates_run": False,
                        "runtime_run_id": None,
                        "runtime_admission_status": "not_dispatched",
                    }
                else:
                    body = conversation.TurnInput(
                        request_id=turn_request_id,
                        message=row.startup_message,
                        expected_revision=0,
                        planning_mode="managed-runtime-v1" if row.startup_input_digest == payload_digest(managed) else None,
                    )
                    inputs, result = body.model_dump(exclude_none=True), None
                    fingerprint = payload_digest(inputs)
                s.add(
                    db.BuilderConversationTurn(
                        id=uuid4().hex,
                        session_id=sid,
                        tenant_id=op.tenant,
                        user_id=op.user,
                        request_id=turn_request_id,
                        input=inputs,
                        input_digest=fingerprint,
                        state="cancelled",
                        result=result,
                        created_at=stamp,
                        updated_at=stamp,
                    )
                )
                try:
                    await s.commit()
                except IntegrityError:
                    await s.rollback()
            else:
                await s.rollback()
            turn = await s.scalar(query)
        if turn is not None and turn.state in {"planning", "unknown"}:
            cancel_id = turn.id
    if cancel_id is not None:
        try:
            if protocol is not None:
                from console_api import builder_semantic_service_v1 as semantic_service

                async with db.SessionLocal() as read:
                    original_turn = await read.get(db.BuilderConversationTurn, cancel_id)
                    fingerprint = original_turn.input_digest
                await semantic_service.cancel(sid, cancel_id, semantic_service.CancelInput(input_digest=fingerprint), request, op)
            else:
                await conversation.cancel_turn(sid, cancel_id, op, request)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            # A competing completion/cancellation is read, never replayed.
    return await observed(request_id, op)
