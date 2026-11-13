"""Explicit current-human closure of an original verified failed/canceled Run."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, bindparam, exists, or_, select, update

from . import builder_conversation as conversation
from . import builder_managed_client as client
from . import builder_managed_terminal_recovery as contract
from . import db
from .auth import Operator, Role, require
from .builder_contracts import payload_digest
from .capability_catalog import CatalogRoute, _token

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
BASIC = ("tenant_id", "user_id", "session_id", "turn_id", "agent_id", "version")
CLOSED = {"completed", "failed", "cancelled"}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirmed: Literal[True]
    run_id: str = Field(pattern=r"^run_[A-Za-z0-9_-]{1,124}$")
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    basis_digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("confirmed", mode="before")
    @classmethod
    def exact_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit boolean confirmation required")
        return value


def changed():
    raise HTTPException(409, "Original terminal source changed; read it again")


async def snapshot(sid, tid, request, op):
    if op.role < Role.ADMIN:
        raise HTTPException(403, "Terminal recovery denied")
    if request.query_params:
        raise HTTPException(400, "Terminal scope overrides are not accepted")
    await conversation.current_identity(_token(request), op)
    async with db.SessionLocal() as session:
        row = (
            await session.execute(
                select(
                    db.BuilderSession.agent_id,
                    db.BuilderSession.version,
                    db.BuilderSession.revision.label("session_revision"),
                    db.BuilderSession.pending_action_id,
                    db.BuilderConversationTurn.state.label("turn_state"),
                    db.BuilderConversationTurn.input,
                    db.BuilderConversationTurn.input_digest,
                    db.BuilderConversationTurn.result,
                )
                .join(db.BuilderConversationTurn, db.BuilderConversationTurn.session_id == db.BuilderSession.id)
                .where(
                    db.BuilderSession.id == sid,
                    db.BuilderSession.tenant_id == op.tenant,
                    db.BuilderSession.user_id == op.user,
                    db.BuilderConversationTurn.id == tid,
                    db.BuilderConversationTurn.tenant_id == op.tenant,
                    db.BuilderConversationTurn.user_id == op.user,
                )
            )
        ).one_or_none()
        if row is None:
            raise HTTPException(404, "Original terminal turn unavailable")
        value = dict(
            tenant_id=op.tenant,
            user_id=op.user,
            session_id=sid,
            turn_id=tid,
            agent_id=row.agent_id,
            version=row.version,
            session_revision=row.session_revision,
            pending_action_id=row.pending_action_id,
            turn_state=row.turn_state,
            turn_input=deepcopy(row.input),
            turn_input_digest=row.input_digest,
            turn_result_digest=payload_digest(row.result),
        )
        return value, deepcopy(row.result)


async def recheck(before, sid, tid, request, op):
    current, _ = await snapshot(sid, tid, request, op)
    if payload_digest(current) != payload_digest(before):
        changed()


def outer(source, *, status, proof=None, result=False, changed_state=False):
    return {
        "protocol": "builder-managed-terminal-recovery-result-v1" if result else "builder-managed-terminal-recovery-preview-v1",
        "status": status,
        "scope": {key: source[key] for key in BASIC},
        "turn_state": proof["turn_state"] if result and proof is not None else source["turn_state"],
        "proof": proof,
        **({"changed": changed_state} if result else {"eligible": proof is not None}),
        "authorizes_new_run": False,
        "executes_actions": False,
        "inference_physically_stopped": False,
    }


async def inspect(source, sid, tid, token, op):
    contract.source_basis(source, op)
    raw = await client.control("inspect", sid, tid, source["turn_input"]["managed_run"], token, op)
    return contract.verified_terminal(source, raw, op)


@router.get("/{sid}/conversation/{tid}/terminal-recovery")
async def preview(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    async with asyncio.timeout(55):
        before, _ = await snapshot(sid, tid, request, op)
        if before["turn_state"] in CLOSED:
            await recheck(before, sid, tid, request, op)
            return outer(before, status="already_closed")
        try:
            proof = await inspect(before, sid, tid, _token(request), op)
        except (ValueError, TypeError, KeyError, TimeoutError, httpx.HTTPError):
            await recheck(before, sid, tid, request, op)
            return outer(before, status="unknown")
        await recheck(before, sid, tid, request, op)
        return outer(before, status="verified_current_read", proof=proof)


@router.post("/{sid}/conversation/{tid}/terminal-recovery")
async def confirm(sid: str, tid: str, body: Confirmation, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    async with asyncio.timeout(55):
        before, previous = await snapshot(sid, tid, request, op)
        binding = before["turn_input"].get("managed_run") if type(before["turn_input"]) is dict else None
        if type(binding) is not dict or binding.get("run_id") != body.run_id or binding.get("definition_digest") != body.definition_digest:
            changed()
        if before["turn_state"] in CLOSED:
            await recheck(before, sid, tid, request, op)
            return outer(before, status="already_closed", result=True)
        try:
            proof = await inspect(before, sid, tid, _token(request), op)
            proof = contract.validate_confirmation(body.model_dump(mode="json"), proof)
        except (ValueError, TypeError, KeyError, TimeoutError, httpx.HTTPError):
            changed()
        await recheck(before, sid, tid, request, op)
        if payload_digest(previous) != proof["previous_result_digest"]:
            changed()
        outcome = deepcopy(proof["result"])
        outcome["terminal_recovery"] = {
            "protocol": proof["protocol"],
            "previous_result": previous,
            "previous_result_digest": proof["previous_result_digest"],
            "source_basis_digest": proof["source_basis_digest"],
            "runtime_terminal_digest": proof["runtime_terminal_digest"],
            "basis_digest": proof["basis_digest"],
            "scope": proof["scope"],
            "runtime_state": proof["runtime_state"],
            "authorizes_new_run": False,
            "executes_actions": False,
            "inference_physically_stopped": False,
        }
        async with db.SessionLocal() as session:
            # JSON-typed bind preserves null as well as bool/int distinctions.
            old_result = bindparam("terminal_previous_result", previous, type_=JSON)
            result_same = db.BuilderConversationTurn.result == old_result
            if previous is None:
                result_same = or_(db.BuilderConversationTurn.result.is_(None), result_same)
            current_session = exists(
                select(db.BuilderSession.id).where(
                    db.BuilderSession.id == sid,
                    db.BuilderSession.tenant_id == op.tenant,
                    db.BuilderSession.user_id == op.user,
                    db.BuilderSession.revision == before["session_revision"],
                    db.BuilderSession.pending_action_id.is_(None),
                )
            )
            updated = await session.execute(
                update(db.BuilderConversationTurn)
                .where(
                    db.BuilderConversationTurn.id == tid,
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.tenant_id == op.tenant,
                    db.BuilderConversationTurn.user_id == op.user,
                    db.BuilderConversationTurn.state == before["turn_state"],
                    db.BuilderConversationTurn.input_digest == before["turn_input_digest"],
                    db.BuilderConversationTurn.input == bindparam("terminal_previous_input", before["turn_input"], type_=JSON),
                    result_same,
                    current_session,
                )
                .values(state=proof["turn_state"], result=outcome, updated_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            if updated.rowcount != 1:
                await session.rollback()
                changed()
            await session.commit()
        return outer(before, status="reconciled", proof=proof, result=True, changed_state=True)
