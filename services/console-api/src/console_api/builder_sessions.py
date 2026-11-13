"""Persistent, human-confirmed draft assistance; no model or tool dispatcher.

The only dispatched action is a local Console draft transaction. Its frozen
proposal, draft write and completed receipt commit together. External/Runtime
side effects are deliberately outside this B1 adapter.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import Operator, Role, assert_assigned, require
from .builder_contracts import BuilderToolCall, DraftPayload, canonical_json, payload_digest
from .capability_catalog import CatalogRoute
from .db import Agent, AgentVersion, BuilderActionRecord, BuilderConversationTurn, BuilderSession, SessionLocal
from .draft_service import AgentDraft, save_draft

router = APIRouter(prefix="/builder", tags=["builder"], route_class=CatalogRoute)


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SessionInput(StrictInput):
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)


class ProposalInput(StrictInput):
    request_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0)
    draft: DraftPayload
    message: str = Field(default="", max_length=6000)


class ConfirmInput(StrictInput):
    payload_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


def now() -> datetime:
    return datetime.now(UTC)


def session_view(row: BuilderSession) -> dict[str, Any]:
    return {"id": row.id, "agent_id": row.agent_id, "version": row.version,
            "revision": row.revision, "pending_action_id": row.pending_action_id,
            "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
            "mode": "manual_assisted", "autonomous_model_available": False}


def action_view(row: BuilderActionRecord) -> dict[str, Any]:
    baseline = row.payload.get("baseline") or {}
    proposed = row.payload.get("call", {}).get("arguments", {})
    differences = [{"field": key, "before": baseline.get(key), "after": proposed.get(key)}
                   for key in ("system_prompt", "model_alias", "harness", "config")
                   if canonical_json(baseline.get(key)) != canonical_json(proposed.get(key))]
    return {"id": row.id, "request_id": row.request_id, "state": row.state,
            "payload": row.payload, "payload_digest": row.payload_digest, "result": row.result,
            "diff": differences, "replacement_semantics": "full_snapshot",
            "created_at": row.created_at.isoformat(), "expires_at": row.expires_at.isoformat()}


async def target_baseline(s: AsyncSession, op: Operator, agent_id: str, version: str) -> dict[str, Any] | None:
    if agent_id.startswith("platform-builder-"):
        raise HTTPException(403, "Platform managed Builder is not a user-editable target")
    # New target creation retains the existing ADMIN policy; existing targets
    # always require current assignment before any configuration is disclosed.
    agent = await s.scalar(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == agent_id))
    if agent is not None:
        await assert_assigned(s, op, agent_id)
    row = await s.scalar(select(AgentVersion).where(
        AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.version == version))
    if row is None:
        return None
    return {"agent_id": row.agent_id, "version": row.version, "revision": row.revision,
            "status": row.status, "system_prompt": row.system_prompt, "model_alias": row.model_alias,
            "harness": row.harness, "config": row.config}


async def owned_session(s: AsyncSession, sid: str, op: Operator) -> BuilderSession:
    row = await s.scalar(select(BuilderSession).where(
        BuilderSession.id == sid, BuilderSession.tenant_id == op.tenant, BuilderSession.user_id == op.user))
    if row is None:
        raise HTTPException(404, "Builder session unavailable")
    await target_baseline(s, op, row.agent_id, row.version)
    return row


async def owned_action(s: AsyncSession, sid: str, aid: str, op: Operator) -> BuilderActionRecord:
    row = await s.scalar(select(BuilderActionRecord).where(
        BuilderActionRecord.id == aid, BuilderActionRecord.session_id == sid,
        BuilderActionRecord.tenant_id == op.tenant, BuilderActionRecord.user_id == op.user))
    if row is None:
        raise HTTPException(404, "Builder action unavailable")
    return row


@router.post("/sessions", status_code=201)
async def create_session(body: SessionInput, response: Response, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        baseline = await target_baseline(s, op, body.agent_id, body.version)
        if baseline and baseline["status"] != "draft":
            raise HTTPException(409, "published versions are immutable; choose a new draft version")
        stamp = now()
        row = BuilderSession(id=uuid4().hex, tenant_id=op.tenant, user_id=op.user,
                             agent_id=body.agent_id, version=body.version, pending_action_id=None,
                             revision=1, created_at=stamp, updated_at=stamp)
        s.add(row)
        await s.commit()
        return {"session": session_view(row), "baseline": baseline, "actions": []}


@router.get("/sessions")
async def list_sessions(response: Response, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        rows = (await s.scalars(select(BuilderSession).where(
            BuilderSession.tenant_id == op.tenant, BuilderSession.user_id == op.user
        ).order_by(BuilderSession.updated_at.desc()).limit(100))).all()
        visible = []
        for row in rows:
            try:
                await target_baseline(s, op, row.agent_id, row.version)
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            visible.append(session_view(row))
        return {"sessions": visible, "mode": "manual_assisted", "autonomous_model_available": False}


@router.get("/sessions/{sid}")
async def read_session(sid: str, response: Response, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        row = await owned_session(s, sid, op)
        actions = (await s.scalars(select(BuilderActionRecord).where(
            BuilderActionRecord.session_id == sid, BuilderActionRecord.tenant_id == op.tenant,
            BuilderActionRecord.user_id == op.user).order_by(BuilderActionRecord.created_at))).all()
        baseline = await target_baseline(s, op, row.agent_id, row.version)
        return {"session": session_view(row), "baseline": baseline, "actions": [action_view(a) for a in actions]}


async def create_proposal(sid: str, body: ProposalInput, op: Operator, s: AsyncSession) -> dict[str, Any]:
    """Flush a frozen proposal in the caller's transaction; never commit it.

    Conversation results can therefore commit atomically with their proposal.
    The caller must roll back on any exception and never treat this as a receipt.
    """
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    row = await owned_session(s, sid, op)
    call = BuilderToolCall.model_validate({"action": "save_draft", "request_id": body.request_id,
        "agent_id": row.agent_id, "version": row.version, "expected_revision": body.expected_revision,
        "arguments": body.draft.model_dump(mode="python")})
    intent = {"tenant_id": op.tenant, "user_id": op.user,
              "call": call.model_dump(mode="json"), "message": body.message}
    fingerprint = payload_digest(intent)
    existing = await s.scalar(select(BuilderActionRecord).where(
        BuilderActionRecord.session_id == sid, BuilderActionRecord.request_id == body.request_id))
    if existing:
        if existing.payload.get("intent_digest") != fingerprint:
            raise HTTPException(409, "request_id already bound to a different proposal")
        return {"action": action_view(existing), "session": session_view(row), "replayed": True}
    baseline = await target_baseline(s, op, row.agent_id, row.version)
    revision = baseline["revision"] if baseline else 0
    if revision != body.expected_revision:
        raise HTTPException(409, "draft revision conflict; read current draft and propose again")
    if baseline and baseline["status"] != "draft":
        raise HTTPException(409, "published versions are immutable")
    if row.pending_action_id:
        raise HTTPException(409, "resolve the current pending proposal before proposing another")
    stamp = now()
    payload = json.loads(canonical_json({**intent, "intent_digest": fingerprint, "baseline": baseline}))
    action = BuilderActionRecord(id=uuid4().hex, session_id=sid, tenant_id=op.tenant, user_id=op.user,
        request_id=body.request_id, payload=payload, payload_digest=payload_digest(payload),
        state="pending", result=None, created_at=stamp, expires_at=stamp + timedelta(minutes=15))
    claimed = await s.execute(update(BuilderSession).where(
        BuilderSession.id == sid, BuilderSession.revision == row.revision,
        BuilderSession.pending_action_id.is_(None)
    ).values(pending_action_id=action.id, revision=row.revision + 1, updated_at=stamp).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        raise HTTPException(409, "session changed; reload before proposing again")
    s.add(action)
    await s.flush()
    await s.refresh(row)
    return {"action": action_view(action), "session": session_view(row), "replayed": False}


@router.post("/sessions/{sid}/proposals", status_code=201)
async def propose(sid: str, body: ProposalInput, response: Response,
                  op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        try:
            result = await create_proposal(sid, body, op, s)
            await s.commit()
            return result
        except IntegrityError as exc:
            await s.rollback()
            raise HTTPException(409, "concurrent proposal; reload the persisted session") from exc


@router.get("/sessions/{sid}/actions/{aid}")
async def read_receipt(sid: str, aid: str, response: Response,
                       op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    """Read-only recovery after a lost confirmation response; never dispatch."""
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        await owned_session(s, sid, op)
        action = await owned_action(s, sid, aid, op)
        return {"action": action_view(action)}


@router.post("/sessions/{sid}/actions/{aid}/confirm")
async def confirm(sid: str, aid: str, body: ConfirmInput, request: Request, response: Response,
                  op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        row = await owned_session(s, sid, op)
        observed_confirmation_revision = row.revision
        action = await owned_action(s, sid, aid, op)
        if action.payload_digest != body.payload_digest or payload_digest(action.payload) != action.payload_digest:
            raise HTTPException(409, "proposal digest changed; reload before confirming")
        if action.state == "completed":
            return {"action": action_view(action), "replayed": True}
        if action.state != "pending" or row.pending_action_id != aid:
            raise HTTPException(409, "action is not pending; read its receipt")
        active = await s.scalar(select(BuilderConversationTurn.id).where(
            BuilderConversationTurn.session_id == sid,
            BuilderConversationTurn.tenant_id == op.tenant,
            BuilderConversationTurn.user_id == op.user,
            BuilderConversationTurn.state.in_(["planning", "unknown"])))
        if active:
            raise HTTPException(409, "planning is unresolved; read or cancel the original turn before confirming")
        if not action.created_at <= now() < action.expires_at:
            raise HTTPException(409, "proposal expired; cancel and propose again")
        payload = action.payload
        call = BuilderToolCall.model_validate(payload["call"])
        if (payload.get("tenant_id") != op.tenant or payload.get("user_id") != op.user
                or call.agent_id != row.agent_id or call.version != row.version
                or call.request_id != action.request_id or call.action.value != "save_draft"):
            raise HTTPException(409, "proposal binding invalid")
        from .builder_skill_save import validate_change

        baseline = await target_baseline(s, op, call.agent_id, call.version)
        if (baseline["revision"] if baseline else 0) != call.expected_revision:
            raise HTTPException(409, "draft changed; reload before confirming")
        await validate_change(sid, call.arguments, baseline, request, op)
        if not action.created_at <= now() < action.expires_at:
            raise HTTPException(409, "proposal expired; cancel and propose again")
        # Serialize confirmation with conversation registration/revision. An
        # earlier read must not allow a stale confirmation to win afterwards.
        session_claim = await s.execute(update(BuilderSession).where(
            BuilderSession.id == sid, BuilderSession.revision == observed_confirmation_revision,
            BuilderSession.pending_action_id == aid
        ).values(revision=observed_confirmation_revision + 1, updated_at=now()).execution_options(synchronize_session=False))
        if session_claim.rowcount != 1:
            raise HTTPException(409, "session changed; reload before confirming")
        claimed = await s.execute(update(BuilderActionRecord).where(
            BuilderActionRecord.id == aid, BuilderActionRecord.state == "pending"
        ).values(state="executing").execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(409, "action changed; read its receipt")
        from . import builder_multiturn_confirm_v1 as managed_confirm
        original_managed_turn = await s.scalar(select(BuilderConversationTurn).where(
            BuilderConversationTurn.session_id == sid, BuilderConversationTurn.tenant_id == op.tenant,
            BuilderConversationTurn.user_id == op.user,
            BuilderConversationTurn.id == action.request_id.removeprefix('conversation-')))
        if original_managed_turn and (original_managed_turn.input.get('managed_run') or {}).get('agent_version') == 'managed-builder-v25':
            from . import builder_multiturn_v25_service as managed_confirm
        elif original_managed_turn and (original_managed_turn.input.get('managed_run') or {}).get('agent_version') == 'managed-builder-v24':
            from . import builder_multiturn_v24_service as managed_confirm
        needs_managed_guard = await managed_confirm.requires_guard(s, sid, aid, op)
        from . import builder_semantic_service_v1 as semantic_confirm
        needs_semantic_guard = await semantic_confirm.requires_guard(s, sid, aid, op)
        async def verify_managed_before_write(transaction):
            for required, verifier in ((needs_managed_guard, managed_confirm), (needs_semantic_guard, semantic_confirm)):
                if required:
                    guard = await verifier.validate_confirmation(sid, aid, request, op)
                    matches = await transaction.scalar(select(verifier.cas_predicate(guard, after_claim=True)))
                    if matches is not True:
                        raise HTTPException(409, "Proposal source changed; nothing saved")
        # Shared draft service enforces current assignment, resources, quota,
        # immutability and CAS again. A failure rolls back claim + draft + audit.
        saved = await save_draft(AgentDraft.model_validate({"agent_id": call.agent_id, "version": call.version,
            "expected_revision": call.expected_revision, **call.arguments}), request, op, session=s,
            before_write=verify_managed_before_write if needs_managed_guard or needs_semantic_guard else None)
        action.state, action.result = "completed", saved
        row.pending_action_id, row.updated_at = None, now()
        row.revision += 1
        await s.commit()
        return {"action": action_view(action), "replayed": False}


@router.post("/sessions/{sid}/actions/{aid}/cancel")
async def cancel(sid: str, aid: str, response: Response,
                 op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    async with SessionLocal() as s:
        row = await owned_session(s, sid, op)
        action = await owned_action(s, sid, aid, op)
        if action.state == "cancelled":
            return {"action": action_view(action), "replayed": True}
        if action.state != "pending" or row.pending_action_id != aid:
            raise HTTPException(409, "only pending proposals may be cancelled")
        claimed = await s.execute(update(BuilderActionRecord).where(
            BuilderActionRecord.id == aid, BuilderActionRecord.state == "pending"
        ).values(state="cancelled").execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            raise HTTPException(409, "action changed; read its receipt")
        action.state = "cancelled"
        row.pending_action_id, row.updated_at = None, now()
        row.revision += 1
        await s.commit()
        return {"action": action_view(action), "replayed": False}
