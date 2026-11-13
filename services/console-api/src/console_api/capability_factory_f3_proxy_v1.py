"""Console → 能力网关：F3 转发（Schema 同步评审 / 调用测试台 / Skill 沙箱试跑）。

照 ``capability_catalog_proxy_v1`` 既有模式（用户令牌放网关调用；管理动作由服务端
``CONSOLE_GATEWAY_ADMIN_TOKEN`` 注入 ``X-Gateway-Admin-Token``；错误 ``{detail, code}`` 原样透传，
不可归因 fail-closed 502）。网关零改动。

- ``/mcp/servers/{name}/schema-sync``（POST 同步 / GET 历史）：TENANT_ADMIN 写、ADMIN 读；
- ``/mcp/servers/{name}/schema-sync/review``（POST 确认/拒绝）：TENANT_ADMIN + 管理令牌 + Console 审计；
  ``X-Operator`` 由服务端注入操作者标识（网关记 reviewed_by），前端不可伪造他人身份；
- ``/capabilities/{cid}/invoke-test``（POST 试跑）：ADMIN + 用户令牌（网关侧 PDP 与合规校验全生效）；
  ``/capabilities/{cid}/invoke-tests``（GET 审计）：ADMIN；
- ``/skills/{n}/versions/{v}/sandbox-run``（POST 试跑）：TENANT_ADMIN + 管理令牌 + 审计；
  ``/sandbox-runs``（GET 审计）：ADMIN。

测试台与沙箱都不是 Run：不创建 Run/RunEvent/ToolOperation，Console 侧也不写运行时表；
只写 Console 审计（``t_console_audit`` 的 action/object，detail 仅状态码）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException

from . import runtime_denials
from .auth import Operator, Role, require
from .capability_catalog_proxy_v1 import _forward, _user_token

router = APIRouter(tags=["Capability factory F3 proxy"], route_class=runtime_denials.DenialRoute)


# ---- MCP Schema 同步与评审（F3-MCP-01..03）----


@router.post("/mcp/servers/{name}/schema-sync")
async def start_schema_sync(name: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """手动同步：真实拉取 server 工具 Schema → pending 快照 + diff（探活失败/不合规 409，无半写）。"""
    return await _forward("POST", f"/mcp/servers/{name}/schema-sync", op, admin=True,
                          audit=("mcp.schema_sync", name[:128]))


@router.get("/mcp/servers/{name}/schema-sync")
async def list_schema_sync(name: str, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    """快照历史（含 pending：存在 pending 即为漂移待评审期）。"""
    return await _forward("GET", f"/mcp/servers/{name}/schema-sync", op, admin=True)


@router.post("/mcp/servers/{name}/schema-sync/review")
async def review_schema_sync(
    name: str,
    body: dict[str, Any],
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> Any:
    """评审 pending 快照：confirm→更新能力定义生效；reject→保持旧版。

    操作者标识由服务端以 ``X-Operator`` 注入（网关记 reviewed_by），不接受请求体自称。
    """
    decision = body.get("decision") if isinstance(body, dict) else None
    if decision not in ("confirm", "reject"):
        raise HTTPException(422, "decision must be confirm or reject")
    return await _forward(
        "POST", f"/mcp/servers/{name}/schema-sync/review", op, json=body, admin=True,
        operator=op.user, audit=("mcp.schema_review", f"{name}:{str(body.get('expected_sync_id'))[:64]}"[:128]),
    )


# ---- 调用测试台（F3-MCP-05/06）----


@router.post("/capabilities/{cid}/invoke-test")
async def invoke_test(
    cid: str,
    body: dict[str, Any],
    op: Operator = Depends(require(Role.ADMIN)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """真实调用一次能力（测试档）：需终端用户令牌（网关以用户身份判定 PDP）；写级须声明 dry_run。

    试跑不产生业务写、不创建 Run/RunEvent/ToolOperation；每次试跑由网关写 append-only 审计。
    """
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "user token required", headers={"WWW-Authenticate": "Bearer"})
    return await _forward("POST", f"/capabilities/{cid}/invoke-test", op, token, json=body,
                          operator=op.user, audit=("capability.invoke_test", cid[:128]))


@router.get("/capabilities/{cid}/invoke-tests")
async def list_invoke_tests(cid: str, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    """某能力的试跑审计（最新在前）。"""
    return await _forward("GET", f"/capabilities/{cid}/invoke-tests", op, admin=True)


# ---- Skill 沙箱试跑（F3-SKL-01/02）----


@router.post("/skills/{name}/versions/{version}/sandbox-run")
async def sandbox_run(
    name: str,
    version: str,
    body: dict[str, Any],
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> Any:
    """沙箱试跑：有 scripts/ 则隔离真实执行，无则如实不可执行；S9 状态机零改动。"""
    return await _forward(
        "POST", f"/skills/{name}/versions/{version}/sandbox-run", op, json=body, admin=True,
        operator=op.user, audit=("skill.sandbox_run", f"{name}@{version}"[:128]),
    )


@router.get("/skills/{name}/versions/{version}/sandbox-runs")
async def list_sandbox_runs(name: str, version: str, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    """沙箱试跑审计（最新在前；只读、append-only）。"""
    return await _forward("GET", f"/skills/{name}/versions/{version}/sandbox-runs", op, admin=True)
