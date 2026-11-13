"""F3 Console 转发（capability_factory_f3_proxy_v1）：Schema 同步评审 / 调用测试台 / Skill 沙箱。

真实 SQLite 审计 + 网关 stub（gateway_client transport 注入）：路径/方法/参数正确转发、
管理令牌与 X-Operator 仅由服务端注入、错误 {detail, code} 原样透传、凭据不回显、
试跑类动作不写 Run 域表（Console 侧只写 t_console_audit）。
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from console_api import capability_factory_f3_proxy_v1 as f3
from console_api import db, gateway_client

TENANT_ADMIN = {"X-Console-User": "alice", "X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "test"}
ADMIN = {"X-Console-User": "ops", "X-Console-Role": "ADMIN", "X-Console-Tenant": "test"}
USER = {"X-Console-User": "bob", "X-Console-Role": "USER", "X-Console-Tenant": "test"}
ADMIN_TOKEN_VALUE = "synthetic-admin-token-see-if-this-leaks"
USER_TOKEN = "synthetic-user-token-see-if-this-leaks"


@pytest.fixture
async def boundary(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: db.Base.metadata.create_all(c, tables=[db.Audit.__table__]))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", factory)
    monkeypatch.setenv("CONSOLE_GATEWAY_ADMIN_TOKEN", ADMIN_TOKEN_VALUE)
    state: dict = {"calls": [], "status": 200, "body": None, "admin": [], "operator": [], "user": []}

    async def gateway(request: httpx.Request) -> httpx.Response:
        state["calls"].append((request.method, request.url.path, dict(request.url.params)))
        state["admin"].append(request.headers.get("X-Gateway-Admin-Token"))
        state["operator"].append(request.headers.get("X-Operator"))
        state["user"].append(request.headers.get("X-AI-User-Token") or request.headers.get("Authorization"))
        if state["status"] >= 400:
            return httpx.Response(state["status"], json=state["body"] or {"detail": "controlled", "code": "error"})
        return httpx.Response(state["status"], json=state["body"] if state["body"] is not None else {"ok": True})

    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway))
    app = FastAPI()
    app.include_router(f3.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        yield client, state, factory
    gateway_client.set_transport_for_tests(None)
    await engine.dispose()


async def test_schema_sync_and_review_forward(boundary):
    client, state, factory = boundary
    state["body"] = {"id": "s1", "status": "pending", "diff": {"added": [], "changed": [], "removed": []}}
    synced = await client.post("/mcp/servers/mcp-x/schema-sync", headers=TENANT_ADMIN)
    assert synced.status_code == 200 and synced.json()["status"] == "pending"
    assert state["calls"][-1] == ("POST", "/mcp/servers/mcp-x/schema-sync", {})
    assert state["admin"][-1] == ADMIN_TOKEN_VALUE  # 管理令牌仅服务端注入

    state["body"] = [{"id": "s1", "status": "pending"}]
    listed = await client.get("/mcp/servers/mcp-x/schema-sync", headers=ADMIN)
    assert listed.status_code == 200 and listed.json()[0]["id"] == "s1"

    state["body"] = {"sync": {"id": "s1", "status": "confirmed"}, "updated_capability_ids": ["cap.a"]}
    reviewed = await client.post(
        "/mcp/servers/mcp-x/schema-sync/review",
        headers=TENANT_ADMIN,
        json={"decision": "confirm", "expected_sync_id": "s1", "note": "ok"},
    )
    assert reviewed.status_code == 200 and reviewed.json()["sync"]["status"] == "confirmed"
    assert state["operator"][-1] == "alice"  # 服务端注入操作者，不接受前端自称
    # Console 审计：评审动作留痕
    async with factory() as s:
        actions = [a.action for a in (await s.execute(select(db.Audit))).scalars().all()]
    assert "mcp.schema_review" in actions

    # 决策值非法 → 422（不转发到网关：调用计数不增加）
    before = len(state["calls"])
    bad = await client.post("/mcp/servers/mcp-x/schema-sync/review", headers=TENANT_ADMIN, json={"decision": "maybe"})
    assert bad.status_code == 422 and len(state["calls"]) == before


async def test_invoke_test_requires_user_token_and_forwards(boundary):
    client, state, factory = boundary
    state["body"] = {"ok": True, "test_invocation": True, "status_code": 200, "audit_id": "a1", "duration_ms": 3.1}
    no_token = await client.post("/capabilities/cap.a/invoke-test", headers=ADMIN, json={"arguments": {}})
    assert no_token.status_code == 401  # 无终端用户令牌 → 不转发

    ok = await client.post(
        "/capabilities/cap.a/invoke-test",
        headers=ADMIN | {"X-AI-User-Token": USER_TOKEN},
        json={"arguments": {"q": "x"}, "dry_run_declared": False},
    )
    assert ok.status_code == 200 and ok.json()["test_invocation"] is True
    assert state["calls"][-1] == ("POST", "/capabilities/cap.a/invoke-test", {})
    assert USER_TOKEN in (state["user"][-1] or "") and state["operator"][-1] == "ops"

    state["body"] = [{"id": "a1", "error_code": None}]
    audits = await client.get("/capabilities/cap.a/invoke-tests", headers=ADMIN)
    assert audits.status_code == 200 and audits.json()[0]["id"] == "a1"


async def test_sandbox_run_and_reject_passthrough(boundary):
    client, state, factory = boundary
    state["body"] = {"audit_id": "s9", "mode": "code", "executable": True, "exit_code": 0, "timed_out": False, "duration_ms": 12.0}
    ran = await client.post("/skills/demo/versions/1.0.0/sandbox-run", headers=TENANT_ADMIN, json={"sample_input": "hi"})
    assert ran.status_code == 200 and ran.json()["mode"] == "code"
    assert state["calls"][-1] == ("POST", "/skills/demo/versions/1.0.0/sandbox-run", {})
    assert state["operator"][-1] == "alice"

    # 网关拒绝原样透传（小写稳定码 + 人读 detail）
    state["status"], state["body"] = 409, {"detail": "demo@1.0.0 is listed; sandbox runs are for pre-review versions",
                                           "code": "sandbox_unavailable"}
    rejected = await client.post("/skills/demo/versions/1.0.0/sandbox-run", headers=TENANT_ADMIN, json={})
    assert rejected.status_code == 409 and rejected.json()["code"] == "sandbox_unavailable"

    # 不可归因形状 → fail-closed 502（不吞码、不编造）
    state["status"], state["body"] = 409, {"detail": "x", "code": "NOT A CODE"}
    broken = await client.post("/skills/demo/versions/1.0.0/sandbox-run", headers=TENANT_ADMIN, json={})
    assert broken.status_code == 502

    # 凭据不回显
    for r in (ran, rejected, broken):
        assert ADMIN_TOKEN_VALUE not in r.text and USER_TOKEN not in r.text


async def test_role_gates(boundary):
    client, state, _ = boundary
    assert (await client.post("/mcp/servers/mcp-x/schema-sync", headers=USER)).status_code == 403
    assert (await client.get("/mcp/servers/mcp-x/schema-sync", headers=USER)).status_code == 403
    assert (await client.post("/skills/demo/versions/1.0.0/sandbox-run", headers=ADMIN, json={})).status_code == 403
    assert state["calls"] == []  # 角色不足时不触达网关
