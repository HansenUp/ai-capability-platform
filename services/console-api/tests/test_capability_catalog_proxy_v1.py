"""C批C1 Console 能力目录转发（capability_catalog_proxy_v1）：

真实 SQLite（审计行）+ 网关 stub（gateway_client transport 注入）：登记→探活→激活→
能力列表→绑定全链 200/201 语义与 4xx {detail, code} 原样透传；管理令牌仅由服务端 env
注入、绝不出现在响应/审计；无用户令牌 401/403 不泄露；multipart 上传与本地封顶。
网关零改动（stub 即网关契约）。
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from console_api import capability_catalog_proxy_v1 as proxy
from console_api import db, gateway_client

ADMIN_HEADERS = {"X-Console-User": "alice", "X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "test"}
USER_HEADERS = {"X-Console-User": "bob", "X-Console-Role": "USER", "X-Console-Tenant": "test"}
ADMIN_TOKEN_VALUE = "synthetic-admin-token-see-if-this-leaks"


@pytest.fixture
async def boundary(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=[db.Audit.__table__]))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", factory)
    monkeypatch.setenv("CONSOLE_GATEWAY_ADMIN_TOKEN", ADMIN_TOKEN_VALUE)
    state = {
        "calls": [],
        "status": 200,
        "body": None,
        "raw": None,
        "seen_admin_token": [],
        "seen_user_token": [],
        "seen_files": [],
    }

    async def gateway(request: httpx.Request) -> httpx.Response:
        state["calls"].append((request.method, request.url.path, dict(request.url.params)))
        state["seen_admin_token"].append(request.headers.get("X-Gateway-Admin-Token"))
        state["seen_user_token"].append(request.headers.get("X-AI-User-Token") or request.headers.get("Authorization"))
        if request.headers.get("content-type", "").startswith("multipart/"):
            # 只记录包体大小与类型（网关侧解包/扫描契约由真实 skills.py 测试覆盖）。
            state["seen_files"].append((len(request.content), request.headers.get("content-type", "")))
        if state["raw"] is not None:
            return httpx.Response(state["status"], content=state["raw"])
        if state["status"] >= 400:
            return httpx.Response(state["status"], json=state["body"] or {"detail": "controlled", "code": "error"})
        return httpx.Response(state["status"], json=state["body"] if state["body"] is not None else {"ok": True})

    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway))
    app = FastAPI()
    app.include_router(proxy.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        yield client, state, factory
    gateway_client.set_transport_for_tests(None)
    await engine.dispose()


async def test_register_probe_activate_catalog_and_binding_forward_chain(boundary):
    """登记→详情→激活→能力列表→绑定：全链真实转发（方法/路径/参数/管理令牌注入）+ 审计留痕。"""
    client, state, factory = boundary
    state["body"] = {"name": "local-mcp", "version": "1", "status": "active"}
    registered = await client.post("/mcp/servers", headers=ADMIN_HEADERS, json={"name": "local-mcp", "endpoint": "http://127.0.0.1:9318", "protocol": "streamable-http"})
    assert registered.status_code == 201 and registered.json()["name"] == "local-mcp"

    state["body"] = [{"name": "local-mcp", "status": "active"}]
    listed = await client.get("/mcp/servers", headers=ADMIN_HEADERS)
    assert listed.status_code == 200

    state["body"] = [{"name": "local-mcp", "version": "1", "health": "up", "tools": []}]
    detail = await client.get("/mcp/servers/local-mcp", headers=ADMIN_HEADERS)
    assert detail.status_code == 200

    state["body"] = {"name": "local-mcp", "version": "1", "status": "active", "health": "up"}
    activated = await client.post("/mcp/servers/local-mcp/versions/1/activate", headers=ADMIN_HEADERS)
    probed = await client.post("/mcp/servers/local-mcp/probe", headers=ADMIN_HEADERS)
    assert activated.status_code == 200 and probed.status_code == 200

    token = {"X-AI-User-Token": "synthetic-user-jwt"}
    state["body"] = {"subject": "human:alice", "agent": "target", "tools": [], "limit": 20}
    caps = await client.get("/capabilities", headers=ADMIN_HEADERS | token, params={"subject": "human:alice", "agent": "target"})
    assert caps.status_code == 200

    state["body"] = {"agent_id": "target", "capability_id": "cap.notes.fetch", "kind": "core"}
    bound = await client.put("/agents/target/capability-bindings/cap.notes.fetch", headers=ADMIN_HEADERS)
    assert bound.status_code == 200

    state["status"], state["body"] = 204, None
    deleted = await client.delete("/agents/target/capability-bindings/cap.notes.fetch", headers=ADMIN_HEADERS)
    assert deleted.status_code == 204

    assert state["calls"] == [
        ("POST", "/mcp/servers", {}),
        ("GET", "/mcp/servers", {}),
        ("GET", "/mcp/servers/local-mcp", {}),
        ("POST", "/mcp/servers/local-mcp/versions/1/activate", {}),
        ("POST", "/mcp/servers/local-mcp/probe", {}),
        ("GET", "/capabilities", {"subject": "human:alice", "agent": "target"}),
        ("PUT", "/agents/target/bindings/cap.notes.fetch", {"kind": "core"}),
        ("DELETE", "/agents/target/bindings/cap.notes.fetch", {"kind": "core"}),
    ]
    # 管理令牌全部由服务端 env 注入；能力发现读只带用户令牌、不带管理令牌。
    assert state["seen_admin_token"] == [ADMIN_TOKEN_VALUE] * 5 + [None] + [ADMIN_TOKEN_VALUE] * 2
    assert state["seen_user_token"][5] == "Bearer synthetic-user-jwt"
    # 写动作留痕（提交人=操作者），且任何审计行不含管理令牌。
    async with factory() as session:
        rows = {r.action for r in (await session.scalars(select(db.Audit))).all()}
    assert {"mcp.server.register", "mcp.server.activate", "mcp.server.probe", "capability.binding.put", "capability.binding.delete"} <= rows


async def test_gateway_rejections_relay_detail_and_code_verbatim(boundary):
    """网关 {detail, code}（小写稳定码）原样透传：409 name_conflict / 404 / 413 不吞码。"""
    client, state, _ = boundary
    state["status"], state["body"] = 409, {"detail": "connector 'x' exists", "code": "name_conflict"}
    rejected = await client.post("/mcp/servers", headers=ADMIN_HEADERS, json={"name": "x", "endpoint": "http://127.0.0.1:1"})
    assert rejected.status_code == 409
    assert rejected.json() == {"detail": "connector 'x' exists", "code": "name_conflict"}
    assert rejected.headers["Cache-Control"] == "no-store"

    state["status"], state["body"] = 404, {"detail": "unknown capability", "code": "unknown_capability"}
    missing = await client.put("/agents/a/capability-bindings/cap.gone", headers=ADMIN_HEADERS)
    assert missing.status_code == 404 and missing.json()["code"] == "unknown_capability"

    state["status"], state["body"] = 403, {"detail": "gateway admin token required", "code": "admin_token_required"}
    denied = await client.post("/capabilities", headers=ADMIN_HEADERS, json={"id": "cap.x", "name": "x", "description": "d"})
    assert denied.status_code == 403 and denied.json()["code"] == "admin_token_required"
    assert ADMIN_TOKEN_VALUE not in denied.text


async def test_missing_user_token_is_rejected_without_leaking(boundary):
    client, state, _ = boundary
    submit = await client.post("/skills", headers=USER_HEADERS, files={"package": ("p.tgz", b"bytes", "application/gzip")})
    assert submit.status_code == 401
    caps = await client.get("/capabilities", headers=ADMIN_HEADERS, params={"subject": "human:alice", "agent": "target"})
    assert caps.status_code == 401
    assert state["calls"] == []


async def test_role_gates_on_writes(boundary):
    client, _, _ = boundary
    denied = await client.put("/agents/a/capability-bindings/cap.x", headers=USER_HEADERS)
    assert denied.status_code == 403 and "requires TENANT_ADMIN" in denied.text
    denied_register = await client.post("/mcp/servers", headers=USER_HEADERS, json={"name": "x", "endpoint": "http://127.0.0.1:1"})
    assert denied_register.status_code == 403


async def test_unattributable_or_unreachable_gateway_fails_closed(boundary):
    client, state, _ = boundary
    state["status"], state["raw"] = 500, b"<html>broken</html>"
    broken = await client.get("/mcp/servers", headers=ADMIN_HEADERS)
    assert broken.status_code == 502
    assert broken.json() == {"detail": "UNAVAILABLE: capability gateway response not attributable", "code": "UNAVAILABLE"}

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("controlled unreachable")

    gateway_client.set_transport_for_tests(httpx.MockTransport(unreachable))
    down = await client.get("/mcp/servers", headers=ADMIN_HEADERS)
    assert down.status_code == 502
    assert down.json()["code"] == "UNAVAILABLE"


async def test_skill_package_upload_forwards_multipart_with_admin_and_user_token(boundary):
    client, state, factory = boundary
    state["body"] = {"name": "demo-skill", "version": "1", "status": "scanned"}
    token = {"X-AI-User-Token": "synthetic-submitter-jwt"}
    submitted = await client.post(
        "/skills", headers=USER_HEADERS | token, files={"package": ("demo-skill.tgz", b"synthetic-package-bytes", "application/gzip")}
    )
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["status"] == "scanned"
    assert state["calls"] == [("POST", "/skills", {})]
    assert state["seen_admin_token"] == [ADMIN_TOKEN_VALUE]
    assert state["seen_user_token"] == ["Bearer synthetic-submitter-jwt"]
    assert state["seen_files"] and state["seen_files"][0][0] > 0
    async with factory() as session:
        row = (await session.scalars(select(db.Audit))).first()
    assert row.action == "skill.submit" and "demo-skill@1" in row.object
    assert ADMIN_TOKEN_VALUE not in str(row.detail)


async def test_oversized_package_is_rejected_locally_without_gateway_call(boundary):
    client, state, _ = boundary
    big = b"x" * (proxy.MAX_PACKAGE_BYTES + 1)
    rejected = await client.post(
        "/skills", headers=USER_HEADERS | {"X-AI-User-Token": "t"}, files={"package": ("big.tgz", big, "application/gzip")}
    )
    assert rejected.status_code == 413
    assert rejected.json()["code"] == "package_too_large"
    assert state["calls"] == []


async def test_capability_catalog_query_scope_is_not_overridable(boundary):
    client, _, _ = boundary
    response = await client.get(
        "/capabilities",
        headers=ADMIN_HEADERS | {"X-AI-User-Token": "t"},
        params={"subject": "human:alice", "agent": "target", "tenant_id": "other"},
    )
    assert response.status_code == 400
