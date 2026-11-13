"""Owned pending-proposal revisions in the caller's existing transaction.

No Agent save, permission grant, model confirmation or commit occurs here. Every
exception requires caller rollback; turn persistence and replacement share that
same transaction. No nested SQLite savepoint may accidentally commit the action.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import builder_sessions as sessions
from .auth import Operator, Role
from .builder_contracts import BuilderToolCall, DraftPayload, canonical_json, payload_digest
from .db import AgentVersion, BuilderActionRecord, BuilderSession


class PendingRevisionBasis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    protocol: Literal["builder-pending-revision-basis-v1"] = "builder-pending-revision-basis-v1"
    session_id: str = Field(min_length=1, max_length=64)
    tenant_id: str = Field(min_length=1, max_length=64)
    user_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    action_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    action_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_revision: int = Field(ge=0)
    session_revision: int = Field(ge=1)
    agent_baseline_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    pending_draft_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: str = Field(min_length=1, max_length=64)
    expires_at: str = Field(min_length=1, max_length=64)


@dataclass(frozen=True)
class PendingRevisionSource:
    basis: PendingRevisionBasis
    pending_draft_json: str
    agent_baseline_json: str

    @property
    def draft(self) -> dict:
        return json.loads(self.pending_draft_json)

    @property
    def agent_baseline(self) -> dict | None:
        return json.loads(self.agent_baseline_json)

    def metadata(self) -> dict:
        """Primitive-only basis; never duplicates the full pending draft."""
        return self.basis.model_dump(mode="json")


def _scope(sid, op, basis=None):
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    if basis and (basis.session_id, basis.tenant_id, basis.user_id) != (sid, op.tenant, op.user):
        raise HTTPException(404, "Pending revision source unavailable")


async def _session(s, sid, op):
    row = await sessions.owned_session(s, sid, op)
    await s.refresh(row)
    if (row.tenant_id, row.user_id) != (op.tenant, op.user):
        raise HTTPException(404, "Pending revision source unavailable")
    return row


async def _baseline(s, op, row):
    await sessions.target_baseline(s, op, row.agent_id, row.version)
    version = await s.scalar(select(AgentVersion).where(
        AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == row.agent_id,
        AgentVersion.version == row.version).execution_options(populate_existing=True))
    if version is None:
        return None
    return {key: getattr(version, key) for key in (
        "agent_id", "version", "revision", "status", "system_prompt", "model_alias", "harness", "config")}


async def _checked(s, sid, op, action_id, action_digest, expected_revision):
    _scope(sid, op)
    if (type(action_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", action_id)
            or type(action_digest) is not str or not re.fullmatch(r"[a-f0-9]{64}", action_digest)
            or type(expected_revision) is not int or expected_revision < 0):
        raise HTTPException(422, "Exact pending action, digest and Agent revision required")
    row = await _session(s, sid, op)
    action = await sessions.owned_action(s, sid, action_id, op)
    await s.refresh(action)
    if (action.session_id, action.tenant_id, action.user_id) != (sid, op.tenant, op.user):
        raise HTTPException(404, "Pending revision source unavailable")
    try:
        sealed_digest = payload_digest(action.payload)
        call = BuilderToolCall.model_validate(action.payload["call"])
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise HTTPException(409, "Pending revision payload invalid") from exc
    if (action.payload_digest != action_digest or sealed_digest != action_digest
            or row.pending_action_id != action_id or action.state != "pending"):
        raise HTTPException(409, "Pending revision source changed")
    payload = action.payload
    if ((payload.get("tenant_id"), payload.get("user_id"), call.agent_id, call.version, call.request_id)
            != (op.tenant, op.user, row.agent_id, row.version, action.request_id)
            or call.action.value != "save_draft" or call.expected_revision != expected_revision):
        raise HTTPException(409, "Pending revision target binding invalid")
    baseline = await _baseline(s, op, row)
    if ((baseline["revision"] if baseline else 0) != expected_revision
            or (baseline is not None and baseline["status"] != "draft")
            or payload_digest(payload.get("baseline")) != payload_digest(baseline)):
        raise HTTPException(409, "Agent baseline changed; pending revision is stale")
    if not action.created_at <= sessions.now() < action.expires_at:
        raise HTTPException(409, "Pending revision source expired")
    draft = DraftPayload.model_validate(call.arguments).model_dump(mode="json")
    return row, action, baseline, draft


async def prepare_pending_revision(s: AsyncSession, sid: str, op: Operator, *, action_id: str,
                                   action_digest: str, expected_revision: int) -> PendingRevisionSource:
    row, action, baseline, draft = await _checked(s, sid, op, action_id, action_digest, expected_revision)
    basis = PendingRevisionBasis(session_id=sid, tenant_id=op.tenant, user_id=op.user,
        agent_id=row.agent_id, version=row.version, action_id=action.id, action_digest=action.payload_digest,
        expected_revision=expected_revision, session_revision=row.revision,
        agent_baseline_digest=payload_digest(baseline), pending_draft_digest=payload_digest(draft),
        created_at=action.created_at.isoformat(), expires_at=action.expires_at.isoformat())
    return PendingRevisionSource(basis, canonical_json(draft), canonical_json(baseline))


def _fingerprint(basis, op, request_id, message, draft):
    call = BuilderToolCall.model_validate({"action": "save_draft", "request_id": request_id,
        "agent_id": basis.agent_id, "version": basis.version, "expected_revision": basis.expected_revision,
        "arguments": draft.model_dump(mode="json")})
    return payload_digest({"tenant_id": op.tenant, "user_id": op.user,
                           "call": call.model_dump(mode="json"), "message": message})


async def replace_pending_revision(s: AsyncSession, sid: str, op: Operator, *, basis: PendingRevisionBasis | PendingRevisionSource,
                                   expected_session_revision: int, request_id: str, message: str,
                                   draft: DraftPayload) -> dict:
    basis = basis.basis if isinstance(basis, PendingRevisionSource) else basis
    basis = PendingRevisionBasis.model_validate(basis.model_dump(mode="python"))
    _scope(sid, op, basis)
    if type(expected_session_revision) is not int or expected_session_revision < basis.session_revision:
        raise HTTPException(409, "Claimed planning session revision invalid")
    body = sessions.ProposalInput(request_id=request_id, message=message,
                                  expected_revision=basis.expected_revision, draft=draft)
    row = await _session(s, sid, op)
    if (row.agent_id, row.version) != (basis.agent_id, basis.version):
        raise HTTPException(409, "Revision target changed")
    linkage = {**basis.model_dump(mode="json"), "claimed_session_revision": expected_session_revision}
    existing = await s.scalar(select(BuilderActionRecord).where(
        BuilderActionRecord.session_id == sid, BuilderActionRecord.request_id == request_id))
    if existing is not None:
        old = await sessions.owned_action(s, sid, basis.action_id, op)
        if ((existing.tenant_id, existing.user_id) != (op.tenant, op.user)
                or payload_digest(existing.payload) != existing.payload_digest
                or payload_digest(existing.payload.get("revision_basis")) != payload_digest(linkage)
                or existing.payload.get("intent_digest") != _fingerprint(basis, op, request_id, message, draft)
                or old.state != "cancelled" or type(old.result) is not dict
                or old.result.get("replaced_by_action_id") != existing.id
                or old.result.get("replacement_request_id") != request_id
                or old.result.get("basis_digest") != payload_digest(linkage)
                or old.payload_digest != basis.action_digest
                or payload_digest(old.payload) != basis.action_digest):
            raise HTTPException(409, "Revision request already bound differently")
        return {"action": sessions.action_view(existing), "session": sessions.session_view(row), "replayed": True}
    current, old, baseline, source_draft = await _checked(
        s, sid, op, basis.action_id, basis.action_digest, basis.expected_revision)
    if (current.revision != expected_session_revision
            or payload_digest(baseline) != basis.agent_baseline_digest
            or payload_digest(source_draft) != basis.pending_draft_digest
            or old.created_at.isoformat() != basis.created_at or old.expires_at.isoformat() != basis.expires_at):
        raise HTTPException(409, "Frozen revision basis changed")
    stamp = sessions.now()
    claimed = await s.execute(update(BuilderSession).where(
        BuilderSession.id == sid, BuilderSession.tenant_id == op.tenant, BuilderSession.user_id == op.user,
        BuilderSession.agent_id == basis.agent_id, BuilderSession.version == basis.version,
        BuilderSession.revision == expected_session_revision, BuilderSession.pending_action_id == old.id
    ).values(pending_action_id=None, updated_at=stamp).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        raise HTTPException(409, "Revision session changed")
    cancelled = await s.execute(update(BuilderActionRecord).where(
        BuilderActionRecord.id == old.id, BuilderActionRecord.session_id == sid,
        BuilderActionRecord.tenant_id == op.tenant, BuilderActionRecord.user_id == op.user,
        BuilderActionRecord.state == "pending", BuilderActionRecord.payload_digest == basis.action_digest,
        BuilderActionRecord.created_at <= stamp, BuilderActionRecord.expires_at > stamp
    ).values(state="cancelled").execution_options(synchronize_session=False))
    if cancelled.rowcount != 1:
        raise HTTPException(409, "Revision source changed")
    await s.refresh(current)
    replacement = await sessions.create_proposal(sid, body, op, s)
    new = await sessions.owned_action(s, sid, replacement["action"]["id"], op)
    if payload_digest(new.payload.get("baseline")) != basis.agent_baseline_digest:
        raise HTTPException(409, "Agent changed while building replacement")
    new.payload = {**new.payload, "revision_basis": linkage}
    new.payload_digest = payload_digest(new.payload)
    old.result = {"protocol": "builder-proposal-replacement-v1", "replaced_by_action_id": new.id,
                  "replacement_request_id": request_id, "basis_digest": payload_digest(linkage)}
    await s.flush()
    await s.refresh(old)
    return {"action": sessions.action_view(new), "session": sessions.session_view(current), "replayed": False}
