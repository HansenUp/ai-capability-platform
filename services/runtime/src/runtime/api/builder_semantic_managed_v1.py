"""Signed v5 admission/inspection for real private non-durable Runtime Runs."""

from __future__ import annotations

import asyncio
import os
from copy import deepcopy
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ai_contract import builder_human_sources_v1 as sources
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from runtime.api import auth, workbench
from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import builder_semantic_managed_v1 as managed
from runtime.loop import runner
from runtime.run import invariant
from runtime.state import db

router = APIRouter(prefix="/v1/builder", route_class=DebugRoute, responses={422: DEBUG_422})
_jobs = {}
_admission = asyncio.Lock()


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    protocol: Literal["builder-semantic-managed-start-v1"]
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    binding: dict


class Inspect(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    protocol: Literal["builder-semantic-managed-inspect-v1"]
    run_id: str = Field(pattern=r"^run_[a-f0-9]{20,32}$")
    session_id: str
    turn_id: str


def authorize(request, packet, principal, sid):
    workbench.user_scope(principal)
    if auth.settings.runtime_env != "dev" or not auth.settings.auth_required or os.getenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") != "1":
        raise HTTPException(503, "Explicit synthetic semantic Runtime disabled")
    try:
        if len(request.headers.getlist(HEADER)) != 1:
            managed.invalid()
        verify_packet(request.headers.get(HEADER), packet, tenant=principal.tenant_id, subject=principal.subject, session_id=sid)
    except ValueError:
        raise HTTPException(403, "Semantic Runtime origin proof invalid") from None


async def result(run_id, principal, sid, tid):
    try:
        loaded = await managed.load_binding(run_id, subject=principal.subject, tenant=principal.tenant_id, terminal=True)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(404, "Original semantic Run unavailable") from None
    if loaded["binding"]["session_id"] != sid or loaded["binding"]["turn_id"] != tid:
        raise HTTPException(404, "Original semantic Run unavailable")
    observed = await managed.observations(run_id)
    async with db.SessionLocal() as session:
        private_events = (
            await session.scalars(
                select(db.RunEventRow)
                .where(db.RunEventRow.run_id == run_id, db.RunEventRow.type.in_(["model.response", "run.error"]))
                .order_by(db.RunEventRow.seq)
            )
        ).all()
    model_evidence = [{"seq": row.seq, "type": row.type, "payload": deepcopy(row.payload)} for row in private_events]
    value = observed[-1]["result"] if observed else None
    return {
        "protocol": "builder-semantic-managed-result-v1",
        "run_id": run_id,
        "agent_version": loaded["agent_version"],
        "phase": loaded["binding"]["phase"],
        "session_id": sid,
        "turn_id": tid,
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "input_digest": sources.digest(loaded["binding"]),
        "state": loaded["state"],
        "result": deepcopy(value),
        "model_evidence": model_evidence,
        "creates_run": True,
        "authorizes_actions": False,
    }


def signed(value, response, principal, sid):
    response.headers[HEADER] = sign_packet(value, tenant=principal.tenant_id, subject=principal.subject, session_id=sid)
    return value


async def drive(rid, agent, principal, messages, phase):
    from runtime.api.builder_semantic_validation import _lane

    try:
        if phase == "planning":
            async with _lane:
                async for _ in runner.drive(
                    rid, agent, principal.subject, messages, credential=principal.token, credential_subject=principal.subject
                ):
                    pass
        else:
            async for _ in runner.drive(
                rid, agent, principal.subject, messages, credential=principal.token, credential_subject=principal.subject
            ):
                pass
    finally:
        _jobs.pop(rid, None)
        managed.RAW.pop(rid, None)


@router.post("/semantic-managed-runs")
async def start(body: Start, request: Request, response: Response, principal: Principal = Depends(current_principal)):
    binding = body.binding
    sid = binding.get("session_id")
    authorize(request, body.model_dump(), principal, sid)
    try:
        managed.validate_binding(binding, tenant=principal.tenant_id, subject=principal.subject)
        fields = managed.canonical_fields(principal.tenant_id, binding["phase"], managed.semantic_of(binding).PROTOCOL)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(409, "Original semantic Runtime binding invalid") from None
    messages = [{"role": "user", "content": sources.canonical(binding)}]
    async with _admission:
        async with db.SessionLocal() as s:
            old = await s.get(db.Run, body.run_id)
        if old is not None:
            try:
                loaded = await managed.load_binding(body.run_id, subject=principal.subject, tenant=principal.tenant_id, terminal=True)
            except (ValueError, KeyError, TypeError):
                raise HTTPException(404, "Original semantic Run unavailable") from None
            if loaded["binding"] != binding:
                raise HTTPException(409, "Original semantic Run request differs")
        else:
            from runtime.api.builder_semantic_validation import _lane

            if binding["phase"] == "planning" and (_lane.locked() or any(not t.done() for t in _jobs.values())):
                raise HTTPException(409, "Semantic inference lane busy; no Run admitted")
            if binding["phase"] == "confirmation":
                try:
                    parent = await managed.load_binding(
                        binding["confirmation"]["parent_run_id"], subject=principal.subject, tenant=principal.tenant_id, terminal=True
                    )
                except (ValueError, KeyError, TypeError):
                    raise HTTPException(409, "Original planning parent unavailable") from None
                if (
                    parent["state"] != "completed"
                    or parent["binding"]["phase"] != "planning"
                    or managed.semantic_of(parent["binding"]).PROTOCOL != managed.semantic_of(binding).PROTOCOL
                    or any(
                        parent["binding"][k] != binding[k]
                        for k in ("bundle", "baseline", "context", "session_id", "turn_id", "contract_digest")
                    )
                ):
                    raise HTTPException(409, "Original completed planning parent required")
            async with db.SessionLocal() as s:
                agent = await s.scalar(
                    select(db.AgentVersion).where(
                        db.AgentVersion.agent_id == fields["agent_id"],
                        db.AgentVersion.version == fields["version"],
                        db.AgentVersion.tenant_id == principal.tenant_id,
                    )
                )
                if agent is None:
                    agent = db.AgentVersion(**fields, status="draft", rollout_percent=0, skills_lock=[])
                    s.add(agent)
                elif not managed.matches(agent):
                    raise HTTPException(409, "Installed semantic Builder definition differs")
                try:
                    await s.flush()
                    await runner.persist_run(
                        s,
                        agent,
                        principal.subject,
                        "semantic-builder:" + sid,
                        actor=principal.actor,
                        rollout="managed-builder:" + binding["turn_id"],
                        initial_messages=messages,
                        durable=False,
                        run_id=body.run_id,
                    )
                    s.add(db.RunInput(run_id=body.run_id, messages=messages, fingerprint=invariant.message_hash(messages)))
                    await s.commit()
                except IntegrityError:
                    await s.rollback()
                    raise HTTPException(409, "Semantic admission raced; inspect original Run") from None
            task = asyncio.create_task(drive(body.run_id, agent, principal, messages, binding["phase"]))
            _jobs[body.run_id] = task
    task = _jobs.get(body.run_id)
    if task is not None:
        await asyncio.shield(task)
    from runtime.api.builder_managed_runs import _refresh

    await _refresh(request, principal)
    return signed(await result(body.run_id, principal, sid, binding["turn_id"]), response, principal, sid)


@router.post("/semantic-managed-runs/inspect")
async def inspect(body: Inspect, request: Request, response: Response, principal: Principal = Depends(current_principal)):
    authorize(request, body.model_dump(), principal, body.session_id)
    value = await result(body.run_id, principal, body.session_id, body.turn_id)
    from runtime.api.builder_managed_runs import _refresh

    await _refresh(request, principal)
    return signed(value, response, principal, body.session_id)


@router.get("/semantic-managed-provider")
async def provider(principal: Principal = Depends(current_principal)):
    workbench.user_scope(principal)
    if auth.settings.runtime_env != "dev" or not auth.settings.auth_required or os.getenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION") != "1":
        raise HTTPException(503, "Explicit synthetic semantic Runtime disabled")
    from runtime import net

    try:
        selected = managed.semantic_of(
            {"extract_protocol": os.environ.get("RUNTIME_BUILDER_SEMANTIC_PROTOCOL", "builder-semantic-extract-v5")}
        )
    except ValueError:
        raise HTTPException(503, "Explicit semantic provider version unavailable") from None
    declared = managed.provider_binding(selected.PROTOCOL)
    return {
        "protocol": "builder-semantic-managed-provider-v1",
        "semantic_protocol": selected.PROTOCOL,
        "semantic_contract_digest": selected.contract_digest(),
        "agent_version": managed.version_for("planning", selected.PROTOCOL),
        "provider_declaration": declared,
        "egress_allowed": net.allowed(declared["base_url"]),
        "provider_request_sent": False,
        "creates_run": False,
        "read_only": True,
    }
