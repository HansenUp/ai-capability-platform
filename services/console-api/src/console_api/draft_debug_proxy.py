"""本机草稿调试桥接：真实归属读取、不可变源摘要、用户绑定签名；不发布。"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from console_api import db, runtime_denials
from console_api.auth import Operator, Role, assert_assigned, require
from console_api.capability_catalog import CatalogRoute, _identity, _runtime_base, _token
from console_api.db import AgentVersion, SessionLocal

# Runtime 拒绝体在本服务不可核验（网络失败、非 JSON、敌意体）时必须显式标注，不能伪装成上游判定。
UNVERIFIABLE = "upstream rejection body unverifiable"
# 明确透传的上游状态码；其余状态不臆造语义，按网关不可用处理。
_PASSTHROUGH = frozenset({400, 401, 403, 404, 409, 422, 503})
_MAX_REJECTION_BYTES = 64 * 1024

# C-SEL-15 attempt 回执派发语义：三字段由 Runtime 权威生成，Console 只校验不补造。
# 缺失/越域/与持久化 status 矛盾的字段不采纳（RECEIPT_INCONSISTENT），绝不默认补齐。
DISPATCH_STATE_BY_STATUS = {
    "PREPARED": "prepared",
    "EXECUTING": "dispatched",
    "COMMITTED": "committed",
    "FAILED_UNKNOWN": "unknown",
    "CANCELED": "canceled",
}
DRAFT_DEBUG_EXECUTION_KIND = "draft_debug_run"
RECOVERY_SEMANTICS = "readonly_recovery"


def receipt_dispatch_guard(value: Any) -> None:
    """attempt 回执必须携带 Runtime 权威三字段且与持久化 status 一致。

    只读取核对（无租约），故 continuation_available 必须为 False 且显式标注
    readonly_recovery；任何缺失或矛盾都按不可采纳处理，不猜测、不降级为成功。
    """
    if type(value) is not dict:
        return
    attempts = [value] if value.get("protocol") == "isolated-draft-debug-v1" and "attempt_id" in value else []
    if type(value.get("active")) is dict:
        attempts.append(value["active"])
    for receipt in attempts:
        if type(receipt) is not dict:
            raise Rejected(502, "RECEIPT_INCONSISTENT: draft debug receipt unreadable; not adopted", "RECEIPT_INCONSISTENT")
        expected = DISPATCH_STATE_BY_STATUS.get(receipt.get("status")) if type(receipt.get("status")) is str else None
        if (
            expected is None
            or receipt.get("execution_kind") != DRAFT_DEBUG_EXECUTION_KIND
            or receipt.get("dispatch_state") != expected
            or receipt.get("continuation_available") is not False
            or receipt.get("recovery_semantics") != RECOVERY_SEMANTICS
        ):
            raise Rejected(
                502,
                "RECEIPT_INCONSISTENT: draft debug dispatch fields absent or contradict the persisted attempt; not adopted",
                "RECEIPT_INCONSISTENT",
            )


class Rejected(runtime_denials.Denial):
    """上游 Runtime 的结构化拒绝：保留状态码与 detail（含 "CODE: " 前缀）并透传原因码。"""

    def __init__(self, status_code: int, detail: str, code: str | None = None) -> None:
        super().__init__(status_code, detail, code)


class DraftDebugRoute(CatalogRoute):
    """CatalogRoute 的 no-store/Vary 语义 + 上游结构化拒绝体 {detail, code} 原样透传。"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Any]]:
        original = APIRoute.get_route_handler(self)

        async def handle(request: Request) -> Any:
            try:
                response = await original(request)
            except Rejected as exc:
                response = JSONResponse(runtime_denials.payload(exc), status_code=exc.status_code, headers=exc.headers)
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid draft debug request"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization, X-AI-User-Token, X-Console-User, X-Console-Tenant, X-Console-Role"
            return response

        return handle


router = APIRouter(prefix="/draft-debug", route_class=DraftDebugRoute)
_transport: httpx.AsyncBaseTransport | None = None


def _status(status_code: int) -> int:
    return status_code if status_code in _PASSTHROUGH else 502


def upstream_rejection(response: httpx.Response) -> Rejected | None:
    """上游严格可归因的拒绝体 → ``Rejected``；否则返回 None 交给通用兜底。

    解析规则收敛在 ``runtime_denials.relay``：白名单状态原样（白名单外归一为 502）、
    ``{detail, code}`` 原样、缺 code 时按 ``"CODE: "`` 前缀还原、**绝不编造**代码；
    只有 detail 没有原因码的拒绝仍以原状态码透传说明（既有无 code 口径不变）。
    """
    denial = runtime_denials.relay(
        response, statuses=_PASSTHROUGH, max_bytes=_MAX_REJECTION_BYTES, allow_detail_only=True
    )
    return None if denial is None else Rejected(denial.status_code, denial.detail, denial.code)


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def key() -> str:
    value = os.environ.get("DRAFT_DEBUG_CONSOLE_SECRET", "")
    if (
        os.environ.get("CONSOLE_ENV", "dev") != "dev"
        or os.environ.get("CONSOLE_DRAFT_DEBUG") != "1"
        or db.engine.url.get_backend_name() != "sqlite"
        or len(value.encode()) < 32
    ):
        raise HTTPException(503, "isolated draft Console profile is disabled")
    _runtime_base()
    return value


async def source(op: Operator, agent: str, version: str) -> tuple[dict[str, Any], str]:
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent)
        row = await session.scalar(
            select(AgentVersion).where(AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent, AgentVersion.version == version)
        )
        if row is None or row.status != "draft":
            raise HTTPException(404, "editable draft unavailable")
        snapshot = {
            "agent_id": agent,
            "version": version,
            "system_prompt": row.system_prompt,
            "model_alias": row.model_alias,
            "harness": row.harness,
            "config": row.config,
        }
        digest = hashlib.sha256(canonical({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")})).hexdigest()
        return snapshot, digest


async def proxy(path: str, token: str, method: str = "GET", body: Any = None, *, real_execution: bool = False) -> Any:
    try:
        async with httpx.AsyncClient(timeout=195 if real_execution else 20, transport=_transport, follow_redirects=False) as client:
            response = await client.request(
                method, _runtime_base() + "/v1/draft-debug" + path, headers={"Authorization": "Bearer " + token}, json=body
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "draft debug result unknown; inspect original attempt, never resend; " + UNVERIFIABLE) from exc
    if not response.is_success:
        rejection = upstream_rejection(response)
        if rejection is not None:
            raise rejection
        raise HTTPException(
            _status(response.status_code), "draft debug request not accepted; inspect authoritative receipt; " + UNVERIFIABLE
        )
    try:
        value = response.json()
    except ValueError as exc:
        raise HTTPException(502, "draft debug response unreadable; inspect original attempt") from exc
    receipt_dispatch_guard(value)
    return value


async def binding(request: Request, op: Operator) -> tuple[str, str]:
    key()
    token = _token(request)
    subject = await _identity(token, op)
    return token, subject


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=8192)
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    mock_override: bool = False
    execution_mode: Literal["mock_only", "local_real"] = "mock_only"


@router.post("/attempts")
async def prepare(body: Prepare, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, subject = await binding(request, op)
    snapshot, digest = await source(op, body.agent_id, body.version)
    if body.expected_digest != digest:
        raise HTTPException(409, "saved draft changed; reload before preparing")
    issued = int(time.time())
    payload = {
        "attempt_id": body.attempt_id,
        "snapshot": snapshot,
        "text": body.text,
        "source_digest": digest,
        "mock_override": body.mock_override,
        "issued_at": issued,
        "tenant_id": op.tenant,
        "subject": subject,
    }
    if body.execution_mode == "local_real":
        payload["execution_mode"] = body.execution_mode
    signature = hmac.new(key().encode(), canonical(payload), hashlib.sha256).hexdigest()
    return await proxy(
        "/attempts",
        token,
        "POST",
        {k: payload[k] for k in ("attempt_id", "snapshot", "text", "source_digest", "mock_override", "execution_mode") if k in payload}
        | {"console_receipt": {"issued_at": issued, "signature": signature}},
    )


@router.get("/attempts")
async def active(request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/attempts", token)


@router.get("/attempts/{attempt_id}")
async def inspect(attempt_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/attempts/" + str(attempt_id), token)


@router.get("/attempts/{attempt_id}/events")
async def events(attempt_id: UUID, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/attempts/" + str(attempt_id) + "/events", token)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1, le=2**53 - 1)
    cancel_prepared: bool = False
    acknowledge_unknown: bool = False


@router.post("/attempts/{attempt_id}/execute")
async def execute(attempt_id: UUID, body: Evidence, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, subject = await binding(request, op)
    row = await proxy("/attempts/" + str(attempt_id), token)
    _, digest = await source(op, row["source_agent"], row["source_version"])
    if digest != row["snapshot_digest"]:
        raise HTTPException(409, "prepared draft changed or became immutable; cancel original registration")
    issued = int(time.time())
    payload = {
        "action": "execute",
        "attempt_id": str(attempt_id),
        "fingerprint": body.fingerprint,
        "revision": body.revision,
        "snapshot_digest": digest,
        "issued_at": issued,
        "tenant_id": op.tenant,
        "subject": subject,
    }
    signature = hmac.new(key().encode(), canonical(payload), hashlib.sha256).hexdigest()
    return await proxy(
        "/attempts/" + str(attempt_id) + "/execute",
        token,
        "POST",
        body.model_dump() | {"console_receipt": {"issued_at": issued, "signature": signature}},
        real_execution=row.get("execution_mode") == "local_real",
    )


@router.post("/attempts/{attempt_id}/acknowledge")
async def acknowledge(attempt_id: UUID, body: Evidence, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/attempts/" + str(attempt_id) + "/acknowledge", token, "POST", body.model_dump())


@router.post("/attempts/{attempt_id}/reconcile")
async def reconcile(attempt_id: UUID, body: Evidence, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy(
        "/attempts/" + str(attempt_id) + "/reconcile", token, "POST", {"fingerprint": body.fingerprint, "revision": body.revision}
    )


class SaveCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=128)
    confirm: bool


@router.post("/attempts/{attempt_id}/case")
async def save_case(attempt_id: UUID, body: SaveCase, request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/attempts/" + str(attempt_id) + "/case", token, "POST", body.model_dump())


@router.get("/cases")
async def cases(request: Request, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    token, _ = await binding(request, op)
    return await proxy("/cases", token)


@router.get("/attempts/{attempt_id}/stream")
async def stream(
    attempt_id: UUID, request: Request, since_seq: int = Query(default=0, ge=0, le=2**53 - 1), op: Operator = Depends(require(Role.ADMIN))
) -> StreamingResponse:
    token, _ = await binding(request, op)
    client = httpx.AsyncClient(timeout=httpx.Timeout(20, read=30), transport=_transport, follow_redirects=False)
    try:
        upstream = await client.send(
            client.build_request(
                "GET",
                _runtime_base() + "/v1/draft-debug/attempts/" + str(attempt_id) + "/stream",
                params={"since_seq": since_seq},
                headers={"Authorization": "Bearer " + token},
            ),
            stream=True,
        )
        if upstream.status_code != 200:
            await upstream.aclose()
            raise HTTPException(
                upstream.status_code if upstream.status_code in {401, 403, 404, 409, 503} else 502, "draft stream unavailable"
            )
    except Exception:
        await client.aclose()
        raise

    async def chunks() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                if await request.is_disconnected():
                    break
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(chunks(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
