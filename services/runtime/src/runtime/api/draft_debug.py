"""默认关闭的草稿试跑：旧Echo与显式本地真实隔离执行共用快照和单次回执。

旧模式直接调用MockHarness；local_real通过正常runner创建私有Run，可调用本地RAG
及有界合成只读工具。两种模式均不写入/发布AgentVersion或接正式流量。Console签名
绑定当前用户、租户、输入、模式与快照；浏览器不能自行声称来源，未知不重投。
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse
from starlette.responses import JSONResponse

from ai_contract import DoneEvent, HookSet, SessionSpec, TextEvent, ToolSpec, ToolUseEvent, TurnInput, UsageEvent
from runtime.api import auth, workbench
from runtime.api.auth import Principal, current_principal
from runtime.api.views import error_code
from runtime.harness.mock import MockHarness
from runtime.state import db
from runtime.state.db import DebugAttempt, DebugCase, DebugEvent, SessionLocal, WorkbenchScope


class DebugRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await original(request)
            except HTTPException as exc:
                response = JSONResponse(
                    {"detail": exc.detail, "code": error_code(exc.status_code, exc.detail, getattr(exc, "code", None))},
                    status_code=exc.status_code,
                    headers=exc.headers,
                )
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid draft debug request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization"
            return response

        return handle


# 复用 DebugRoute 的 router 必须声明与之一致的 422 契约：DebugRoute 把 RequestValidationError
# 与 HTTPException 统一渲染为「私有、脱敏」的 {detail} / {detail, code}（不是 FastAPI 默认的
# HTTPValidationError 数组）。未声明 422 的 router 会沿用默认数组 schema，实测导致
# test_runtime_contract_openapi 12 项失败。
DEBUG_422 = {
    "description": "Invalid request: validation errors or a private, sanitized rejection.",
    "content": {
        "application/json": {
            "schema": {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {"detail": {"type": "string"}},
                        "required": ["detail"],
                        "additionalProperties": False,
                    },
                    {
                        "type": "object",
                        "properties": {"detail": {"type": "string"}, "code": {"type": "string"}},
                        "required": ["detail", "code"],
                        "additionalProperties": False,
                    },
                ]
            }
        }
    },
}


router = APIRouter(
    prefix="/v1/draft-debug",
    tags=["Isolated draft debug"],
    route_class=DebugRoute,
    responses={422: DEBUG_422},
)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    system_prompt: str = Field(max_length=16384, repr=False)
    model_alias: str = Field(min_length=1, max_length=64)
    harness: str | None = Field(max_length=32)
    config: dict[str, Any] = Field(repr=False)


class ConsoleReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    issued_at: int
    signature: str = Field(pattern=r"^[a-f0-9]{64}$", repr=False)


class PrepareBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt_id: str = Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
    snapshot: Snapshot
    text: str = Field(min_length=1, max_length=8192, repr=False)
    source_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    mock_override: bool = False
    execution_mode: Literal["mock_only", "local_real"] = "mock_only"
    console_receipt: ConsoleReceipt


class EvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1, le=2**53 - 1)
    acknowledge_unknown: bool = False
    cancel_prepared: bool = False
    console_receipt: ConsoleReceipt | None = None


class CaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=128)
    confirm: bool


def canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError) as exc:
        raise HTTPException(422, "draft debug payload is not canonical JSON") from exc


def snapshot_digest(snapshot: Snapshot) -> str:
    return hashlib.sha256(
        canonical({key: getattr(snapshot, key) for key in ("system_prompt", "model_alias", "harness", "config")})
    ).hexdigest()


def signing_payload(body: PrepareBody, principal: Principal) -> dict[str, Any]:
    payload = {
        "attempt_id": str(body.attempt_id),
        "snapshot": body.snapshot.model_dump(),
        "text": body.text,
        "source_digest": body.source_digest,
        "mock_override": body.mock_override,
        "issued_at": body.console_receipt.issued_at,
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
    }
    if body.execution_mode == "local_real":
        payload["execution_mode"] = body.execution_mode
    return payload


def console_signature(body: PrepareBody, principal: Principal, secret: str) -> str:
    return hmac.new(secret.encode(), canonical(signing_payload(body, principal)), hashlib.sha256).hexdigest()


def execution_signature(
    attempt_id: str, fingerprint: str, revision: int, digest: str, issued_at: int, principal: Principal, secret: str
) -> str:
    payload = {
        "action": "execute",
        "attempt_id": attempt_id,
        "fingerprint": fingerprint,
        "revision": revision,
        "snapshot_digest": digest,
        "issued_at": issued_at,
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
    }
    return hmac.new(secret.encode(), canonical(payload), hashlib.sha256).hexdigest()


def enabled(principal: Principal) -> str:
    if (
        os.environ.get("RUNTIME_DRAFT_DEBUG") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
    ):
        raise HTTPException(503, "isolated draft debug profile is disabled")
    secret = os.environ.get("DRAFT_DEBUG_CONSOLE_SECRET", "")
    if len(secret.encode()) < 32:
        raise HTTPException(503, "draft debug Console receipt key unavailable")
    workbench.user_scope(principal)
    return secret


def dispatch_projection(status: str) -> dict[str, Any]:
    """C-SEL-15 三字段＋恢复语义：值只来自持久化 attempt.status。

    未映射的持久状态必须失败关闭，不得退回看似合理的默认值（会把 unknown 冒成
    committed）。continuation_available 恒 False：本路径的恢复只是对既有 attempt
    的只读核对（GET/reconcile/acknowledge），没有租约、owner 或重入保护，也没有
    任何"恢复执行/续跑/重投"能力。
    """
    from runtime.execution import selected_admission_v1 as admission

    try:
        state = admission.dispatch_state_for_attempt(status)
    except ValueError as exc:
        raise HTTPException(500, "draft debug receipt state unmapped; inspect authoritative attempt") from exc
    return admission.dispatch_receipt(admission.DRAFT_DEBUG_EXECUTION_KIND, state)


def view(row: DebugAttempt) -> dict[str, Any]:
    return {
        "protocol": "isolated-draft-debug-v1",
        "attempt_id": row.attempt_id,
        "debug_id": row.debug_id,
        "source_agent": row.source_agent,
        "source_version": row.source_version,
        "snapshot_digest": row.snapshot_digest,
        "fingerprint": row.fingerprint,
        "status": row.status,
        "revision": row.revision,
        "acknowledged": row.acknowledged,
        "execution_mode": (row.result or {}).get("execution_mode", "mock_only"),
        "formal_run": False,
        "execution_started_at": row.execution_started_at.isoformat() if row.execution_started_at else None,
        **dispatch_projection(row.status),
        "result": row.result,
    }


async def real_content_available(row: DebugAttempt, principal: Principal) -> bool:
    if (row.result or {}).get("execution_mode") != "local_real":
        return True
    run_id = (row.result or {}).get("run_id")
    if not isinstance(run_id, str):
        return row.status in {"PREPARED", "CANCELED"}
    from runtime import draft_execution
    from runtime.rag.retrieval import RagError

    try:
        async with SessionLocal() as session:
            run = await session.get(db.Run, run_id, populate_existing=True)
        return run is not None and await draft_execution.load_for_run(run, principal) is not None
    except (HTTPException, RagError):
        return False


async def private_view(row: DebugAttempt, principal: Principal) -> dict[str, Any]:
    value = view(row)
    available = await real_content_available(row, principal)
    if available and (row.result or {}).get("execution_mode") == "local_real" and isinstance((row.result or {}).get("run_id"), str):
        from runtime.execution import draft_lifecycle
        from runtime.state.eventlog import EventLog

        async with SessionLocal() as session:
            run = await session.get(db.Run, row.result["run_id"])
            if run is not None:
                value["result"] = draft_lifecycle.project(run, await EventLog(session).list(run.run_id), dict(row.result))
    if not available:
        # Ownership still permits acknowledgement/recovery metadata, never stale
        # model text or derived source content after current permission is lost.
        value["result"] = {
            key: item for key, item in (row.result or {}).items()
            if key in {"protocol", "execution_mode", "formal_run", "run_id", "snapshot_digest", "external_effect"}
        } | {"content_available": False}
    return value


async def owned(session: AsyncSession, attempt_id: str, principal: Principal) -> DebugAttempt:
    row = await session.get(DebugAttempt, attempt_id, populate_existing=True)
    if row is None or row.scope_id != workbench.user_scope(principal):
        raise HTTPException(404, "draft debug attempt unavailable")
    return row


def check_snapshot(body: PrepareBody) -> None:
    if not body.text.strip() or len(canonical(body.snapshot.model_dump())) > 65536:
        raise HTTPException(422, "draft debug input or snapshot exceeds local profile")
    if snapshot_digest(body.snapshot) != body.source_digest:
        raise HTTPException(409, "draft source digest differs")
    if body.execution_mode == "local_real":
        if body.mock_override:
            raise HTTPException(422, "real draft execution cannot use mock-only override")
        return
    if not body.mock_override:
        raise HTTPException(409, "explicit mock-only override confirmation required")
    config = body.snapshot.config
    if (
        config.get("resource_mounts") not in (None, [])
        or any(key in config for key in ("context_metering", "execution_limits", "output_schema", "synthetic_rag"))
    ):
        raise HTTPException(
            422,
            "isolated echo draft profile does not consume resource mounts or enforce "
            "context_metering, execution_limits, output_schema, synthetic_rag; use a published synthetic Run",
        )
    tools = config.get("tools", ["echo"])
    if not isinstance(tools, list) or any(tool != "echo" for tool in tools) or config.get("skills") not in (None, []):
        raise HTTPException(422, "isolated draft debug permits only local echo and no Skills")
    limit = config.get("core_tool_limit", 20)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= 20:
        raise HTTPException(422, "isolated debug core tool limit must be an integer between 0 and 20")
    redlines = config.get("redlines", {})
    if not isinstance(redlines, dict) or not isinstance(redlines.get("deny_tools", []), list):
        raise HTTPException(422, "invalid draft redline configuration")


@router.post("/attempts")
async def prepare(body: PrepareBody, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    secret = enabled(principal)
    check_snapshot(body)
    if abs(time.time() - body.console_receipt.issued_at) > 60 or not hmac.compare_digest(
        body.console_receipt.signature, console_signature(body, principal, secret)
    ):
        raise HTTPException(403, "Console draft receipt invalid or expired")
    if body.execution_mode == "local_real":
        from runtime import draft_execution, output_schema
        from runtime.api.resource_mounts import ResourceMountError
        from runtime.context import metering
        from runtime.rag.retrieval import RagError

        candidate = DebugAttempt(
            source_agent=body.snapshot.agent_id, source_version=body.snapshot.version,
            snapshot=body.snapshot.model_dump(), snapshot_digest=body.source_digest,
            tenant_id=principal.tenant_id, subject=principal.subject,
        )
        try:
            await draft_execution.validate_local(draft_execution.agent_from_attempt(candidate), principal)
        except (
            ResourceMountError, RagError, output_schema.OutputSchemaError,
            metering.ContextConfigError, metering.ContextBudgetError,
        ) as exc:
            raise HTTPException(409, "real draft configuration, source or model unavailable") from exc
    scope_id = workbench.user_scope(principal)
    fingerprint = hashlib.sha256(canonical(signing_payload(body, principal) | {"issued_at": None})).hexdigest()
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, scope_id)
        existing = await session.get(DebugAttempt, str(body.attempt_id))
        if existing is not None:
            row = await owned(session, str(body.attempt_id), principal)
            if row.fingerprint != fingerprint:
                raise HTTPException(409, "draft debug attempt binding differs")
            return await private_view(row, principal)
        if scope.active_attempt is not None:
            raise HTTPException(409, "WORKBENCH_LOCKED")
        row = DebugAttempt(
            attempt_id=str(body.attempt_id),
            debug_id="debug_" + uuid4().hex[:24],
            scope_id=scope_id,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            source_agent=body.snapshot.agent_id,
            source_version=body.snapshot.version,
            snapshot=body.snapshot.model_dump(),
            snapshot_digest=body.source_digest,
            input_text=body.text,
            fingerprint=fingerprint,
            status="PREPARED",
            revision=1,
            acknowledged=False,
            result={"execution_mode": "local_real", "external_effect": False} if body.execution_mode == "local_real" else None,
        )
        session.add(row)
        scope.active_attempt = row.attempt_id
        request.state.audit_object = f"draft-debug:{row.attempt_id}"
        await session.commit()
        return await private_view(row, principal)


@router.get("/attempts")
async def ledger(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        scope = await session.get(WorkbenchScope, workbench.user_scope(principal))
        row = await session.get(DebugAttempt, scope.active_attempt) if scope and scope.active_attempt else None
        return {
            "protocol": "isolated-draft-debug-v1",
            "active": await private_view(row, principal) if row else None,
            "other_workbench_active": bool(scope and scope.active_attempt and row is None),
        }


@router.get("/attempts/{attempt_id}")
async def inspect(attempt_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        return await private_view(await owned(session, str(attempt_id), principal), principal)


async def event(debug_id: str, kind: str, payload: dict[str, Any]) -> None:
    async with SessionLocal() as session:
        current = await session.scalar(select(DebugAttempt).where(DebugAttempt.debug_id == debug_id))
        if current is None:
            return
        scope = await workbench.lock_scope(session, current.scope_id)
        await session.refresh(current)
        if current.status != "EXECUTING" or current.acknowledged or scope.active_attempt != current.attempt_id:
            return
        last = await session.scalar(select(DebugEvent.seq).where(DebugEvent.debug_id == debug_id).order_by(DebugEvent.seq.desc()).limit(1))
        session.add(DebugEvent(debug_id=debug_id, seq=(last or 0) + 1, type=kind, payload=payload))
        await session.commit()


async def run_mock(row: DebugAttempt) -> dict[str, Any]:
    harness = MockHarness()  # 固定具体实现，不走可被配置改写的Harness registry/模型网关。
    spec = SessionSpec(
        run_id=row.debug_id,
        agent_id=row.source_agent,
        agent_version=row.source_version,
        model_alias="mock",
        system_prompt=str(row.snapshot["system_prompt"]),
        subject=row.subject,
        tenant_id=row.tenant_id,
    )
    handle = await harness.open_session(spec)
    config = row.snapshot["config"]
    names = config.get("tools", ["echo"])[: config.get("core_tool_limit", 20)]
    tools = [ToolSpec(name="echo", description="本机无副作用回显", capability_id="debug.echo")] if "echo" in names else []
    messages: list[dict[str, Any]] = [{"role": "user", "content": row.input_text}]
    text = ""
    usage: dict[str, Any] | None = None
    started = time.monotonic()
    await event(row.debug_id, "debug.started", {"snapshot_digest": row.snapshot_digest, "execution_mode": "mock_only"})
    for _ in range(2):
        used_tool = False
        async for item in harness.run_turn(handle, TurnInput(messages=messages), tools, [], HookSet()):
            if isinstance(item, TextEvent):
                text += item.delta
                await event(row.debug_id, "text.delta", {"delta": item.delta})
            elif isinstance(item, UsageEvent):
                usage = item.model_dump()
                await event(row.debug_id, "model.usage", usage)
            elif isinstance(item, ToolUseEvent):
                if item.tool_name != "echo" or "echo" not in names or "echo" in config.get("redlines", {}).get("deny_tools", []):
                    raise ValueError("tool is outside isolated echo profile")
                # 不走业务适配器：唯一工具为本函数内对JSON输入的本地回显。
                await event(row.debug_id, "tool.requested", {"call_id": item.call_id, "tool": "echo", "input": item.input})
                await event(
                    row.debug_id, "tool.result", {"call_id": item.call_id, "tool": "echo", "output": item.input, "external_effect": False}
                )
                messages.append({"role": "tool", "content": json.dumps(item.input, ensure_ascii=False)})
                used_tool = True
            elif isinstance(item, DoneEvent) and item.stop_reason not in {"tool_use", "end_turn"}:
                raise ValueError("mock turn did not complete")
        if not used_tool:
            break
    await event(row.debug_id, "debug.completed", {"external_effect": False})
    return {
        "text": text,
        "usage": usage,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "cost": None,
        "cost_reason": "mock-only, no billable model call",
        "external_effect": False,
    }


@router.post("/attempts/{attempt_id}/execute")
async def execute(attempt_id: UUID, body: EvidenceBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    secret = enabled(principal)
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, workbench.user_scope(principal))
        row = await owned(session, str(attempt_id), principal)
        receipt = body.console_receipt
        if (
            receipt is None
            or abs(time.time() - receipt.issued_at) > 60
            or not hmac.compare_digest(
                receipt.signature,
                execution_signature(
                    str(attempt_id), body.fingerprint, body.revision, row.snapshot_digest, receipt.issued_at, principal, secret
                ),
            )
        ):
            raise HTTPException(403, "fresh Console execution receipt required")
        if (
            row.acknowledged
            or row.status != "PREPARED"
            or row.revision != body.revision
            or row.fingerprint != body.fingerprint
            or scope.active_attempt != row.attempt_id
        ):
            raise HTTPException(409, "draft debug execution binding or state changed")
        if snapshot_digest(Snapshot.model_validate(row.snapshot)) != row.snapshot_digest:
            raise HTTPException(409, "frozen debug snapshot integrity differs")
        # Fresh selected-tool admission before the PREPARED→EXECUTING transition:
        # a rejection leaves the attempt exactly as it was (revision, status and
        # events unchanged) and no Run or tool event is ever created.
        if (row.result or {}).get("execution_mode") == "local_real":
            from runtime import draft_execution
            from runtime.execution import selected_admission_v1

            admitted_agent = draft_execution.agent_from_attempt(row)
            if selected_admission_v1.enforcement_enabled() and selected_admission_v1.required(admitted_agent):
                await selected_admission_v1.admit_agent(admitted_agent, principal, purpose="draft_run")
        row.execution_started_at = datetime.now(UTC)
        row.status = "EXECUTING"
        row.revision += 1
        await session.commit()  # 先持久化一次执行锁；中断/崩溃后不能重复调用Harness。
        frozen = row
    try:
        real = (frozen.result or {}).get("execution_mode") == "local_real"
        if real:
            from runtime import draft_execution

            result = await asyncio.wait_for(draft_execution.execute(frozen, principal), timeout=180)
        else:
            result = await asyncio.wait_for(run_mock(frozen), timeout=10)
        status = "COMMITTED"
    except (Exception, asyncio.CancelledError):
        await event(frozen.debug_id, "debug.error", {"code": "execution_outcome_unknown", "external_effect": False})
        result = {"reason": "execution_outcome_unknown", "external_effect": False}
        status = "FAILED_UNKNOWN"
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, workbench.user_scope(principal))
        row = await owned(session, str(attempt_id), principal)
        if row.status != "EXECUTING" or row.acknowledged or scope.active_attempt != row.attempt_id:
            return await private_view(row, principal)
        # Preserve the immutable mode and any already-created Run on lost replies.
        row.status, row.result, row.revision = status, (row.result or {}) | result, row.revision + 1
        await session.commit()
        return await private_view(row, principal)


@router.post("/attempts/{attempt_id}/reconcile")
async def reconcile(attempt_id: UUID, body: EvidenceBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """仅将过期执行租约标为未知，不重新调用Harness，也不解除本人写锁。"""
    enabled(principal)
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, workbench.user_scope(principal))
        row = await owned(session, str(attempt_id), principal)
        if row.revision != body.revision or row.fingerprint != body.fingerprint or scope.active_attempt != row.attempt_id:
            raise HTTPException(409, "draft debug reconciliation binding changed")
        if row.status == "EXECUTING":
            lease = 210 if (row.result or {}).get("execution_mode") == "local_real" else 30
            if row.execution_started_at is None or (datetime.now(UTC) - row.execution_started_at).total_seconds() < lease:
                raise HTTPException(409, "draft debug execution lease has not expired")
            row.status = "FAILED_UNKNOWN"
            row.result = (row.result or {}) | {"reason": "execution_lease_expired", "external_effect": False}
            row.revision += 1
            await session.commit()
        return await private_view(row, principal)


@router.post("/attempts/{attempt_id}/acknowledge")
async def acknowledge(attempt_id: UUID, body: EvidenceBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        scope = await workbench.lock_scope(session, workbench.user_scope(principal))
        row = await owned(session, str(attempt_id), principal)
        if row.revision != body.revision or row.fingerprint != body.fingerprint:
            raise HTTPException(409, "draft debug acknowledgement binding changed")
        if row.acknowledged:
            return await private_view(row, principal)
        if scope.active_attempt != row.attempt_id or row.status == "EXECUTING":
            raise HTTPException(409, "draft debug is not ready for acknowledgement")
        if row.status == "PREPARED" and not body.cancel_prepared:
            raise HTTPException(409, "explicit prepared cancellation required")
        if row.status == "FAILED_UNKNOWN" and not body.acknowledge_unknown:
            raise HTTPException(409, "explicit unknown-outcome acknowledgement required")
        if row.status == "PREPARED":
            row.status = "CANCELED"
        row.acknowledged = True
        row.revision += 1
        scope.active_attempt = None
        await session.commit()
        return await private_view(row, principal)


@router.get("/attempts/{attempt_id}/events")
async def events(
    attempt_id: UUID, since_seq: Annotated[int, Query(ge=0)] = 0, principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        row = await owned(session, str(attempt_id), principal)
        if not await real_content_available(row, principal):
            raise HTTPException(403, "real draft source content unavailable; inspect receipt metadata")
        records = list(
            (
                await session.scalars(
                    select(DebugEvent)
                    .where(DebugEvent.debug_id == row.debug_id, DebugEvent.seq > since_seq)
                    .order_by(DebugEvent.seq)
                    .limit(200)
                )
            ).all()
        )
        return {
            "debug_id": row.debug_id,
            "snapshot_digest": row.snapshot_digest,
            "items": [{"seq": r.seq, "type": r.type, "payload": r.payload, "ts": r.ts.isoformat()} for r in records],
        }


@router.get("/attempts/{attempt_id}/run-evidence")
async def run_evidence(attempt_id: UUID, request: Request, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """Read original persisted RAG events from this exact isolated snapshot Run."""
    enabled(principal)
    if request.query_params:
        raise HTTPException(422, "run evidence does not accept caller Run selection or query parameters")
    from runtime import draft_execution
    from runtime.rag.retrieval import RagError, config_of

    async with SessionLocal() as session:
        row = await owned(session, str(attempt_id), principal)
        binding = row.result or {}
        run_id = binding.get("run_id")
        if binding.get("execution_mode") != "local_real" or not isinstance(run_id, str) or not run_id:
            raise HTTPException(409, "attempt has no bound local real Run; inspect receipt metadata")
        run = await session.get(db.Run, run_id, populate_existing=True)
        created = await session.get(db.RunEventRow, {"run_id": run_id, "seq": 1})
        if (row.tenant_id != principal.tenant_id or row.subject != principal.subject or run is None
                or run.tenant_id != principal.tenant_id or run.subject != principal.subject
                or run.agent_id != row.source_agent or run.agent_version != row.source_version
                or created is None or created.type != "run.created"
                or created.payload.get("rollout") != draft_execution.ROLLOUT_PREFIX + row.attempt_id):
            raise HTTPException(409, "isolated draft Run binding differs")
        agent = draft_execution.agent_from_attempt(row)
        try:
            reference = config_of(agent.config)
        except RagError as exc:
            raise HTTPException(409, "isolated draft RAG reference is invalid") from exc
        if not await real_content_available(row, principal):
            raise HTTPException(403, "real draft source content unavailable; inspect receipt metadata")
        records = list((await session.scalars(select(db.RunEventRow).where(
            db.RunEventRow.run_id == run_id, db.RunEventRow.type == "rag.retrieved")
            .order_by(db.RunEventRow.seq).limit(11))).all())
        value = {"protocol": "isolated-draft-run-evidence-v1", "attempt_id": row.attempt_id,
            "debug_id": row.debug_id, "source_agent": row.source_agent, "source_version": row.source_version,
            "snapshot_digest": row.snapshot_digest, "run_id": run_id, "run_state": run.state,
            "rag_reference": reference.model_dump(exclude_none=True) if reference else None,
            "items": [], "complete": False}
        limited = len(records) > 10
        forbidden = {"prompt", "raw_prompt", "system_prompt", "messages", "authorization", "access_token", "refresh_token", "api_key", "secret"}
        def private_fields(item):
            if isinstance(item, dict):
                return bool(forbidden.intersection(item)) or any(private_fields(child) for child in item.values())
            return isinstance(item, list) and any(private_fields(child) for child in item)
        for record in records[:10]:
            payload = record.payload
            if (reference is None or not isinstance(payload, dict) or private_fields(payload)
                    or any(payload.get(key) != getattr(reference, key) for key in ("document_id", "version", "sha256"))):
                raise HTTPException(409, "persisted RAG event differs from the isolated source or safe evidence contract")
            item = {"seq": record.seq, "type": record.type, "payload": payload, "ts": record.ts.isoformat()}
            if len(canonical({**value, "items": [*value["items"], item]})) > 128 * 1024:
                limited = True
                break  # No payload slicing or partial JSON can masquerade as a full event.
            value["items"].append(item)
        # Re-authorize after loading persisted source text, before releasing it.
        current = await owned(session, str(attempt_id), principal)
        if (current.snapshot_digest != value["snapshot_digest"] or (current.result or {}).get("run_id") != run_id):
            raise HTTPException(409, "isolated draft evidence binding changed")
        if not await real_content_available(current, principal):
            raise HTTPException(403, "real draft source content unavailable; inspect receipt metadata")
        value["complete"] = not limited and run.state in {"completed", "failed", "canceled"}
        return value


@router.get("/attempts/{attempt_id}/stream")
async def stream(
    attempt_id: UUID, since_seq: Annotated[int, Query(ge=0)] = 0, principal: Principal = Depends(current_principal)
) -> EventSourceResponse:
    enabled(principal)
    async with SessionLocal() as session:
        row = await owned(session, str(attempt_id), principal)
        debug_id = row.debug_id
        if not await real_content_available(row, principal):
            raise HTTPException(403, "real draft source content unavailable")

    async def frames() -> AsyncIterator[dict[str, str]]:
        cursor = since_seq
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                result = await events(attempt_id, cursor, principal)
            except HTTPException:
                yield {"event": "authorization_lost", "data": json.dumps({"debug_id": debug_id})}
                return
            for item in result["items"]:
                if not await real_content_available(row, principal):
                    yield {"event": "authorization_lost", "data": json.dumps({"debug_id": debug_id})}
                    return
                cursor = item["seq"]
                yield {"event": item["type"], "id": str(cursor), "data": json.dumps(item, ensure_ascii=False)}
            async with SessionLocal() as session:
                current = await owned(session, str(attempt_id), principal)
                if current.status != "EXECUTING":
                    yield {"event": "done", "data": json.dumps({"debug_id": debug_id, "status": current.status})}
                    return
            await asyncio.sleep(0.05)

    return EventSourceResponse(frames())


@router.post("/attempts/{attempt_id}/case")
async def save_case(attempt_id: UUID, body: CaseBody, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        row = await owned(session, str(attempt_id), principal)
        if (row.result or {}).get("execution_mode") == "local_real":
            raise HTTPException(409, "real isolated Runs use the explicit formal quality capture flow")
        if (
            not body.confirm
            or row.status != "COMMITTED"
            or not row.acknowledged
            or row.revision != body.revision
            or row.fingerprint != body.fingerprint
        ):
            raise HTTPException(409, "explicit completed and acknowledged debug sample required")
        scope = await workbench.lock_scope(session, row.scope_id)
        if scope.active_attempt is not None:
            raise HTTPException(409, "WORKBENCH_LOCKED")
        existing = await session.scalar(select(DebugCase).where(DebugCase.attempt_id == row.attempt_id))
        if existing is None:
            existing = DebugCase(
                case_id=str(uuid4()),
                attempt_id=row.attempt_id,
                scope_id=row.scope_id,
                snapshot_digest=row.snapshot_digest,
                label=body.label,
                input_text=row.input_text,
                output_text=str((row.result or {}).get("text", "")),
            )
            session.add(existing)
            await session.commit()
        elif existing.label != body.label:
            raise HTTPException(409, "debug sample already frozen with a different label")
        return {
            "case_id": existing.case_id,
            "label": existing.label,
            "snapshot_digest": existing.snapshot_digest,
            "visibility": "private_owner",
            "synthetic": True,
            "formal_evaluation_evidence": False,
        }


@router.get("/cases")
async def cases(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    enabled(principal)
    async with SessionLocal() as session:
        records = list(
            (
                await session.scalars(
                    select(DebugCase)
                    .where(DebugCase.scope_id == workbench.user_scope(principal))
                    .order_by(DebugCase.created_at.desc())
                    .limit(20)
                )
            ).all()
        )
        return {
            "items": [
                {
                    "case_id": r.case_id,
                    "label": r.label,
                    "snapshot_digest": r.snapshot_digest,
                    "input_text": r.input_text,
                    "output_text": r.output_text,
                    "synthetic": True,
                    "formal_evaluation_evidence": False,
                }
                for r in records
            ]
        }
