"""Run真实事件检查点与本机定时登记；不回退日志、仅显式授权的有限内存凭据自动定时。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import time
from collections.abc import Callable, Coroutine
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, Integer, String, Text, case, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from starlette.responses import JSONResponse

from runtime.api import auth, messages, workbench
from runtime.api.auth import Principal, current_principal
from runtime.run.invariant import message_hash
from runtime.state import db
from runtime.state.db import Base, Run, RunEventRow, RunInput, SessionLocal, UTCDateTime


class InspectorRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                response = await handler(request)
            except HTTPException as exc:
                exc.headers = dict(exc.headers or {}) | {"Cache-Control": "no-store", "Vary": "Authorization"}
                raise
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid run inspector request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization"
            return response

        return guarded


router = APIRouter(
    route_class=InspectorRoute,
    responses={
        422: {
            "description": "Invalid request: validation errors or a private, sanitized rejection.",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            {"$ref": "#/components/schemas/ErrorDetail"},
                            {
                                "type": "object",
                                "properties": {"detail": {"type": "string"}},
                                "required": ["detail"],
                                "additionalProperties": False,
                            },
                        ]
                    }
                }
            },
        }
    },
)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(agent: Any) -> str:
    return hashlib.sha256(_canonical({k: getattr(agent, k) for k in ["system_prompt", "model_alias", "harness", "config"]})).hexdigest()


def schedule_scope(principal: Principal) -> str:
    if (
        os.environ.get("RUNTIME_LOCAL_SCHEDULES") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
        or auth.settings.tool_dispatch != "local"
        or urlsplit(auth.settings.policy_url).hostname not in {"127.0.0.1", "localhost", "::1"}
    ):
        raise HTTPException(503, "local scheduled registration is disabled")
    return workbench.user_scope(principal)


class LocalRunSchedule(Base):
    __tablename__ = "t_local_run_schedule"
    schedule_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    subject: Mapped[str] = mapped_column(String(128))
    scope_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_id: Mapped[str] = mapped_column(String(64))
    agent_version: Mapped[str] = mapped_column(String(32))
    snapshot_digest: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    execution_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="PREPARED")
    auto_requested: Mapped[bool] = mapped_column(default=False)
    acknowledged: Mapped[bool] = mapped_column(default=False)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


def schedule_view(row: LocalRunSchedule) -> dict[str, Any]:
    return {
        "schedule_id": row.schedule_id,
        "agent_id": row.agent_id,
        "agent_version": row.agent_version,
        "snapshot_digest": row.snapshot_digest,
        "due_at": row.due_at.isoformat(),
        "created_at": row.created_at.isoformat(),
        "fingerprint": row.fingerprint,
        "revision": row.revision,
        "status": row.status,
        "acknowledged": row.acknowledged,
        "run_id": row.run_id,
        "result": row.result,
        "execution_policy": "bounded_memory_user_grant" if row.auto_requested else "owner_explicit_execute_when_due",
        "auto_requested": row.auto_requested,
        "automatic_execution": bool(
            row.auto_requested and row.status == "PREPARED" and (row.schedule_id in _auto_grants or row.schedule_id in _auto_inflight)
        ),
        "requires_owner_reauthorize": bool(
            row.auto_requested
            and row.status == "PREPARED"
            and row.schedule_id not in _auto_grants
            and row.schedule_id not in _auto_inflight
        ),
        "scheduler_running": _scheduler_task is not None and not _scheduler_task.done(),
        "auto_failure": _auto_failures.get(row.schedule_id),
    }


async def owned(session: AsyncSession, schedule_id: str, principal: Principal) -> LocalRunSchedule:
    row = await session.get(LocalRunSchedule, schedule_id, populate_existing=True)
    if row is None or row.scope_id != schedule_scope(principal):
        raise HTTPException(404, "schedule unavailable")
    return row


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schedule_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    agent_id: str = Field(min_length=1, max_length=64)
    agent_version: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=8192)
    due_at: datetime = Field(strict=False)
    auto: bool = False

    @field_validator("schedule_id")
    @classmethod
    def canonical_id(cls, value: str) -> str:
        if str(UUID(value)) != value:
            raise ValueError("schedule_id must be canonical UUID")
        return value

    @field_validator("due_at")
    @classmethod
    def timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("due_at requires timezone")
        return value.astimezone(UTC)


class ReceiptBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1)


def check(row: LocalRunSchedule, body: ReceiptBody) -> None:
    if row.fingerprint != body.fingerprint or row.revision != body.revision or row.acknowledged:
        raise HTTPException(409, "schedule receipt changed; read authoritative state")


def _context_evidence(events: list[RunEventRow]) -> tuple[Any, Any]:
    """Do not combine an old meter with the latest request budget."""
    for event in reversed(events):
        if event.type == "model.request":
            return event.payload.get("context_metering"), event.payload.get("context_budget")
    for event in reversed(events):
        if event.type == "context.assembled" and event.payload.get("schema") == "actual-request-context-v1":
            return event.payload, None
    return None, None


@router.get("/v1/runs/{run_id}/inspector")
async def inspector(run_id: str, request: Request, response: Response, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization"
    access = await messages.run_reader(run_id, request, principal)
    if access != "full":
        raise HTTPException(403, "full Run history authorization required")
    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        if run is None:
            raise HTTPException(404)
        raw = list(
            (await session.scalars(select(RunEventRow).where(RunEventRow.run_id == run_id).order_by(RunEventRow.seq).limit(1001))).all()
        )
        complete = len(raw) <= 1000 and (not raw or raw[-1].seq == run.last_seq)
        raw = raw[:1000]
        usage_events = [e.payload.get("usage") for e in raw if e.type == "model.response"]
        known = (
            bool(usage_events)
            and complete
            and all(
                isinstance(u, dict)
                and all(
                    isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] >= 0 for k in ["input_tokens", "output_tokens"]
                )
                for u in usage_events
            )
        )
        tokens = sum(u["input_tokens"] + u["output_tokens"] for u in usage_events if isinstance(u, dict)) if known else None
        path: list[str] = []
        checkpoints = []
        for event in raw:
            if event.type == "run.state_changed":
                for value in [event.payload.get("from"), event.payload.get("to")]:
                    if isinstance(value, str) and (not path or path[-1] != value):
                        path.append(value)
            if event.type in {"run.state_changed", "model.response", "tool.result"} or event.seq == run.last_seq:
                checkpoints.append(
                    {
                        "seq": event.seq,
                        "type": event.type,
                        "ts": event.ts.isoformat(),
                        "restorable": event.seq == run.last_seq
                        and run.state == "working"
                        and principal.subject == run.subject
                        and principal.auth_method == "user",
                        "restore_policy": "latest_log_replay_only",
                    }
                )
        elapsed = max(0, int((run.finished_at - run.created_at).total_seconds() * 1000)) if run.finished_at else None
        context_metering, context_budget = _context_evidence(raw)
        return {
            "run_id": run_id,
            "last_seq": run.last_seq,
            "state": run.state,
            "mode": "async" if run.durable else "inline",
            "elapsed_ms": elapsed,
            "elapsed_scope": "created_to_terminal_including_wait",
            "tokens": tokens,
            "cost": None,
            "cost_status": "not_available_in_run_event_contract",
            "context_metering": context_metering,
            "context_budget": context_budget,
            "state_path": path,
            "checkpoints": checkpoints,
            "event_scan_complete": complete,
            "lease_epoch": run.lease_epoch,
            "fault_drill": {
                "status": "not_executed_by_this_read",
                "takeover_evidence": run.lease_epoch > 1,
                "kill_within_60s_verified": False,
            },
            "schedule_support": "explicit_owner_due_execution_only",
        }


class RestoreBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    checkpoint_seq: int = Field(ge=1)
    expected_last_seq: int = Field(ge=1)


@router.post("/v1/runs/{run_id}/restore-checkpoint")
async def restore_checkpoint(run_id: str, body: RestoreBody, request: Request, principal: Principal = Depends(current_principal)) -> Any:
    await messages.run_reader(run_id, request, principal)
    await workbench.ensure_unlocked(request, principal)
    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        if run is None:
            raise HTTPException(404)
        if run.subject != principal.subject or principal.auth_method != "user":
            raise HTTPException(403, "only the originating user may restore")
        if run.state != "working" or run.last_seq != body.expected_last_seq or body.checkpoint_seq != run.last_seq:
            raise HTTPException(409, "only the unchanged latest working checkpoint may be replayed")
    return await messages.resume(run_id, request, None, principal)


def validate_mock_snapshot(agent: Any) -> None:
    cfg = agent.config
    tools = cfg.get("tools", ["echo"]) if isinstance(cfg, dict) else None
    discovery = cfg.get("discovery") if isinstance(cfg, dict) else None
    if (
        (agent.harness or auth.settings.harness) != "mock"
        or not isinstance(tools, list)
        or any(not isinstance(name, str) or name != "echo" for name in tools)
        or cfg.get("skills")
        or cfg.get("hooks")
        or cfg.get("context")
        or (discovery is not None and (not isinstance(discovery, dict) or discovery.get("enabled")))
    ):
        raise HTTPException(422, "local schedules permit only mock Harness and echo-only tools")


@router.post("/v1/local-run-schedules")
async def prepare_schedule(body: ScheduleBody, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    scope = schedule_scope(principal)
    if body.due_at < datetime.now(UTC) - timedelta(seconds=5) or body.due_at > datetime.now(UTC) + timedelta(days=7):
        raise HTTPException(422, "due_at must be within the next seven days")
    agent, _ = await messages._load_agent(body.agent_id, body.agent_version, principal.tenant_id, principal.subject, principal=principal)
    validate_mock_snapshot(agent)
    grant = await authorize_auto(principal, body.due_at) if body.auto else None
    digest = _digest(agent)
    fingerprint = hashlib.sha256(
        _canonical(
            {
                "schedule_id": body.schedule_id,
                "tenant": principal.tenant_id,
                "subject": principal.subject,
                "agent": body.agent_id,
                "version": body.agent_version,
                "digest": digest,
                "text": body.text,
                "due_at": body.due_at.isoformat(),
                "auto": body.auto,
            }
        )
    ).hexdigest()
    async with SessionLocal() as session:
        existing = await session.get(LocalRunSchedule, body.schedule_id)
        if existing is not None:
            existing = await owned(session, body.schedule_id, principal)
            if existing.fingerprint != fingerprint:
                raise HTTPException(409, "schedule registration binding differs")
            if grant is not None and existing.status == "PREPARED" and not existing.acknowledged:
                _auto_grants[existing.schedule_id] = grant
            return schedule_view(existing)
        row = LocalRunSchedule(
            schedule_id=body.schedule_id,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            scope_id=scope,
            agent_id=body.agent_id,
            agent_version=body.agent_version,
            snapshot_digest=digest,
            text=body.text,
            due_at=body.due_at,
            fingerprint=fingerprint,
            status="PREPARED",
            revision=1,
            acknowledged=False,
            auto_requested=body.auto,
        )
        session.add(row)
        await session.commit()
        if grant is not None:
            _auto_grants[row.schedule_id] = grant
        return schedule_view(row)


@router.get("/v1/local-run-schedules")
async def list_schedules(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    scope = schedule_scope(principal)
    async with SessionLocal() as session:
        scope_row = await session.get(db.WorkbenchScope, scope)
        active_id = scope_row.active_attempt if scope_row is not None else None
        rows = list(
            (
                await session.scalars(
                    select(LocalRunSchedule)
                    .where(LocalRunSchedule.scope_id == scope)
                    .order_by(case((LocalRunSchedule.schedule_id == active_id, 0), else_=1), LocalRunSchedule.created_at.desc())
                    .limit(20)
                )
            ).all()
        )
        return {
            "items": [schedule_view(row) for row in rows],
            "limit": 20,
            "complete": False,
            "automatic_execution": _scheduler_task is not None and not _scheduler_task.done(),
        }


@router.get("/v1/local-run-schedules/{schedule_id}")
async def get_schedule(schedule_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with SessionLocal() as session:
        return schedule_view(await owned(session, str(schedule_id), principal))


@router.post("/v1/local-run-schedules/{schedule_id}/execute")
async def execute_schedule(
    schedule_id: UUID, body: ReceiptBody, request: Request, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    scope_id = schedule_scope(principal)
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, scope_id)
        row = await owned(session, str(schedule_id), principal)
        check(row, body)
        if row.status != "PREPARED" or scope.active_attempt is not None:
            raise HTTPException(409, "schedule or active write scope is not executable")
        if row.due_at > datetime.now(UTC):
            raise HTTPException(409, "schedule is not due")
        agent, _ = await messages._load_agent(row.agent_id, row.agent_version, principal.tenant_id, principal.subject, principal=principal)
        validate_mock_snapshot(agent)
        if _digest(agent) != row.snapshot_digest:
            raise HTTPException(409, "scheduled snapshot changed")
        _auto_grants.pop(row.schedule_id, None)
        row.status = "EXECUTING"
        row.execution_started_at = datetime.now(UTC)
        row.revision += 1
        scope.active_attempt = row.schedule_id
        command = messages.RunCreate(
            agent_id=row.agent_id,
            agent_version=row.agent_version,
            input=[{"role": "user", "content": row.text}],
            session_id="sched_" + schedule_id.hex,
        )
        await session.commit()
    try:
        result = await asyncio.wait_for(messages.create_run(command, request, principal), timeout=10)
    except BaseException as exc:
        async with SessionLocal() as session:
            row = await owned(session, str(schedule_id), principal)
            if row.status == "EXECUTING":
                row.status = "UNKNOWN"
                row.revision += 1
                row.result = {"reason": "execution outcome unknown; inspect before acknowledgement"}
                await session.commit()
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        raise HTTPException(502, "scheduled result unknown; never resend execute") from exc
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, scope_id)
        row = await owned(session, str(schedule_id), principal)
        if row.status != "EXECUTING" or scope.active_attempt != row.schedule_id:
            raise HTTPException(409, "scheduled execution fence changed; inspect original receipt")
        row.run_id = result["run_id"]
        row.result = {"run_id": row.run_id, "state": str(result["state"])}
        row.status = "COMMITTED"
        row.revision += 1
        await session.commit()
        return schedule_view(row)


@router.post("/v1/local-run-schedules/{schedule_id}/observe")
async def observe_schedule(schedule_id: UUID, body: ReceiptBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await owned(session, str(schedule_id), principal)
        check(row, body)
        if row.status not in {"EXECUTING", "UNKNOWN"}:
            raise HTTPException(409, "only unknown execution may be observed")
        if row.status == "EXECUTING":
            if row.execution_started_at is None or (datetime.now(UTC) - row.execution_started_at).total_seconds() < 30:
                raise HTTPException(409, "execution lease is still active; read state without resending")
            row.status = "UNKNOWN"
            row.revision += 1
        matches = list(
            (
                await session.scalars(
                    select(Run)
                    .where(
                        Run.tenant_id == principal.tenant_id,
                        Run.subject == principal.subject,
                        Run.session_id == "sched_" + schedule_id.hex,
                        Run.agent_id == row.agent_id,
                        Run.agent_version == row.agent_version,
                    )
                    .limit(2)
                )
            ).all()
        )
        if len(matches) == 1:
            stored = await session.get(RunInput, matches[0].run_id)
            if stored is not None and stored.fingerprint == message_hash([{"role": "user", "content": row.text}]):
                row.status = "OBSERVED"
                row.run_id = matches[0].run_id
                row.result = {"run_id": row.run_id, "causal_commit_proof": False}
                row.revision += 1
                await session.commit()
        await session.commit()
        return schedule_view(row)


@router.post("/v1/local-run-schedules/{schedule_id}/acknowledge")
async def acknowledge_schedule(schedule_id: UUID, body: ReceiptBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    scope_id = schedule_scope(principal)
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, scope_id)
        row = await owned(session, str(schedule_id), principal)
        check(row, body)
        if row.status not in {"COMMITTED", "OBSERVED"} or scope.active_attempt != row.schedule_id:
            raise HTTPException(409, "no exact terminal schedule receipt")
        row.acknowledged = True
        row.revision += 1
        scope.active_attempt = None
        await session.commit()
        return schedule_view(row)


@router.post("/v1/local-run-schedules/{schedule_id}/cancel")
async def cancel_schedule(schedule_id: UUID, body: ReceiptBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await owned(session, str(schedule_id), principal)
        check(row, body)
        if row.status != "PREPARED":
            raise HTTPException(409, "only unexecuted schedules may be cancelled")
        _auto_grants.pop(row.schedule_id, None)
        _auto_failures.pop(row.schedule_id, None)
        row.status = "CANCELLED"
        row.acknowledged = True
        row.revision += 1
        await session.commit()
        return schedule_view(row)


@dataclass(frozen=True)
class AutoGrant:
    token: str = field(repr=False)
    scope_id: str
    subject: str
    tenant_id: str
    expires_at: float
    due_at: datetime


_auto_grants: dict[str, AutoGrant] = {}
_auto_inflight: set[str] = set()
_auto_failures: dict[str, str] = {}
_scheduler_task: asyncio.Task[None] | None = None
_scheduler_stop: asyncio.Event | None = None


async def authorize_auto(principal: Principal, due_at: datetime) -> AutoGrant:
    scope = schedule_scope(principal)
    if not principal.token:
        raise HTTPException(403, "automatic scheduling requires a verified user token")
    claims = await auth.verify_jwt(principal.token)
    verified = replace(auth.principal_from_claims(claims), token=principal.token)
    if workbench.user_scope(verified) != scope or verified.subject != principal.subject or verified.tenant_id != principal.tenant_id:
        raise HTTPException(403, "automatic schedule identity binding differs")
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp):
        raise HTTPException(403, "automatic scheduling requires finite user-token expiry")
    try:
        horizon = int(os.environ.get("RUNTIME_LOCAL_SCHEDULE_MAX_SECONDS", "1680"))
    except ValueError as exc:
        raise HTTPException(503, "invalid automatic scheduling horizon") from exc
    if not 1 <= horizon <= 1680:
        raise HTTPException(503, "invalid automatic scheduling horizon")
    now = time.time()
    due = due_at.timestamp()
    if due <= now or due > now + horizon or due >= float(exp) - 5:
        raise HTTPException(422, "automatic due time must be future, within profile horizon and before token expiry minus five seconds")
    return AutoGrant(principal.token, scope, principal.subject, principal.tenant_id, float(exp), due_at)


@router.post("/v1/local-run-schedules/{schedule_id}/reauthorize")
async def reauthorize_schedule(schedule_id: UUID, body: ReceiptBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await owned(session, str(schedule_id), principal)
        check(row, body)
        if row.status != "PREPARED" or not row.auto_requested:
            raise HTTPException(409, "only unexecuted automatic schedules may be reauthorized")
        _auto_grants.pop(row.schedule_id, None)
        grant = await authorize_auto(principal, row.due_at)
        agent, _ = await messages._load_agent(row.agent_id, row.agent_version, principal.tenant_id, principal.subject, principal=principal)
        validate_mock_snapshot(agent)
        if _digest(agent) != row.snapshot_digest:
            raise HTTPException(409, "automatic schedule source snapshot changed")
        _auto_grants[row.schedule_id] = grant
        _auto_failures.pop(row.schedule_id, None)
        return schedule_view(row)


async def run_due_once() -> None:
    """Consume each in-memory authorization at most once; never recover credentials from database rows."""
    now = datetime.now(UTC)
    due_ids = [key for key, grant in _auto_grants.items() if grant.due_at <= now]
    for schedule_id in due_ids:
        grant = _auto_grants.pop(schedule_id, None)
        if grant is None:
            continue
        _auto_inflight.add(schedule_id)
        try:
            # Verify the original real JWT again. A persisted subject is not authorization.
            claims = await auth.verify_jwt(grant.token)
            exp = claims.get("exp")
            if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp) or exp <= time.time():
                raise HTTPException(401, "automatic schedule authorization expired")
            principal = replace(auth.principal_from_claims(claims), token=grant.token)
            if (
                principal.subject != grant.subject
                or principal.tenant_id != grant.tenant_id
                or workbench.user_scope(principal) != grant.scope_id
            ):
                raise HTTPException(403, "automatic schedule user binding changed")
            schedule_scope(principal)
            async with SessionLocal() as session:
                row = await owned(session, schedule_id, principal)
                if row.status != "PREPARED" or not row.auto_requested or row.acknowledged:
                    continue
                receipt = ReceiptBody(fingerprint=row.fingerprint, revision=row.revision)
            request = Request(
                {"type": "http", "method": "POST", "path": "/v1/local-run-schedules/" + schedule_id + "/execute", "headers": []}
            )
            await execute_schedule(UUID(schedule_id), receipt, request, principal)
            _auto_failures.pop(schedule_id, None)
        except HTTPException as exc:
            # The caller can inspect/reauthorize or execute explicitly. No automatic retries.
            _auto_failures[schedule_id] = (
                "authorization_expired_or_unavailable" if exc.status_code in {401, 403} else "execution_not_accepted_or_unknown"
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            _auto_failures[schedule_id] = "automatic_outcome_unknown"
        finally:
            _auto_inflight.discard(schedule_id)


async def _scheduler_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        await run_due_once()
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.25)
        except TimeoutError:
            pass


async def start_scheduler() -> None:
    """Start only for this default-off local profile; no external process or shared scheduler."""
    global _scheduler_task, _scheduler_stop
    if _scheduler_task is not None and not _scheduler_task.done():
        return
    if (
        os.environ.get("RUNTIME_LOCAL_SCHEDULES") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
    ):
        return
    _scheduler_stop = asyncio.Event()
    _scheduler_task = asyncio.create_task(_scheduler_loop(_scheduler_stop), name="local-mock-run-schedules")


async def stop_scheduler() -> None:
    global _scheduler_task, _scheduler_stop
    task = _scheduler_task
    if _scheduler_stop is not None:
        _scheduler_stop.set()
    if task is not None and not task.done():
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    _scheduler_task = None
    _scheduler_stop = None
    _auto_grants.clear()
    _auto_inflight.clear()
    _auto_failures.clear()
