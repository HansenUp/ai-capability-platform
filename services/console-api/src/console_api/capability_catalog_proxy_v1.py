"""Console → 能力网关：能力目录产品化转发（C批 C1，capability-catalog-three-agent-plan-20261112）。

四组转发，全部照既有 ``_gateway_proxy``（main.py）模式：用户令牌取 ``X-AI-User-Token``
（缺省 ``Authorization: Bearer``）放网关调用；管理操作由服务端 env
``CONSOLE_GATEWAY_ADMIN_TOKEN`` 注入 ``X-Gateway-Admin-Token``（gateway_client.admin=True），
令牌绝不透传前端、不写入日志/审计/错误体。网关零改动。

- ``/mcp/servers*``：登记（POST，探活+合规才激活）/列表/详情/版本（PUT）/激活/探活——TENANT_ADMIN
  写、ADMIN 读（网关侧 require_gateway_admin / require_admin_or_service 由管理令牌满足）；
- ``/capabilities``：目录读（GET 列表投影/GET {cid} 详情，用户令牌）与能力登记（POST，TENANT_ADMIN+管理令牌）；
- ``/agents/{agent_id}/capability-bindings[/{cid}]``：能力绑定（PUT=授权动作，TENANT_ADMIN+管理令牌）。
  刻意不用 ``/agents/{id}/bindings``——该路径已是节点路由绑定（main.py bind），避免双语义；
- ``POST /skills``：Skill 源包 multipart 上传（USER+用户令牌+管理令牌；网关服务端扫描→scanned）。

错误透传：网关业务拒绝恒为 ``{detail, code}``（errors.ErrorDetail，code 为小写稳定码），
本模块照 ``runtime_denials.relay`` 风格原样透传（本地支持网关小写码与 413），形状不可归因
fail-closed 502 UNAVAILABLE，不吞码、不编造。写动作记 Console 审计（含网关回执 status）。
"""
from __future__ import annotations

import re
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, Response, UploadFile

from . import db, gateway_client, runtime_denials
from .auth import Operator, Role, require

router = APIRouter(tags=["Capability catalog proxy"], route_class=runtime_denials.DenialRoute)

# 网关错误体：detail ≤512B、code 形如 name_conflict/tool_spec_violation（小写稳定码）。
_MAX_RESPONSE_BYTES = 1024 * 1024
_GATEWAY_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,63}")
_PASSTHROUGH = frozenset({400, 401, 403, 404, 409, 413, 422, 502, 503})
# 与网关 skills.MAX_UPLOAD 同值（本地预读封顶，网关仍是权威判定）。
MAX_PACKAGE_BYTES = 2 * 1024 * 1024


def _user_token(authorization: str | None, x_ai_user_token: str | None) -> str | None:
    if x_ai_user_token:
        return x_ai_user_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip() or None
    return None


def _relay_gateway_error(response: httpx.Response) -> runtime_denials.Denial:
    """网关拒绝 → ``{detail, code}`` 原样透传；不可归因 fail-closed 502（relay 风格）。"""
    status = response.status_code if response.status_code in _PASSTHROUGH else 502
    if len(response.content) > runtime_denials.MAX_BYTES:
        raise runtime_denials.unavailable("capability gateway response not attributable")
    try:
        body = response.json()
    except (ValueError, UnicodeDecodeError):
        raise runtime_denials.unavailable("capability gateway response not attributable") from None
    if type(body) is not dict:
        raise runtime_denials.unavailable("capability gateway response not attributable") from None
    detail, code = body.get("detail"), body.get("code")
    if (
        type(detail) is not str
        or not detail.strip()
        or len(detail) > runtime_denials.MAX_DETAIL
        or type(code) is not str
        or _GATEWAY_CODE.fullmatch(code) is None
    ):
        raise runtime_denials.unavailable("capability gateway response not attributable") from None
    return runtime_denials.Denial(status, detail, code)


async def _forward(
    method: str,
    path: str,
    op: Operator,
    token: str | None = None,
    *,
    json: Any = None,
    params: dict[str, Any] | None = None,
    files: Any = None,
    admin: bool = False,
    audit: tuple[str, str] | None = None,
    expect_json: bool = True,
    operator: str | None = None,
) -> Any:
    """转发一次网关调用：错误 {detail, code} 透传（DenialRoute 渲染），成功回 JSON 体。"""
    try:
        response = await gateway_client.request(
            method, path, user_token=token, json=json, params=params, files=files, admin=admin, operator=operator
        )
    except gateway_client.GatewayError as exc:
        raise runtime_denials.unavailable(str(exc)) from None
    if response.status_code >= 400:
        raise _relay_gateway_error(response)
    if len(response.content) > _MAX_RESPONSE_BYTES:
        raise runtime_denials.unavailable("capability gateway response exceeds bound")
    if audit is not None:
        async with db.SessionLocal() as session:
            session.add(db.Audit(actor=op.user, tenant_id=op.tenant, action=audit[0], object=audit[1], detail={"status": response.status_code}))
            await session.commit()
    if not expect_json or not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        raise runtime_denials.unavailable("capability gateway response invalid") from None


# ---- MCP server 登记/探活/激活（C-CAP-01 录入面）----


@router.post("/mcp/servers", status_code=201)
async def register_mcp_server(
    body: dict[str, Any],
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> Any:
    """登记连接器（网关探活+写规范校验通过才激活，否则保持 inactive）；登记动作留痕（提交人=操作者）。"""
    name = body.get("name") if isinstance(body, dict) else None
    return await _forward("POST", "/mcp/servers", op, json=body, admin=True, audit=("mcp.server.register", str(name)[:128]))


@router.get("/mcp/servers")
async def list_mcp_servers(op: Operator = Depends(require(Role.ADMIN))) -> Any:
    """连接器 active 版本列表（转发网关 GET /mcp/servers）。"""
    return await _forward("GET", "/mcp/servers", op, admin=True)


@router.get("/mcp/servers/{name}")
async def get_mcp_server(name: str, op: Operator = Depends(require(Role.ADMIN))) -> Any:
    """连接器全部版本与最近探活工具校验结果（转发网关 GET /mcp/servers/{name}）。"""
    return await _forward("GET", f"/mcp/servers/{name}", op, admin=True)


@router.put("/mcp/servers/{name}/versions/{version}")
async def put_mcp_version(name: str, version: str, body: dict[str, Any], op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """新增/更新 inactive 版本（不激活；active 版本不可改写 409）。"""
    return await _forward(
        "PUT", f"/mcp/servers/{name}/versions/{version}", op, json=body, admin=True, audit=("mcp.server.version", f"{name}@{version}"[:128])
    )


@router.post("/mcp/servers/{name}/versions/{version}/activate")
async def activate_mcp_version(name: str, version: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """探活+合规校验通过后激活（不可达/不合规 409，保持 inactive）。"""
    return await _forward(
        "POST", f"/mcp/servers/{name}/versions/{version}/activate", op, admin=True, audit=("mcp.server.activate", f"{name}@{version}"[:128])
    )


@router.post("/mcp/servers/{name}/probe")
async def probe_mcp_server(name: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """立即探活 active 版本（healthz+manifest+逐工具校验，结果回显）。"""
    return await _forward("POST", f"/mcp/servers/{name}/probe", op, admin=True, audit=("mcp.server.probe", name[:128]))


# ---- 能力目录读/登记（C-CAP-01 工具声明 + C-CAP-04 目录管理数据面）----


@router.get("/capabilities")
async def gateway_capabilities(
    request: Request,
    subject: str = Query(min_length=1, max_length=128),
    agent: str = Query(min_length=1, max_length=64),
    names: str | None = Query(default=None, max_length=1024),
    op: Operator = Depends(require(Role.ADMIN)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """第一级发现投影（binding(core) ∩ names ∩ published ∩ 租户；转发网关 GET /capabilities）。

    只接受 subject/agent/names 三个查询参数；数据分级与目录语义以网关为单一真相。
    """
    if set(request.query_params) - {"subject", "agent", "names"} or any(
        len(request.query_params.getlist(k)) != 1 for k in request.query_params
    ):
        raise HTTPException(400, "capability catalog query overrides are not accepted")
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "user token required", headers={"WWW-Authenticate": "Bearer"})
    params = {k: v for k, v in (("subject", subject), ("agent", agent), ("names", names)) if v}
    return await _forward("GET", "/capabilities", op, token, params=params)


@router.get("/capabilities/{cid}")
async def gateway_capability_detail(
    cid: str,
    op: Operator = Depends(require(Role.ADMIN)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """能力详情（转发网关 GET /capabilities/{cid}；跨租户与不存在同为 404，网关判定）。"""
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "user token required", headers={"WWW-Authenticate": "Bearer"})
    return await _forward("GET", f"/capabilities/{cid}", op, token)


@router.post("/capabilities", status_code=201)
async def upsert_capability(body: dict[str, Any], op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """登记/更新能力（网关按连接器 manifest 校验写规范；同租户重名 409 name_conflict）。"""
    name = body.get("name") if isinstance(body, dict) else None
    return await _forward("POST", "/capabilities", op, json=body, admin=True, audit=("capability.upsert", str(name)[:128]))


# ---- 能力绑定（section48：PUT=授权动作；ADMIN 面）----
# 路径刻意用 capability-bindings：/agents/{id}/bindings 已是节点路由绑定（main.py），
# 两条语义不得混用。网关侧仍是 /agents/{id}/bindings/{cid}。


@router.get("/agents/{agent_id}/capability-bindings")
async def list_capability_bindings(agent_id: str, op: Operator = Depends(require(Role.TENANT_ADMIN))) -> Any:
    """Agent 的能力绑定列表（转发网关 GET /agents/{agent_id}/bindings）。"""
    return await _forward("GET", f"/agents/{agent_id}/bindings", op, admin=True)


@router.put("/agents/{agent_id}/capability-bindings/{cid}")
async def put_capability_binding(
    agent_id: str,
    cid: str,
    kind: str = Query(default="core", pattern="^(core|discoverable)$"),
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> Any:
    """绑定能力到 Agent（core=第一级预载候选；显式授权动作，ADMIN+管理令牌+审计）。"""
    return await _forward(
        "PUT",
        f"/agents/{agent_id}/bindings/{cid}",
        op,
        params={"kind": kind},
        admin=True,
        audit=("capability.binding.put", f"{agent_id}:{cid}"[:128]),
    )


@router.delete("/agents/{agent_id}/capability-bindings/{cid}", status_code=204)
async def delete_capability_binding(
    agent_id: str,
    cid: str,
    kind: str = Query(default="core", pattern="^(core|discoverable)$"),
    op: Operator = Depends(require(Role.TENANT_ADMIN)),
) -> Response:
    """解绑能力（撤授权动作；残留 core 绑定不得使已下架能力回到发现/执行面——网关 published 过滤是权威）。"""
    await _forward(
        "DELETE",
        f"/agents/{agent_id}/bindings/{cid}",
        op,
        params={"kind": kind},
        admin=True,
        audit=("capability.binding.delete", f"{agent_id}:{cid}"[:128]),
        expect_json=False,
    )
    return Response(status_code=204)


# ---- Skill 源包上传（C-CAP-02 录入面；S9 状态机复用）----


@router.post("/skills", status_code=201)
async def submit_skill_package(
    package: UploadFile = File(...),
    op: Operator = Depends(require(Role.USER)),
    authorization: str | None = Header(default=None),
    x_ai_user_token: str | None = Header(default=None),
) -> Any:
    """上传 Skill 源包（multipart）→ 网关 POST /skills（服务端扫描→scanned；重版本 409、自批禁令在网关）。

    提交人身份取用户令牌（网关 submitted_by）；Console 侧本地预读封顶 2 MiB（超限 413
    package_too_large，与网关同码），令牌与包内容不落日志。
    """
    token = _user_token(authorization, x_ai_user_token)
    if not token:
        raise HTTPException(401, "submitter user token required", headers={"WWW-Authenticate": "Bearer"})
    data = await package.read(MAX_PACKAGE_BYTES + 1)
    if len(data) > MAX_PACKAGE_BYTES:
        raise runtime_denials.Denial(413, f"package exceeds {MAX_PACKAGE_BYTES} bytes", "package_too_large")
    files = {"package": (package.filename or "package.tgz", data, package.content_type or "application/gzip")}
    result = await _forward("POST", "/skills", op, token, files=files, admin=True)
    label = f"{result.get('name')}@{result.get('version')}" if isinstance(result, dict) else ""
    async with db.SessionLocal() as session:
        session.add(db.Audit(actor=op.user, tenant_id=op.tenant, action="skill.submit", object=str(label)[:128], detail={"package": (package.filename or "")[:128]}))
        await session.commit()
    return result
