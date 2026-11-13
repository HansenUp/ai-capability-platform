"""Explicit stop-again for an already-cancelled owned Turn.

No migration, Console write, new Run, model call, collection, proposal or save.
Only the existing private control(inspect/cancel) transport is used.
"""

from __future__ import annotations

import asyncio
import re
from copy import deepcopy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, field_validator
from sqlalchemy import select

from console_api import builder_conversation as conversation
from console_api import builder_managed_client as client
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role, require
from console_api.builder_contracts import payload_digest
from console_api.capability_catalog import CatalogRoute, _token

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
WALL_SECONDS = 45
ACTIVE = {"working", "submitted"}
TERMINAL = {"completed", "failed", "canceled"}


class Stop(sessions.StrictInput):
    confirmed: bool
    run_id: str = Field(pattern=r"^run_[A-Za-z0-9_-]{1,124}$")
    definition_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    basis_digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("confirmed", mode="before")
    @classmethod
    def human_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit human stop confirmation required")
        return value


def changed():
    raise HTTPException(409, "Original stop binding changed; read it again")


async def snapshot(sid, tid, request, op):
    if op.role < Role.ADMIN:
        raise HTTPException(403, "Stop recovery denied")
    if request.query_params:
        raise HTTPException(400, "Stop scope overrides are not accepted")
    token = _token(request)
    await conversation.current_identity(token, op)
    async with db.SessionLocal() as session:
        # Current session/Turn owner only. Stopping an old Run does not disclose
        # or require authorization to a later target configuration.
        row = (
            await session.execute(
                select(
                    db.BuilderSession.agent_id,
                    db.BuilderSession.version,
                    db.BuilderSession.revision,
                    db.BuilderSession.pending_action_id,
                    db.BuilderConversationTurn.state,
                    db.BuilderConversationTurn.request_id,
                    db.BuilderConversationTurn.input_digest,
                    db.BuilderConversationTurn.input,
                    db.AgentVersion.revision.label("target_revision"),
                )
                .join(db.BuilderConversationTurn, db.BuilderConversationTurn.session_id == db.BuilderSession.id)
                .outerjoin(
                    db.AgentVersion,
                    (db.AgentVersion.tenant_id == db.BuilderSession.tenant_id)
                    & (db.AgentVersion.agent_id == db.BuilderSession.agent_id)
                    & (db.AgentVersion.version == db.BuilderSession.version),
                )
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
            raise HTTPException(404, "Original stopped turn unavailable")
        if row.state != "cancelled":
            changed()
        binding = deepcopy(row.input.get("managed_run"))
        planner_input = deepcopy(row.input.get("planner_input"))
        if type(binding) is not dict or type(planner_input) is not dict:
            changed()
        try:
            version, policy = client.bound_profile(binding)
            pins = (client.bound_resource(binding) or {}) | (client.bound_native(binding) or {})
        except (ValueError, TypeError):
            changed()
        if (
            type(binding.get("run_id")) is not str
            or re.fullmatch(r"run_[A-Za-z0-9_-]{1,124}", binding["run_id"]) is None
            or type(binding.get("definition_digest")) is not str
            or re.fullmatch(r"[a-f0-9]{64}", binding["definition_digest"]) is None
        ):
            changed()
        if (client.bound_native(binding) is not None
                and binding.get("planner_input_digest") != payload_digest(planner_input)):
            changed()
        scope = {
            "session_id": sid,
            "turn_id": tid,
            "turn_request_id": row.request_id,
            "tenant_id": op.tenant,
            "user_id": op.user,
            "target_agent_id": row.agent_id,
            "target_version": row.version,
            "run_id": binding["run_id"],
            "definition_digest": binding["definition_digest"],
            "agent_version": version,
            "planning_policy": policy,
            **pins,
        }
        basis = {
            "scope": scope,
            "binding": binding,
            "turn_input_digest": row.input_digest,
            "session_revision": row.revision,
            "pending_action_id": row.pending_action_id,
            "target_revision": row.target_revision,
            "planner_input_digest": payload_digest(planner_input),
        }
    return {
        "token": token,
        "binding": binding,
        "scope": scope,
        "input_digest": basis["planner_input_digest"],
        "basis_digest": payload_digest(basis),
    }


async def recheck(before, sid, tid, request, op):
    after = await snapshot(sid, tid, request, op)
    if after["basis_digest"] != before["basis_digest"]:
        changed()
    return after


def checked_runtime(value, before, sid, tid, op):
    binding = before["binding"]
    metadata = value.get("metadata") if type(value) is dict else None
    run = value.get("managed_run") if type(value) is dict else None
    version, policy = client.bound_profile(binding)
    pins = (client.bound_resource(binding) or {}) | (client.bound_native(binding) or {})
    if (
        type(value) is not dict
        or value.get("run_id") != binding["run_id"]
        or value.get("session_id") != sid
        or value.get("turn_id") != tid
        or type(metadata) is not dict
        or metadata.get("tenant_id") != op.tenant
        or metadata.get("subject") != "human:" + op.user
        or metadata.get("definition_digest") != binding["definition_digest"]
        or metadata.get("input_digest") != before["input_digest"]
        or metadata.get("agent_version") != version
        or metadata.get("planning_policy") != policy
        or any(metadata.get(k) != v for k, v in pins.items())
        or type(run) is not dict
        or set(run) != {"run_id", "agent_id", "version", "definition_digest", "state", "last_seq"}
        or run.get("run_id") != binding["run_id"]
        or run.get("definition_digest") != binding["definition_digest"]
        or run.get("version") != version
        or type(run.get("agent_id")) is not str
        or not run["agent_id"].startswith("platform-builder-")
        or type(run.get("last_seq")) is not int
        or run["last_seq"] < 0
        or run.get("state") not in ACTIVE | TERMINAL
        or value.get("state") != run["state"]
        or type(value.get("complete")) is not bool
        or value["complete"] != (run["state"] in TERMINAL)
    ):
        raise HTTPException(503, "Original Runtime stop observation cannot be verified")
    return run["state"]


def view(before, state, *, status="verified_current_read", stop_requested=None, idempotent_terminal=None):
    value = {
        "protocol": "builder-cancelled-stop-preview-v1",
        "scope": before["scope"],
        "turn_state": "cancelled",
        "status": status,
        "runtime_state": state,
        "eligible": status == "verified_current_read" and state in ACTIVE,
        "basis_digest": before["basis_digest"],
        "authorizes_new_run": False,
        "inference_physically_stopped": False,
    }
    if stop_requested is not None:
        value.update(protocol="builder-cancelled-stop-result-v1", stop_requested=stop_requested, idempotent_terminal=idempotent_terminal)
    return value


async def _preview(sid, tid, request, op):
    before = await snapshot(sid, tid, request, op)
    try:
        value = await client.control("inspect", sid, tid, before["binding"], before["token"], op)
    except (ValueError, TimeoutError, httpx.HTTPError):
        await recheck(before, sid, tid, request, op)
        return view(before, None, status="unknown")
    state = checked_runtime(value, before, sid, tid, op)
    await recheck(before, sid, tid, request, op)
    return view(before, state)


async def _stop(sid, tid, body, request, op):
    before = await snapshot(sid, tid, request, op)
    if (
        body.run_id != before["scope"]["run_id"]
        or body.definition_digest != before["scope"]["definition_digest"]
        or body.basis_digest != before["basis_digest"]
    ):
        changed()
    try:
        value = await client.control("inspect", sid, tid, before["binding"], before["token"], op)
    except (ValueError, TimeoutError, httpx.HTTPError):
        await recheck(before, sid, tid, request, op)
        return view(before, None, status="unknown", stop_requested=False, idempotent_terminal=False)
    state = checked_runtime(value, before, sid, tid, op)
    await recheck(before, sid, tid, request, op)
    if state in TERMINAL:
        return view(before, state, stop_requested=False, idempotent_terminal=True)
    try:
        value = await client.control("cancel", sid, tid, before["binding"], before["token"], op)
    except (ValueError, TimeoutError, httpx.HTTPError):
        await recheck(before, sid, tid, request, op)
        return view(before, None, status="unknown", stop_requested=True, idempotent_terminal=False)
    state = checked_runtime(value, before, sid, tid, op)
    await recheck(before, sid, tid, request, op)
    return view(before, state, stop_requested=True, idempotent_terminal=False)


@router.get("/{sid}/conversation/{tid}/stop-recovery")
async def preview(sid: str, tid: str, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    try:
        async with asyncio.timeout(WALL_SECONDS):
            return await _preview(sid, tid, request, op)
    except TimeoutError:
        raise HTTPException(503, "Stop observation timed out; read the same original Run") from None


@router.post("/{sid}/conversation/{tid}/stop-recovery")
async def stop(sid: str, tid: str, body: Stop, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    try:
        async with asyncio.timeout(WALL_SECONDS):
            return await _stop(sid, tid, body, request, op)
    except TimeoutError:
        raise HTTPException(503, "Stop result unknown; read the same original Run") from None
