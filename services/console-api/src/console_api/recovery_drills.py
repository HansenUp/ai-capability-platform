"""Explicit local synthetic recovery drills; never production or arbitrary commands."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import JSON, String, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from console_api import db
from console_api.auth import Operator, Role, require
from console_api.capability_catalog import CatalogRoute, _identity, _runtime_base, _token
from console_api.db import Base, SessionLocal, UTCDateTime, _now

ROOT = Path(__file__).resolve().parents[4]
router = APIRouter(prefix="/recovery-drills", route_class=CatalogRoute)
_transport: httpx.AsyncBaseTransport | None = None
_lock = asyncio.Lock()
_tasks: set[asyncio.Task[Any]] = set()
_processes: set[asyncio.subprocess.Process] = set()
_stopping = False


class RecoveryDrill(Base):
    __tablename__ = "t_console_recovery_drill"
    drill_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32))
    active_slot: Mapped[str | None] = mapped_column(String(8), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


def enabled() -> None:
    if (
        os.environ.get("CONSOLE_LOCAL_RECOVERY_DRILL") != "1"
        or os.environ.get("CONSOLE_ENV", "dev") != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
    ):
        raise HTTPException(503, "local synthetic recovery drill disabled")
    _runtime_base()


async def authorization(request: Request, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Operator:
    enabled()
    token = _token(request)
    await _identity(token, op)
    try:
        async with httpx.AsyncClient(timeout=5, transport=_transport, follow_redirects=False) as client:
            identity_response = await client.get(_runtime_base() + "/v1/workbench/identity", headers={"Authorization": "Bearer " + token})
            if identity_response.status_code != 200 or len(identity_response.content) > 16384:
                raise HTTPException(403, "terminal human identity required")
            try:
                identity_value = identity_response.json()
            except ValueError as exc:
                raise HTTPException(502, "terminal identity response invalid") from exc
            if not isinstance(identity_value, dict) or identity_value.get("actor") is not None:
                raise HTTPException(403, "delegated identity cannot start local recovery drills")
            async with client.stream("GET", _runtime_base() + "/admin/nodes", headers={"Authorization": "Bearer " + token}) as response:
                status_code = response.status_code
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Runtime administrator verification unavailable") from exc
    if status_code != 200:
        raise HTTPException(403 if status_code in {401, 403} else 502, "Runtime platform administrator verification failed")
    return op


def public(row: RecoveryDrill) -> dict[str, Any]:
    return {
        "drill_id": row.drill_id,
        "tenant_id": row.tenant_id,
        "owner": row.owner,
        "status": row.status,
        "created_at": row.created_at.isoformat(),
        "scope": "local-synthetic",
        "result": row.result,
    }


async def start() -> None:
    global _stopping
    _stopping = False
    async with SessionLocal() as session:
        for row in (await session.scalars(select(RecoveryDrill).where(RecoveryDrill.status == "RUNNING"))).all():
            row.status = "FAILED_UNKNOWN"
            row.result = {"reason": "Console restarted; original drill was not automatically replayed"}
        await session.commit()


async def stop() -> None:
    global _stopping
    _stopping = True
    for process in tuple(_processes):
        if process.returncode is None:
            process.terminate()
    if _tasks:
        await asyncio.wait(tuple(_tasks), timeout=30)


async def _run(drill_id: str) -> None:
    result: dict[str, Any] = {"reason": "result unknown; do not automatically restart"}
    status = "FAILED_UNKNOWN"
    try:
        with tempfile.TemporaryDirectory(prefix="console-recovery-") as directory:
            os.chmod(directory, 0o700)
            output = Path(directory) / "result.json"
            process = await asyncio.create_subprocess_exec(
                str(ROOT / ".venv/bin/python"),
                str(ROOT / "scripts/verify_r2_isolated_recovery.py"),
                "--output",
                str(output),
                cwd=ROOT,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            _processes.add(process)
            try:
                if _stopping:
                    process.terminate()
                code = await process.wait()
                if output.exists() and output.stat().st_size < 1024 * 1024:
                    value = json.loads(output.read_text())
                    # Never expose filesystem paths, process IDs or child logs.
                    fields = (
                        "passed",
                        "scope",
                        "run_id",
                        "lease_before",
                        "final",
                        "recovery_seconds",
                        "event_seq",
                        "tool_attempts",
                        "tool_effects",
                        "cleanup",
                        "jwks_fetches",
                    )
                    result = {k: value[k] for k in fields if k in value}
                    if isinstance(result.get("lease_before"), list) and len(result["lease_before"]) == 3:
                        result["lease_before"][0] = "isolated-worker"
                    if isinstance(result.get("cleanup"), dict):
                        result["cleanup"] = {
                            k: result["cleanup"].get(k) is True for k in ("worker_pids_exited", "owned_container_removed", "token_removed")
                        }
                    if (
                        code == 0
                        and value.get("passed") is True
                        and value.get("scope") == "local-synthetic"
                        and all(
                            result.get("cleanup", {}).get(k) for k in ("worker_pids_exited", "owned_container_removed", "token_removed")
                        )
                    ):
                        status = "COMPLETED"
            finally:
                _processes.discard(process)
    except Exception:
        result = {"reason": "execution failed or result unavailable; inspect original drill, do not restart automatically"}
    async with SessionLocal() as session:
        row = await session.get(RecoveryDrill, drill_id)
        if row:
            row.status, row.result = status, result
            row.active_slot = None if status == "COMPLETED" else "active"
            await session.commit()


class Launch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drill_id: UUID
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_confirmation(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit true confirmation required")
        return True


@router.get("/identity")
async def identity(op: Operator = Depends(authorization)) -> dict[str, Any]:
    return {"user": op.user, "tenant": op.tenant, "console_role": op.role.name, "runtime_platform_admin": True, "scope": "local-synthetic"}


@router.post("", status_code=202)
async def launch(body: Launch, op: Operator = Depends(authorization)) -> dict[str, Any]:
    async with _lock:
        async with SessionLocal() as session:
            existing = await session.get(RecoveryDrill, str(body.drill_id))
            if existing:
                if existing.tenant_id != op.tenant or existing.owner != op.user:
                    raise HTTPException(404, "drill unavailable")
                return public(existing)
            if _stopping or await session.scalar(select(RecoveryDrill.drill_id).where(RecoveryDrill.active_slot == "active").limit(1)):
                raise HTTPException(409, "a local drill is active; inspect original result")
            row = RecoveryDrill(drill_id=str(body.drill_id), tenant_id=op.tenant, owner=op.user, status="RUNNING", active_slot="active")
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise HTTPException(409, "a local drill is active; inspect original result") from exc
            task = asyncio.create_task(_run(row.drill_id))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
            return public(row)


@router.get("")
async def history(op: Operator = Depends(authorization)) -> dict[str, Any]:
    async with SessionLocal() as session:
        rows = (
            await session.scalars(
                select(RecoveryDrill)
                .where(RecoveryDrill.tenant_id == op.tenant, RecoveryDrill.owner == op.user)
                .order_by(RecoveryDrill.created_at.desc())
                .limit(20)
            )
        ).all()
        return {"items": [public(row) for row in rows]}


@router.get("/{drill_id}")
async def inspect(drill_id: UUID, op: Operator = Depends(authorization)) -> dict[str, Any]:
    async with SessionLocal() as session:
        row = await session.get(RecoveryDrill, str(drill_id))
        if row is None or row.tenant_id != op.tenant or row.owner != op.user:
            raise HTTPException(404, "drill unavailable")
        return public(row)
