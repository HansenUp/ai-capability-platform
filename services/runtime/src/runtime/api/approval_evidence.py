"""可恢复审批证据、历史及显式本机待批到期；不推算批准后的TTL，不自动执行工具。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select

from ai_contract import RunEvent, RunEventType, RunState
from runtime.api import auth
from runtime.api.approval_inbox import PrivateApprovalRoute
from runtime.api.auth import Principal, approver_denial, current_principal, is_admin
from runtime.config import settings
from runtime.state.db import Run, RunEventRow, SessionLocal
from runtime.state.eventlog import EventLog, StaleWriter

router = APIRouter(
    route_class=PrivateApprovalRoute,
    responses={
        422: {
            "description": "Invalid request: validation errors or a private, sanitized rejection.",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [{"$ref": "#/components/schemas/HTTPValidationError"}, {"$ref": "#/components/schemas/ErrorDetail"}]
                    }
                }
            },
        }
    },
)
EXPIRED = "APPROVAL_WAIT_EXPIRED"


def _stamp(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(value) if isinstance(value, str) else None
        return stamp if stamp is not None and stamp.tzinfo is not None and stamp.utcoffset() is not None else None
    except ValueError:
        return None


def local_wait_deadline(now: datetime | None = None) -> str | None:
    """仅dev显式配置的等待期限，默认关闭；已持久化期限不受后来配置变化影响。"""
    raw = os.environ.get("RUNTIME_LOCAL_APPROVAL_WAIT_SECONDS")
    if not raw or settings.runtime_env != "dev":
        return None
    if not raw.isascii() or not raw.isdecimal() or not 60 <= int(raw) <= 86400:
        raise ValueError("local approval wait must be 60..86400 seconds")
    return ((now or datetime.now(UTC)) + timedelta(seconds=int(raw))).isoformat()


def preview_evidence(raw: Any, *, supported: bool, params_hash: str, now: datetime | None = None) -> dict[str, Any]:
    """dry-run仅投影明确对象标识/动作与非负计数；任意错误文本、凭据或备注不进持久证据。"""
    body = raw.get("impact_preview", raw) if isinstance(raw, dict) else None
    status = "available" if supported and isinstance(body, dict) and "error" not in body and "error" not in raw else "unavailable"
    if not supported:
        status = "not_supported"
    objects: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    count: int | None = None
    truncated = False
    if status == "available" and isinstance(body, dict):
        source = body.get("objects")
        if "objects" in body and not isinstance(source, list):
            status = "unavailable"
        if isinstance(source, list):
            if len(source) > 1000:
                status = "unavailable"
            for item in source if len(source) <= 1000 else []:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not 0 < len(item["id"]) <= 128:
                    status = "unavailable"
                    objects = []
                    break
                action = item.get("action")
                if action not in {"close", "update", "delete", "create", "notify"}:
                    status = "unavailable"
                    objects = []
                    break
                if len(objects) < 20:
                    objects.append({"id": item["id"], "action": action})
            count = len(source) if status == "available" else None
            truncated = len(source) > 20
        for key in ("tickets", "notifications", "affected_count"):
            value = body.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**53 - 1:
                counts[key] = value
        if not objects and not counts and count is None:
            status = "unavailable"
    if status != "available":
        objects, counts, count, truncated = [], {}, None, False
    return {
        "status": status,
        "objects": objects,
        "counts": counts,
        "object_count": count,
        "truncated": truncated,
        "source": "tool_dry_run" if supported else "not_supported",
        "checked_at": (now or datetime.now(UTC)).isoformat(),
        "params_hash": params_hash,
    }


def pending_evidence(events: list[RunEvent], now: datetime | None = None) -> list[dict[str, Any]]:
    """仅当前尚未结果/批准/拒绝的调用，最新决策与预演必须使用相同参数指纹。"""
    current = now or datetime.now(UTC)
    requests: dict[str, dict[str, Any]] = {}
    decisions: dict[str, dict[str, Any]] = {}
    done: set[str] = set()
    for event in events:
        cid = event.payload.get("call_id")
        if not isinstance(cid, str):
            continue
        if event.type == RunEventType.TOOL_REQUESTED:
            requests[cid] = event.payload
        elif event.type == RunEventType.TOOL_DECISION:
            decisions[cid] = event.payload
            done.discard(cid)
        elif event.type in {RunEventType.TOOL_RESULT, RunEventType.TOOL_APPROVED, RunEventType.TOOL_REJECTED}:
            done.add(cid)
    result = []
    for cid, decision in decisions.items():
        if cid in done or decision.get("decision") != "require_approval":
            continue
        phash = decision.get("params_hash")
        preview = decision.get("impact_preview")
        if not isinstance(preview, dict) or preview.get("params_hash") != phash:
            preview = {
                "status": "unavailable",
                "objects": [],
                "counts": {},
                "object_count": None,
                "truncated": False,
                "source": "not_recorded",
                "checked_at": None,
                "params_hash": phash,
            }
        raw_deadline = decision.get("pending_deadline")
        deadline = _stamp(raw_deadline)
        result.append(
            {
                "call_id": cid,
                "tool": requests.get(cid, {}).get("tool"),
                "params_hash": phash,
                "preview": preview,
                "pending_deadline": deadline.isoformat() if deadline else None,
                "expired": bool(deadline and current >= deadline),
                "deadline_invalid": raw_deadline is not None and deadline is None,
            }
        )
    return result


def check_pending_deadline(events: list[RunEvent], items: list[Any], now: datetime | None = None) -> None:
    pending = {item["call_id"]: item for item in pending_evidence(events, now)}
    for requested in items:
        cid = requested.call_id if hasattr(requested, "call_id") else requested.get("call_id")
        item = pending.get(cid)
        if item is not None and (item["expired"] or item["deadline_invalid"]):
            raise HTTPException(409, "approval waiting deadline expired or invalid; no tool execution allowed")


def _human(principal: Principal) -> None:
    if not auth.settings.auth_required:
        raise HTTPException(503, "approval evidence requires enforced user authentication")
    if principal.auth_method != "user":
        raise HTTPException(403, "approval evidence requires a verified human user")


async def _access(run_id: str, request: Request, principal: Principal) -> str:
    from runtime.api.messages import run_reader

    _human(principal)
    return await run_reader(run_id, request, principal)


@router.get("/v1/approvals/{run_id}/evidence")
async def read_evidence(run_id: str, request: Request, principal: Annotated[Principal, Depends(current_principal)]) -> dict[str, Any]:
    access = await _access(run_id, request, principal)
    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run unavailable")
        if access == "approval" and run.state != "auth-required":
            raise HTTPException(403, "approval visibility changed; read authorization again")
        events = await EventLog(session).list(run_id)
        return {
            "run_id": run_id,
            "state": run.state,
            "last_seq": run.last_seq,
            "pending": pending_evidence(events) if run.state == "auth-required" else [],
            "snapshot_guaranteed": False,
        }


class ExpireBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_last_seq: int = Field(ge=0)


@router.post("/v1/approvals/{run_id}/expire")
async def expire_approval(
    run_id: str, body: ExpireBody, request: Request, principal: Annotated[Principal, Depends(current_principal)]
) -> dict[str, Any]:
    from runtime.api.workbench import lock_scope, user_scope

    _human(principal)
    if settings.runtime_env != "dev":
        raise HTTPException(503, "explicit approval expiry is local-dev only")
    scope_id = user_scope(principal)
    try:
        async with SessionLocal() as session:
            scope = await lock_scope(session, scope_id)
            if scope.active_attempt is not None:
                raise HTTPException(409, "WORKBENCH_LOCKED: resolve the original attempt before expiry")
            run = await session.get(Run, run_id)
            if run is None or run.tenant_id != principal.tenant_id:
                raise HTTPException(404, "Run unavailable")
            if run.agent_id == "f4-data-query" or run.model_alias in {"synthetic-sales", "synthetic-analytics"}:
                if run.subject != principal.subject:
                    raise HTTPException(403, "reserved profile is owner-only")
            if principal.subject != run.subject and approver_denial(principal, run.subject) is not None:
                raise HTTPException(403, "not permitted to expire this approval")
            if run.state != "auth-required" or run.last_seq != body.expected_last_seq:
                raise HTTPException(409, "approval state or sequence changed; read before expiry")
            log = EventLog(session)
            pending = pending_evidence(await log.list(run_id))
            if not pending or not all(item["expired"] and not item["deadline_invalid"] for item in pending):
                raise HTTPException(409, "current approval calls have not all reached their waiting deadline")
            for item in pending:
                await log.append(
                    run_id,
                    RunEventType.TOOL_REJECTED,
                    {"call_id": item["call_id"], "params_hash": item["params_hash"], "approver": principal.subject, "reason": EXPIRED},
                )
            await log.append(
                run_id,
                RunEventType.RUN_ERROR,
                {"code": EXPIRED, "message": "Approval waiting deadline expired; no tool executed", "actor": principal.subject},
            )
            await log.transition(run_id, RunState.FAILED, EXPIRED)
            await session.commit()
            return {"run_id": run_id, "state": "failed", "outcome": "expired"}
    except StaleWriter as exc:
        raise HTTPException(409, "approval changed concurrently; read before expiry") from exc


def _history_scope(principal: Principal) -> str:
    return hashlib.sha256(json.dumps([principal.tenant_id, principal.subject], separators=(",", ":")).encode()).hexdigest()


def _history_cursor(value: str, principal: Principal) -> tuple[datetime, str, int]:
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        body = json.loads(raw)
        if not isinstance(body, dict) or set(body) != {"s", "t", "r", "q"} or body["s"] != _history_scope(principal):
            raise ValueError
        stamp = _stamp(body["t"])
        if stamp is None or not isinstance(body["r"], str) or not 0 < len(body["r"]) <= 40 or type(body["q"]) is not int or body["q"] < 1:
            raise ValueError
        return stamp, body["r"], body["q"]
    except (ValueError, TypeError, KeyError, binascii.Error) as exc:
        raise HTTPException(422, "invalid approval history cursor") from exc


@router.get("/v1/approvals/history")
async def approval_history(
    request: Request,
    principal: Annotated[Principal, Depends(current_principal)],
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
) -> dict[str, Any]:
    _human(principal)
    if set(request.query_params) - {"limit", "cursor"} or any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise HTTPException(422, "invalid approval history query")
    q = (
        select(RunEventRow, Run.agent_id, Run.agent_version)
        .join(Run, Run.run_id == RunEventRow.run_id)
        .where(Run.tenant_id == principal.tenant_id, RunEventRow.type.in_(["tool.approved", "tool.rejected"]))
    )
    q = q.where(
        or_(
            and_(Run.agent_id != "f4-data-query", Run.model_alias.notin_(["synthetic-sales", "synthetic-analytics"])),
            Run.subject == principal.subject,
        )
    )
    if not is_admin(principal):
        q = q.where(or_(Run.subject == principal.subject, RunEventRow.payload["approver"].as_string() == principal.subject))
    if cursor is not None:
        stamp, run_id, seq = _history_cursor(cursor, principal)
        q = q.where(
            or_(
                RunEventRow.ts < stamp,
                and_(RunEventRow.ts == stamp, RunEventRow.run_id < run_id),
                and_(RunEventRow.ts == stamp, RunEventRow.run_id == run_id, RunEventRow.seq < seq),
            )
        )
    q = q.order_by(RunEventRow.ts.desc(), RunEventRow.run_id.desc(), RunEventRow.seq.desc()).limit(limit + 1)
    async with SessionLocal() as session:
        rows = list((await session.execute(q)).all())
    page = rows[:limit]
    items = [
        {
            "run_id": event.run_id,
            "agent_id": agent_id,
            "agent_version": version,
            "seq": event.seq,
            "at": event.ts.isoformat(),
            "call_id": event.payload.get("call_id"),
            "outcome": "expired" if event.payload.get("reason") == EXPIRED else "approved" if event.type == "tool.approved" else "rejected",
        }
        for event, agent_id, version in page
    ]
    next_cursor = None
    if len(rows) > limit:
        event = page[-1][0]
        next_cursor = (
            base64.urlsafe_b64encode(
                json.dumps(
                    {"s": _history_scope(principal), "t": event.ts.isoformat(), "r": event.run_id, "q": event.seq}, separators=(",", ":")
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
    return {"items": items, "next_cursor": next_cursor, "snapshot_guaranteed": False}


async def inbox_metadata(run_ids: list[str]) -> dict[str, dict[str, Any]]:
    """每页每Run仅取最近128条审批投影，截断时不给出伪造汇总。"""
    result: dict[str, dict[str, Any]] = {}
    async with SessionLocal() as session:
        for run_id in run_ids:
            query = (
                select(RunEventRow.seq, RunEventRow.type, RunEventRow.payload, RunEventRow.ts)
                .where(
                    RunEventRow.run_id == run_id, RunEventRow.type.in_(["tool.decision", "tool.approved", "tool.rejected", "tool.result"])
                )
                .order_by(RunEventRow.seq.desc())
                .limit(129)
            )
            rows = list((await session.execute(query)).all())
            summary: dict[str, Any] = {"pending_deadline": None, "preview_status": "unavailable"}
            if len(rows) <= 128:
                events = [
                    RunEvent(run_id=run_id, seq=row.seq, type=RunEventType(row.type), payload=row.payload, ts=row.ts)
                    for row in reversed(rows)
                ]
                pending = pending_evidence(events)
                deadlines = [stamp for item in pending if (stamp := _stamp(item["pending_deadline"])) is not None]
                if deadlines:
                    summary["pending_deadline"] = min(deadlines)
                statuses = {item["preview"].get("status") for item in pending}
                if statuses == {"available"}:
                    summary["preview_status"] = "available"
                elif statuses == {"not_supported"}:
                    summary["preview_status"] = "not_supported"
            result[run_id] = summary
    return result
