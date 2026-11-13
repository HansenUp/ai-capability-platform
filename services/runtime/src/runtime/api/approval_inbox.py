"""受限审批收件箱：只列可进入现有审批视图的他人待批 Run 元信息。

不扩大 /v1/runs 的本人列表，不提供工具参数、输入或完整事件；详情与批准/驳回仍由既有
run_reader / workbench 状态机重新验权。该入口只在强制用户鉴权时启用。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Callable, Coroutine
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy import and_, or_, select

from ai_contract import RunState
from runtime.api import auth
from runtime.api.auth import Principal, approver_denial, current_principal
from runtime.state.db import Run, SessionLocal


class PrivateApprovalRoute(APIRoute):
    """对鉴权/参数错误也设置私有响应头，不仅覆盖成功的Response对象。"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def private_response(request: Request) -> Response:
            try:
                result = await original(request)
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store", "Vary": "Authorization"}
                raise
            except RequestValidationError as exc:
                result = await request_validation_exception_handler(request, exc)
            result.headers["Cache-Control"] = "no-store"
            result.headers["Vary"] = "Authorization"
            return result

        return private_response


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


class ApprovalInboxItem(BaseModel):
    """审批入口最小披露；不包含发起主体、输入、工具参数或可信度未证明的预演。"""

    run_id: str
    agent_id: str
    agent_version: str
    state: Literal["auth-required"]
    created_at: datetime
    pending_deadline: datetime | None = None
    preview_status: Literal["unavailable", "available", "not_supported"] = "unavailable"


class ApprovalInboxView(BaseModel):
    items: list[ApprovalInboxItem]
    next_cursor: str | None
    snapshot_guaranteed: Literal[False] = False


def _scope(principal: Principal) -> str:
    """游标绑定当前租户与人员主体；不是能力令牌，无法改变每次读取的授权范围。"""
    value = json.dumps([principal.tenant_id, principal.subject], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def _encode_cursor(created_at: datetime, run_id: str, principal: Principal) -> str:
    value = {"v": 1, "c": created_at.isoformat(), "r": run_id, "s": _scope(principal)}
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


def _decode_cursor(cursor: str, principal: Principal) -> tuple[datetime, str]:
    try:
        decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        value = json.loads(decoded)
        if not isinstance(value, dict) or set(value) != {"v", "c", "r", "s"} or value["v"] != 1 or value["s"] != _scope(principal):
            raise ValueError
        if not isinstance(value["c"], str) or not isinstance(value["r"], str) or not 0 < len(value["r"]) <= 40:
            raise ValueError
        created_at = datetime.fromisoformat(value["c"])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError
        return created_at, value["r"]
    except (ValueError, TypeError, KeyError, binascii.Error) as exc:
        raise HTTPException(422, "invalid approval inbox cursor") from exc


@router.get("/v1/approvals", response_model=ApprovalInboxView)
async def approval_inbox(
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(current_principal)],
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
) -> dict[str, Any]:
    """按当前资格逐次过滤后做键集分页；列表不是授权快照，详情与变更须再次校验。"""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization"
    if not auth.settings.auth_required:
        raise HTTPException(503, "approval inbox requires enforced user authentication")
    # 非自批由 SQL 范围约束；人员资格复用批准/驳回的同一规则，不新增虚构审批角色。
    if set(request.query_params) - {"limit", "cursor"}:
        raise HTTPException(422, "unknown approval inbox query parameter")
    if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise HTTPException(422, "duplicate approval inbox query parameter")
    reason = approver_denial(principal, "")
    if reason is not None:
        request.state.auth_error = reason
        raise HTTPException(403, reason)
    query = select(Run.run_id, Run.agent_id, Run.agent_version, Run.state, Run.created_at).where(
        Run.tenant_id == principal.tenant_id,
        Run.subject != principal.subject,
        Run.state == RunState.AUTH_REQUIRED.value,
        Run.agent_id != "f4-data-query",
        Run.model_alias.notin_(["synthetic-sales", "synthetic-analytics"]),
    )
    if cursor is not None:
        created_at, run_id = _decode_cursor(cursor, principal)
        query = query.where(or_(Run.created_at < created_at, and_(Run.created_at == created_at, Run.run_id < run_id)))
    query = query.order_by(Run.created_at.desc(), Run.run_id.desc()).limit(limit + 1)
    async with SessionLocal() as session:
        rows = list((await session.execute(query)).all())
    page = rows[:limit]
    from runtime.api.approval_evidence import inbox_metadata

    metadata = await inbox_metadata([row.run_id for row in page])
    return {
        "items": [
            {
                "run_id": row.run_id,
                "agent_id": row.agent_id,
                "agent_version": row.agent_version,
                "state": row.state,
                "created_at": row.created_at,
                # 900秒为批准后的授权TTL；现有待批接口没有截止/持久预演，不能据此推算。
                **metadata[row.run_id],
            }
            for row in page
        ],
        "next_cursor": _encode_cursor(page[-1].created_at, page[-1].run_id, principal) if len(rows) > limit else None,
        "snapshot_guaranteed": False,
    }
