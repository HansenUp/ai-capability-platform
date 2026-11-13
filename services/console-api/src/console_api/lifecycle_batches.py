"""本机显式生命周期批次：冻结预检、逐项一次执行、未知观察与本人收口。

批次不是跨服务事务；每项先持久登记EXECUTING再调用既有生命周期服务，网络未知不得重发。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from collections.abc import Awaitable, Callable, Coroutine
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, Integer, String, delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from starlette.responses import JSONResponse

from console_api import eval_gate, runtime_client
from console_api.auth import Operator, Role, assert_assigned, require
from console_api.db import Agent, AgentVersion, Audit, Base, SessionLocal, UserAgent, UTCDateTime, Visibility

Action = Literal["publish", "offline", "assign_admins", "set_visibility"]
Callback = Callable[[str, str, str, dict[str, Any], Operator, str], Awaitable[dict[str, Any]]]
_execute_callback: Callback | None = None
_observe_callback: Callback | None = None
_current_claim: ContextVar[tuple[str, str, str] | None] = ContextVar("lifecycle_claim", default=None)
TERMINAL = {"COMMITTED", "REJECTED", "CANCELLED", "OBSERVED"}


class LifecycleBatch(Base):
    __tablename__ = "t_console_lifecycle_batch"
    batch_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(32))
    fingerprint: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))


class LifecycleClaim(Base):
    """按Agent串行，覆盖同Agent多个版本及实际管理员归属变更。"""

    __tablename__ = "t_console_lifecycle_claim"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(80))


class LocalRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                result = await original(request)
            except HTTPException as exc:
                result = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                result = JSONResponse({"detail": "invalid lifecycle batch request"}, status_code=422)
            result.headers["Cache-Control"] = "no-store"
            result.headers["Vary"] = "X-Console-User, X-Console-Tenant, X-Console-Role"
            return result

        return handle


router = APIRouter(tags=["Local explicit lifecycle batches"], route_class=LocalRoute)


def configure_callbacks(*, execute: Callback | None, observe: Callback | None = None) -> None:
    global _execute_callback, _observe_callback
    _execute_callback, _observe_callback = execute, observe


def enabled() -> bool:
    return os.environ.get("CONSOLE_ENV", "dev") == "dev" and os.environ.get("CONSOLE_LIFECYCLE_BATCHES") == "1"


def _local_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return (
            url.scheme in {"http", "https"}
            and url.hostname in {"localhost", "127.0.0.1", "::1"}
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment
            and (url.port is None or 1 <= url.port <= 65535)
        )
    except ValueError:
        return False


def _guard() -> None:
    if not enabled():
        raise HTTPException(503, "local lifecycle batches are disabled")
    if eval_gate.MODE == "langfuse" and not _local_url(os.environ.get("LANGFUSE_HOST", "http://localhost:3000")):
        raise HTTPException(503, "lifecycle evaluation source must be local")
    if not _local_url(runtime_client.RUNTIME_ADMIN_URL) or (runtime_client.TOKEN_URL and not _local_url(runtime_client.TOKEN_URL)):
        raise HTTPException(503, "lifecycle sources must be local")


async def assert_mutation_allowed(session: AsyncSession, op: Operator, agent_id: str, version: str | None = None) -> None:
    """持久claim始终生效；关闭本机功能不能解除旧未知锁，存储故障失败关闭。"""
    try:
        claim = await session.get(LifecycleClaim, (op.tenant, agent_id))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "lifecycle mutation lock source unavailable") from exc
    if claim is not None and _current_claim.get() != (op.tenant, agent_id, claim.claim_id):
        raise HTTPException(409, "Agent has an unresolved lifecycle mutation; inspect its batch before new changes")


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    agent_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    expected_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    eval_run_ref: str | None = Field(default=None, max_length=128)
    eval_passed: bool | None = None
    canary_percent: int = Field(default=100, ge=0, le=100)
    canary_allowlist: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(default_factory=list, max_length=1000)
    users: list[Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[^\s\x00-\x1f\x7f]+$")]] | None = Field(
        default=None, max_length=1000
    )
    groups: list[Annotated[str, Field(min_length=1, max_length=128)]] | None = Field(default=None, max_length=1000)
    roles: list[Annotated[str, Field(min_length=1, max_length=128)]] | None = Field(default=None, max_length=1000)
    allowlist: list[Annotated[str, Field(min_length=1, max_length=128)]] | None = Field(default=None, max_length=1000)


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: UUID
    action: Action
    items: list[Target] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique(self) -> Prepare:
        if len({(x.agent_id, x.version) for x in self.items}) != len(self.items):
            raise ValueError("duplicate version")
        if self.action in {"assign_admins", "set_visibility"} and len({x.agent_id for x in self.items}) != len(self.items):
            raise ValueError("duplicate Agent administrator replacement")
        if self.action == "assign_admins" and any(x.users is None for x in self.items):
            raise ValueError("explicit users list required")
        if self.action != "assign_admins" and any(x.users is not None for x in self.items):
            raise ValueError("users only applies to administrator replacement")
        if self.action == "set_visibility" and any(x.groups is None or x.roles is None or x.allowlist is None for x in self.items):
            raise ValueError("explicit groups, roles and allowlist required")
        if self.action != "set_visibility" and any(
            x.groups is not None or x.roles is not None or x.allowlist is not None for x in self.items
        ):
            raise ValueError("visibility fields only apply to visibility replacement")
        return self


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=1)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def config_digest(row: AgentVersion) -> str:
    return _digest({"system_prompt": row.system_prompt, "model_alias": row.model_alias, "harness": row.harness, "config": row.config})


def _audit(session: AsyncSession, op: Operator, action: str, batch: LifecycleBatch, detail: dict[str, Any]) -> None:
    session.add(Audit(tenant_id=op.tenant, actor=op.user, action=action, object=batch.batch_id, detail=detail))


def _view(batch: LifecycleBatch) -> dict[str, Any]:
    items = [{k: v for k, v in row.items() if k != "snapshot"} for row in batch.items]
    states = {row["status"] for row in items}
    status = "PENDING_OBSERVATION" if states & {"EXECUTING", "UNKNOWN"} else "COMPLETED" if states <= TERMINAL else "PREPARED"
    return {
        "batch_id": batch.batch_id,
        "tenant_id": batch.tenant_id,
        "actor": batch.actor,
        "action": batch.action,
        "fingerprint": batch.fingerprint,
        "revision": batch.revision,
        "status": status,
        "items": items,
        "created_at": batch.created_at.isoformat(),
        "transactional": False,
        "scope": "local_explicit_lifecycle_batch",
    }


async def _batch(session: AsyncSession, batch_id: str, op: Operator) -> LifecycleBatch:
    row = await session.get(LifecycleBatch, batch_id)
    if row is None or row.tenant_id != op.tenant or row.actor != op.user:
        raise HTTPException(404, "lifecycle batch unavailable")
    if row.action == "assign_admins" and op.role < Role.TENANT_ADMIN:
        raise HTTPException(403, "administrator replacement requires TENANT_ADMIN")
    for item in row.items:
        try:
            await assert_assigned(session, op, item["agent_id"])
        except HTTPException as exc:
            if exc.status_code == 403:
                raise HTTPException(404, "lifecycle batch unavailable") from exc
            raise
    return row


def _check_confirm(batch: LifecycleBatch, body: Confirm) -> None:
    if batch.revision != body.revision or batch.fingerprint != body.fingerprint:
        raise HTTPException(409, "batch revision or fingerprint changed; read the batch again")


def _no_pending(batch: LifecycleBatch) -> None:
    if any(row["status"] in {"EXECUTING", "UNKNOWN"} for row in batch.items):
        raise HTTPException(409, "unresolved batch item must be observed before other mutations")


async def _cas(session: AsyncSession, batch: LifecycleBatch, items: list[dict[str, Any]]) -> None:
    result = await session.execute(
        update(LifecycleBatch)
        .where(LifecycleBatch.batch_id == batch.batch_id, LifecycleBatch.revision == batch.revision)
        .values(items=items, revision=batch.revision + 1)
        .execution_options(synchronize_session=False)
    )
    if cast(CursorResult[Any], result).rowcount != 1:
        raise HTTPException(409, "batch changed concurrently; read before further action")


async def _target(session: AsyncSession, op: Operator, agent_id: str, version: str) -> AgentVersion:
    try:
        await assert_assigned(session, op, agent_id)
    except HTTPException as exc:
        if exc.status_code == 403:
            raise HTTPException(404, "Agent version unavailable") from exc
        raise
    await session.scalar(select(Agent).where(Agent.tenant_id == op.tenant, Agent.agent_id == agent_id).with_for_update())
    row = await session.scalar(
        select(AgentVersion)
        .where(AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.version == version)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Agent version unavailable")
    return row


async def _resource_digest(session: AsyncSession, op: Operator, action: str, agent_id: str) -> str | None:
    if action == "assign_admins":
        users = list(
            (
                await session.scalars(
                    select(UserAgent.user).where(UserAgent.tenant_id == op.tenant, UserAgent.agent_id == agent_id).order_by(UserAgent.user)
                )
            ).all()
        )
        return _digest({"users": users})
    if action == "set_visibility":
        visibility = await session.scalar(select(Visibility).where(Visibility.tenant_id == op.tenant, Visibility.agent_id == agent_id))
        return _digest(
            None if visibility is None else {"groups": visibility.groups, "roles": visibility.roles, "allowlist": visibility.allowlist}
        )
    return None


def _parameters(action: str, target: Target, request_id: str) -> dict[str, Any]:
    if action == "publish":
        return {
            "eval_run_ref": target.eval_run_ref,
            "eval_passed": target.eval_passed,
            "canary_percent": target.canary_percent,
            "canary_allowlist": list(dict.fromkeys(target.canary_allowlist)),
        }
    if action == "assign_admins":
        return {"users": sorted(set(target.users or []))}
    if action == "set_visibility":
        return {key: sorted(set(getattr(target, key) or [])) for key in ("groups", "roles", "allowlist")}
    return {"request_id": request_id}


async def _checks(action: str, row: AgentVersion, parameters: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if action == "publish":
        if row.status not in {"draft", "published"}:
            problems.append("only draft or published versions can use the publish path")
        if parameters["canary_percent"] == 0:
            if not parameters["canary_allowlist"]:
                problems.append("0% pre-release requires an explicit allowlist")
        else:
            reason = await eval_gate.check(row.agent_id, row.version, parameters["eval_run_ref"], parameters["eval_passed"], row.tenant_id)
            if reason:
                problems.append("evaluation gate: " + reason)
    if action == "offline" and row.status != "published":
        problems.append("only published versions can be taken offline")
    return problems


@router.post("/lifecycle-batches", status_code=201)
async def prepare_batch(body: Prepare, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    _guard()
    if body.action == "assign_admins" and op.role < Role.TENANT_ADMIN:
        raise HTTPException(403, "administrator replacement requires TENANT_ADMIN")
    batch_id = str(body.batch_id)
    fingerprint = _digest(body.model_dump(mode="json"))
    async with SessionLocal() as session:
        existing = await session.get(LifecycleBatch, batch_id)
        if existing is not None:
            if existing.tenant_id != op.tenant or existing.actor != op.user:
                raise HTTPException(404, "lifecycle batch unavailable")
            if existing.fingerprint != fingerprint:
                raise HTTPException(409, "batch id already binds different content")
            return _view(await _batch(session, batch_id, op))
        items = []
        for index, target in enumerate(body.items):
            row = await _target(session, op, target.agent_id, target.version)
            digest = config_digest(row)
            if target.expected_digest is not None and target.expected_digest != digest:
                raise HTTPException(409, "Agent configuration changed; prepare again explicitly")
            parameters = _parameters(body.action, target, f"{batch_id}:{index}")
            checks = await _checks(body.action, row, parameters)
            item = {
                "agent_id": row.agent_id,
                "version": row.version,
                "config_digest": digest,
                "source_status": row.status,
                "resource_digest": await _resource_digest(session, op, body.action, row.agent_id),
                "parameters": parameters,
                "checks": checks,
                "status": "PREPARED",
                "acknowledged": False,
                "result": None,
                "snapshot": {
                    "system_prompt": row.system_prompt,
                    "model_alias": row.model_alias,
                    "harness": row.harness,
                    "config": row.config,
                },
            }
            items.append(item)
        batch = LifecycleBatch(
            batch_id=batch_id, tenant_id=op.tenant, actor=op.user, action=body.action, fingerprint=fingerprint, revision=1, items=items
        )
        session.add(batch)
        _audit(session, op, "lifecycle.prepare", batch, {"action": body.action, "items": len(items), "fingerprint": fingerprint})
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(409, "batch id registered concurrently; read existing batch") from None
    async with SessionLocal() as session:
        return _view(await _batch(session, batch_id, op))


@router.get("/lifecycle-batches/{batch_id}")
async def read_batch(batch_id: UUID, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    _guard()
    async with SessionLocal() as session:
        return _view(await _batch(session, str(batch_id), op))


@router.post("/lifecycle-batches/{batch_id}/items/{index}/execute")
async def execute_item(
    batch_id: UUID, index: Annotated[int, Path(ge=0, le=19)], body: Confirm, op: Operator = Depends(require(Role.ADMIN))
) -> dict[str, Any]:
    _guard()
    if _execute_callback is None:
        raise HTTPException(503, "lifecycle executor is not configured")
    key = str(batch_id)
    async with SessionLocal() as session:
        batch = await _batch(session, key, op)
        _check_confirm(batch, body)
        _no_pending(batch)
        if index >= len(batch.items) or batch.items[index]["status"] != "PREPARED":
            raise HTTPException(409, "item is not prepared")
        if batch.action == "assign_admins" and op.role < Role.TENANT_ADMIN:
            raise HTTPException(403, "administrator replacement requires TENANT_ADMIN")
        item = copy.deepcopy(batch.items[index])
        row = await _target(session, op, item["agent_id"], item["version"])
        if config_digest(row) != item["config_digest"] or row.status != item["source_status"]:
            raise HTTPException(409, "prepared version changed; cancel and prepare a new batch")
        if item["resource_digest"] != await _resource_digest(session, op, batch.action, item["agent_id"]):
            raise HTTPException(409, "Agent management resource changed; prepare a new batch")
        problems = await _checks(batch.action, row, item["parameters"])
        if problems:
            raise HTTPException(409, "current item checks failed: " + "; ".join(problems))
        claim_id = f"{key}:{index}"
        session.add(LifecycleClaim(tenant_id=op.tenant, agent_id=item["agent_id"], claim_id=claim_id))
        items = copy.deepcopy(batch.items)
        items[index]["status"] = "EXECUTING"
        with session.no_autoflush:
            await _cas(session, batch, items)
        _audit(session, op, "lifecycle.execute", batch, {"index": index, "claim_id": claim_id})
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(409, "Agent already has an unresolved lifecycle operation") from None
        action = batch.action
    result_body: dict[str, Any]
    context_token = _current_claim.set((op.tenant, item["agent_id"], claim_id))
    try:
        result = await _execute_callback(action, item["agent_id"], item["version"], item["parameters"], op, item["config_digest"])
        status, result_body = (
            "COMMITTED",
            {
                "effect": "confirmed",
                "value": {
                    k: v
                    for k, v in result.items()
                    if k
                    in {
                        "agent_id",
                        "version",
                        "status",
                        "canary",
                        "active_version",
                        "retired",
                        "users",
                        "groups",
                        "roles",
                        "allowlist",
                        "request_id",
                    }
                },
            },
        )
    except HTTPException as exc:
        # A callback conflict can follow a remote commit. It is not proof of
        # no effect, so keep the claim until read-only observation and ACK.
        if exc.status_code in {401, 403, 404, 422}:
            status, result_body = "REJECTED", {"effect": "not_applied", "http_status": exc.status_code}
        else:
            status, result_body = "UNKNOWN", {"effect": "unknown", "reason": "source did not confirm completion; do not retry"}
    except Exception:
        status, result_body = "UNKNOWN", {"effect": "unknown", "reason": "source did not confirm completion; do not retry"}
    finally:
        _current_claim.reset(context_token)
    async with SessionLocal() as session:
        batch = await _batch(session, key, op)
        items = copy.deepcopy(batch.items)
        items[index]["status"], items[index]["result"] = status, result_body
        await _cas(session, batch, items)
        _audit(session, op, "lifecycle.result", batch, {"index": index, "status": status})
        await session.commit()
    async with SessionLocal() as session:
        return _view(await _batch(session, key, op))


@router.post("/lifecycle-batches/{batch_id}/items/{index}/observe")
async def observe_item(
    batch_id: UUID, index: Annotated[int, Path(ge=0, le=19)], body: Confirm, op: Operator = Depends(require(Role.ADMIN))
) -> dict[str, Any]:
    _guard()
    if _observe_callback is None:
        raise HTTPException(503, "read-only lifecycle observer is not configured")
    key = str(batch_id)
    async with SessionLocal() as session:
        batch = await _batch(session, key, op)
        _check_confirm(batch, body)
        if index >= len(batch.items) or batch.items[index]["status"] not in {"EXECUTING", "UNKNOWN"}:
            raise HTTPException(409, "item has no unknown effect to observe")
        item, action = copy.deepcopy(batch.items[index]), batch.action
        await _target(session, op, item["agent_id"], item["version"])
    try:
        result = await _observe_callback(action, item["agent_id"], item["version"], item["parameters"], op, item["config_digest"])
    except Exception:
        result = {"observed": False}
    if not isinstance(result, dict):
        result = {"observed": False}
    async with SessionLocal() as session:
        batch = await _batch(session, key, op)
        _check_confirm(batch, body)
        items = copy.deepcopy(batch.items)
        if result.get("observed") is True:
            items[index]["status"] = "OBSERVED"
            items[index]["result"] = {"effect": "target_state_observed_not_causal_proof", "evidence": result.get("evidence", {})}
        else:
            items[index]["status"] = "UNKNOWN"
            items[index]["result"] = {"effect": "unknown", "reason": "read-only observation did not confirm target state"}
        await _cas(session, batch, items)
        _audit(session, op, "lifecycle.observe", batch, {"index": index, "status": items[index]["status"]})
        await session.commit()
    async with SessionLocal() as session:
        return _view(await _batch(session, key, op))


@router.post("/lifecycle-batches/{batch_id}/items/{index}/acknowledge")
async def acknowledge_item(
    batch_id: UUID, index: Annotated[int, Path(ge=0, le=19)], body: Confirm, op: Operator = Depends(require(Role.ADMIN))
) -> dict[str, Any]:
    _guard()
    key = str(batch_id)
    async with SessionLocal() as session:
        batch = await _batch(session, key, op)
        _check_confirm(batch, body)
        _no_pending(batch)
        if index >= len(batch.items) or batch.items[index]["status"] not in TERMINAL or batch.items[index]["acknowledged"]:
            raise HTTPException(409, "item is not awaiting owner acknowledgement")
        item = batch.items[index]
        items = copy.deepcopy(batch.items)
        items[index]["acknowledged"] = True
        await _cas(session, batch, items)
        await session.execute(
            delete(LifecycleClaim).where(
                LifecycleClaim.tenant_id == op.tenant,
                LifecycleClaim.agent_id == item["agent_id"],
                LifecycleClaim.claim_id == f"{key}:{index}",
            )
        )
        _audit(session, op, "lifecycle.acknowledge", batch, {"index": index})
        await session.commit()
    async with SessionLocal() as session:
        return _view(await _batch(session, key, op))


@router.post("/lifecycle-batches/{batch_id}/cancel")
async def cancel_batch(batch_id: UUID, body: Confirm, op: Operator = Depends(require(Role.ADMIN))) -> dict[str, Any]:
    _guard()
    async with SessionLocal() as session:
        batch = await _batch(session, str(batch_id), op)
        _check_confirm(batch, body)
        _no_pending(batch)
        items = copy.deepcopy(batch.items)
        for item in items:
            if item["status"] == "PREPARED":
                item["status"] = "CANCELLED"
        await _cas(session, batch, items)
        _audit(session, op, "lifecycle.cancel", batch, {"cancelled_prepared_items": sum(x["status"] == "CANCELLED" for x in items)})
        await session.commit()
    async with SessionLocal() as session:
        return _view(await _batch(session, str(batch_id), op))
