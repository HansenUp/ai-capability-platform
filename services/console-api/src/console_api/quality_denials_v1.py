"""质量回归准入拒绝留痕（Console 转发）。

冻结判据 C-SEL-12 补偿项 R3 要求"两条拒绝路径均有不可省略的持久化拒绝留痕"，
R2 要求该留痕在页面可见。Runtime 侧写入 `t_audit`（`quality.regression.admission_denied`）
并提供只读端点 `GET /v1/quality/regressions/admission-denials`；Console 的 `/audit`
读的是另一库 `t_console_audit`，因此本模块只做**只读转发**，让产品页面能读到
Runtime 权威留痕（含零行 start 级拒绝 —— 那种拒绝没有 regression 行可读）。

边界：绝不代写、绝不缓存、绝不改写 Runtime 返回内容。
"""

from __future__ import annotations

import re
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from . import capability_catalog as capabilities
from .auth import Operator, Role, require

router = APIRouter(prefix="/quality", tags=["Quality admission denials"])

DENIAL_PROTOCOL = "quality-admission-denied-v1"
DENIAL_ACTION = "quality.regression.admission_denied"

AGENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}")


@router.get("/regressions/admission-denials")
async def admission_denials(
    request: Request,
    agent_id: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    """只读转发 Runtime 的准入拒绝留痕（owner 本人视角）。

    任何转发失败、形状不可归因或超限一律 502 `UNAVAILABLE`，**不返回空列表冒充
    "没有拒绝"** —— 空结果与读取失败必须可区分。
    """
    if agent_id is not None and AGENT_ID.fullmatch(agent_id) is None:
        raise HTTPException(422, "agent_id is invalid")
    token = capabilities._token(request)
    await capabilities._identity(token, op)
    params = {"limit": str(limit)}
    if agent_id is not None:
        params["agent_id"] = agent_id
    try:
        async with httpx.AsyncClient(
            timeout=20, transport=capabilities._runtime_transport, follow_redirects=False
        ) as client:
            response = await client.get(
                capabilities._runtime_base() + "/v1/quality/regressions/admission-denials",
                headers={"Authorization": "Bearer " + token},
                params=params,
            )
    except httpx.HTTPError:
        raise HTTPException(502, "UNAVAILABLE: Runtime admission denial trail unavailable") from None
    if response.status_code != 200 or len(response.content) > 262144:
        raise HTTPException(502, "UNAVAILABLE: Runtime admission denial trail unavailable")
    try:
        value = response.json()
    except ValueError:
        raise HTTPException(502, "UNAVAILABLE: Runtime admission denial trail unreadable") from None
    if (
        type(value) is not dict
        or value.get("protocol") != DENIAL_PROTOCOL
        or value.get("action") != DENIAL_ACTION
        or type(value.get("items")) is not list
        or not all(type(item) is dict for item in value["items"])
    ):
        raise HTTPException(502, "UNAVAILABLE: Runtime admission denial trail invalid")
    return value
