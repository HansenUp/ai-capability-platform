"""SQLite current ownership and Runtime fresh admission boundaries; native0.

Console reads its current saved target, forwards the exact frozen payload with
the current user token, strictly validates the Runtime admission reply, and
binds the receipt to the current revision. Runtime rejections (reason codes)
pass through; hostile replies and target drift are 502/409, never admission.
"""

import re
from copy import deepcopy

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from starlette.requests import Request as StarletteRequest
from test_builder_confirmation_observation_v1 import ledger  # noqa: F401

from console_api import builder_execution_preflight_v1 as preflight
from console_api import capability_catalog as catalog
from console_api import db
from console_api import gateway_client
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest

HEADERS = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "test", "X-AI-User-Token": "synthetic-current-jwt"}
OP = Operator("alice", "test", Role.ADMIN)


@pytest.fixture
async def boundary(ledger, monkeypatch):  # noqa: F811
    monkeypatch.setattr(db, "SessionLocal", ledger.factory)
    monkeypatch.setattr(catalog.runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:9")
    state = {
        "calls": [],
        "identity_status": 200,
        "runtime_status": 200,
        "runtime_detail": None,
        "runtime_code": None,
        "runtime_raw": None,
        "mutation": None,
        "reply_patch": {},
        "reply_drop": (),
        "admission_calls": 0,
        # C批C2：网关目录派生通道（Console 与 Runtime 同源 GET /capabilities）。
        "catalog_names": None,
        "catalog_status": 200,
        "catalog_unreachable": False,
        "catalog_calls": 0,
    }

    def _catalog_specs(params):
        names = params.get("names", "").split(",")
        if state["catalog_names"] is not None:
            names = [n for n in names if n in state["catalog_names"]]
        return [
            {
                "name": name,
                "description": "read-only synthetic",
                "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}},
                "capability_id": "cap." + name,
                "risk_level": "read",
                "data_class": "public",
                "tenant": "test",
                "system": "synthetic",
            }
            for name in names
            if name
        ]

    async def gateway_upstream(request):
        state["catalog_calls"] += 1
        assert request.headers.get("Authorization") == "Bearer synthetic-current-jwt"
        if state["catalog_unreachable"]:
            raise httpx.ConnectError("controlled gateway unavailable")
        params = dict(request.url.params)
        if state["catalog_status"] != 200:
            return httpx.Response(state["catalog_status"], json={"detail": "controlled catalog rejection", "code": "forbidden"})
        return httpx.Response(
            200,
            json={
                "subject": params.get("subject", "human:alice"),
                "agent": params.get("agent", "target"),
                "tools": _catalog_specs(params),
                "limit": 20,
            },
        )

    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway_upstream))

    async def upstream(request):
        state["calls"].append((request.method, request.url.path, request.headers.get("Authorization")))
        assert request.headers.get("Authorization") == "Bearer synthetic-current-jwt"
        if request.url.path == "/v1/workbench/identity":
            return httpx.Response(
                state["identity_status"],
                json={
                    "protocol": "workbench-v1",
                    "scope_id": "a" * 64,
                    "subject": "human:alice",
                    "tenant_id": "test",
                    "auth_method": "user",
                    "actor": None,
                    "client_id": None,
                },
            )
        assert request.url.path == "/v1/builder/selected-admission" and request.method == "POST"
        import json

        body = json.loads(request.content)
        assert set(body) <= {"agent_id", "version", "payload", "expected_catalog_digest", "purpose"}
        state["outbound"] = deepcopy(body)
        state["admission_calls"] += 1
        if state["mutation"]:
            async with ledger.factory() as session:
                row = await session.scalar(select(db.AgentVersion))
                if state["mutation"] == "revision":
                    row.revision += 1
                elif state["mutation"] == "config":
                    row.config = {"tools": ["ticket.get"]}
                elif state["mutation"] == "unassigned":
                    from sqlalchemy import delete

                    await session.execute(delete(db.UserAgent))
                await session.commit()
        if state["runtime_raw"] is not None:
            # 敌意/非 JSON 原始回执（真实 Runtime 线不会出现的形状）
            return httpx.Response(state["runtime_status"], content=state["runtime_raw"])
        if state["runtime_status"] != 200:
            # 真实 Runtime 拒绝线恒为 {detail, code}（AdmissionRoute/ai_contract.ErrorDetail）：
            # code 取显式值 > detail 的 "CODE: " 前缀 > HTTP_{status} 默认，与 runtime error_code 同口径。
            detail = state["runtime_detail"] or "controlled admission rejection"
            code = state["runtime_code"]
            if code is None:
                head = detail.split(":", 1)[0] if ":" in detail else ""
                code = head if re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", head) else f"HTTP_{state['runtime_status']}"
            return httpx.Response(state["runtime_status"], json={"detail": detail, "code": code})
        payload = body["payload"]
        cfg = payload["config"]
        mode = "inherit" if "tools" not in cfg else "selected" if cfg["tools"] else "none"
        names = cfg.get("tools", ["echo"])
        # C批C2：假 Runtime 与 Console 同源派生（同一 catalog_names 目录态），非静态白名单。
        gateway = [
            name
            for name in names
            if name != "echo" and (state["catalog_names"] is None or name in state["catalog_names"])
        ]
        value = {
            "protocol": preflight.ADMISSION_PROTOCOL,
            "agent_id": "target",
            "version": "1",
            "tenant_id": "test",
            "subject": "human:alice",
            "config_digest": payload_digest(payload),
            "tool_mode": mode,
            "effective_tools": names,
            "admission": {
                "decision": "admitted",
                "reason_code": None,
                "tools": [{"name": name, "schema_digest": "d" * 64, "decision": "allow"} for name in gateway],
            },
            "catalog_digest": "c" * 64,
            "admitted_tools_source": "gateway_catalog" if gateway else "not_applicable",
            "executes_actions": bool(gateway),
            "quality_eligible": bool(gateway),
            "authorizes_actions": False,
            "snapshot_guaranteed": False,
            # C-SEL-15：与真实 Runtime 同口径——execution_kind 只按请求声明的 purpose
            # 映射（D1 修正：不按任一侧版本表推断），未声明目的才退回只读 admission_only。
            "execution_kind": preflight.ADMISSION_PURPOSES.get(body.get("purpose"), preflight.ADMISSION_EXECUTION_KIND),
            "dispatch_state": preflight.ADMISSION_DISPATCH_STATE,
            "continuation_available": False,
            "recovery_semantics": preflight.RECOVERY_SEMANTICS,
        }
        value.update(state["reply_patch"])
        for key in state["reply_drop"]:
            value.pop(key, None)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(catalog, "_runtime_transport", httpx.MockTransport(upstream))
    app = FastAPI()
    app.include_router(preflight.router)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic") as client:
        yield client, ledger, state
    gateway_client.set_transport_for_tests(None)


def _request(path="/agents/target/versions/1/selected-admission"):
    scope = {"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-current-jwt")], "query_string": b"", "path": path}
    return StarletteRequest(scope)


async def test_selected_admission_binds_current_revision_and_forwards_fresh_token(boundary):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        saved_revision = row.revision
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["admission"]["decision"] == "admitted" and value["executes_actions"] is True
    assert value["authorizes_actions"] is False and value["snapshot_guaranteed"] is False
    assert value["console_binding"] == {"revision": saved_revision, "status": "draft", "session_revision": None}
    assert response.headers["Cache-Control"] == "no-store"
    assert state["admission_calls"] == 1 and state["outbound"]["payload"]["config"] == {"tools": ["ticket.get"]}
    session_entry = await client.get("/builder/sessions/s/selected-admission", headers=HEADERS)
    assert session_entry.status_code == 200, session_entry.text
    assert session_entry.json()["console_binding"]["session_revision"] == 1


async def test_runtime_reason_code_rejections_pass_through_unchanged(boundary):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        saved_revision = row.revision
    for status, detail, code in (
        (403, "REVOKED: current tool authorization denied or requires separate approval", "REVOKED"),
        (409, "SCHEMA_STALE: tool schema changed; read current admission again", "SCHEMA_STALE"),
        (403, "UNSUPPORTED_TOOL: selected tools outside admitted local read-only scope: mail.send", "UNSUPPORTED_TOOL"),
    ):
        state.update(runtime_status=status, runtime_detail=detail)
        response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
        assert response.status_code == status, response.text
        body = response.json()
        # 透传体保留 code 且 detail 前缀完整（xreview-b2-frontend ①）
        assert body == {"detail": detail, "code": code}
        assert body["detail"].startswith(code + ": ")
    # 会话根路由同样保留 {detail, code}（最后一轮为 403 UNSUPPORTED_TOOL）
    session_entry = await client.get("/builder/sessions/s/selected-admission", headers=HEADERS)
    assert session_entry.status_code == 403
    assert session_entry.json() == {
        "detail": "UNSUPPORTED_TOOL: selected tools outside admitted local read-only scope: mail.send",
        "code": "UNSUPPORTED_TOOL",
    }
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        # Rejections are read-only: no further revision movement after the setup write.
        assert row.revision == saved_revision and row.config == {"tools": ["ticket.get"]}


async def test_runtime_502_reason_code_detail_is_not_replaced(boundary):
    """Runtime 502 UNAVAILABLE 拒绝：CODE 前缀与 code 原样透传，不再被通用文案替换。"""
    client, _, state = boundary
    state.update(runtime_status=502, runtime_detail="UNAVAILABLE: current tool catalog unreadable")
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502
    assert response.json() == {"detail": "UNAVAILABLE: current tool catalog unreadable", "code": "UNAVAILABLE"}
    assert response.headers["Cache-Control"] == "no-store"


async def test_hostile_or_unavailable_runtime_gets_explicit_unavailable_code(boundary):
    """Console 自身 502 敌意/不可用出口显式带 code=UNAVAILABLE，不透传模糊拒绝。"""
    client, _, state = boundary
    # 非 JSON 拒绝体（不可归因）：403 不透传，fail-closed 为 502 UNAVAILABLE
    state.update(runtime_status=403, runtime_raw=b"<html>broken gateway</html>")
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502
    assert response.json() == {"detail": "UNAVAILABLE: Runtime selected admission unavailable", "code": "UNAVAILABLE"}
    # JSON 拒绝体缺 code（真实 Runtime 线不会出现）：同样按敌意 502 处理
    state.update(runtime_status=403, runtime_raw=b'{"detail":"REVOKED: spoofed"}')
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502
    assert response.json() == {"detail": "UNAVAILABLE: Runtime selected admission unavailable", "code": "UNAVAILABLE"}
    # 200 但非 JSON 回执：502 UNAVAILABLE（invalid 变体）
    state.update(runtime_status=200, runtime_raw=b"not-json")
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502
    assert response.json() == {"detail": "UNAVAILABLE: Runtime selected admission invalid", "code": "UNAVAILABLE"}


@pytest.mark.parametrize(
    "field,value",
    [
        ("executes_actions", False),
        ("quality_eligible", False),
        ("authorizes_actions", True),
        ("tool_mode", "none"),
        ("config_digest", "e" * 64),
        ("subject", "human:bob"),
    ],
)
async def test_hostile_runtime_reply_cannot_invert_admission(boundary, field, value):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        saved_revision = row.revision
    state["reply_patch"][field] = value
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502, response.text
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == saved_revision


@pytest.mark.parametrize("mutation,status", [("revision", 409), ("config", 409), ("unassigned", 403)])
async def test_await_drift_and_assignment_revocation_reject_stale_admission(boundary, mutation, status):
    client, _, state = boundary
    state["mutation"] = mutation
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"


async def test_query_scope_and_identity_are_not_overrides(boundary):
    client, _, state = boundary
    response = await client.get("/agents/target/versions/1/selected-admission?expected_catalog_digest=" + "c" * 64, headers=HEADERS)
    assert response.status_code == 200 and state["outbound"]["expected_catalog_digest"] == "c" * 64
    stale = await client.get("/agents/target/versions/1/selected-admission?expected_catalog_digest=" + "d" * 64, headers=HEADERS)
    assert stale.status_code == 409
    assert (await client.get("/agents/target/versions/1/selected-admission?tenant_id=other", headers=HEADERS)).status_code == 400
    state["identity_status"] = 401
    assert (await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)).status_code == 401


async def test_publish_gate_helper_skips_unscoped_versions_and_enforces_selected(boundary):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": []}
        await session.commit()
    assert await preflight.assert_publish_fresh("target", "1", _request(), OP) is None
    assert state["admission_calls"] == 0
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        saved_revision = row.revision
    receipt = await preflight.assert_publish_fresh("target", "1", _request(), OP)
    assert receipt["admission"]["decision"] == "admitted" and receipt["console_binding"]["revision"] == saved_revision
    state.update(runtime_status=403, runtime_detail="REVOKED: current tool authorization denied or requires separate approval")
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        await preflight.assert_publish_fresh("target", "1", _request(), OP)
    assert error.value.status_code == 403 and str(error.value.detail).startswith("REVOKED: ")
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == saved_revision and row.status == "draft"


async def test_none_mode_is_admitted_without_action_eligibility(boundary):
    client, _, _ = boundary
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["tool_mode"] == "none" and value["effective_tools"] == []
    assert value["executes_actions"] is False and value["quality_eligible"] is False
    assert value["admission"]["tools"] == []


# ---- C-SEL-15：回执三字段透传＋严格校验（缺失/矛盾/伪造一律不采纳） ----


async def test_receipt_dispatch_fields_are_passed_through_unchanged(boundary):
    client, stored, _ = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.status = "published"
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        revision = row.revision
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    # 派生自本 Console 持久化版本状态：published → formal_run；准入未派发 → none。
    assert value["execution_kind"] == "formal_run"
    assert value["dispatch_state"] == "none"
    assert value["continuation_available"] is False
    assert value["recovery_semantics"] == "readonly_recovery"
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == revision and row.status == "published"


@pytest.mark.parametrize(
    "patch",
    [
        {"execution_kind": "formal_run"},  # 伪造种类（真实持久化为 draft）
        {"execution_kind": "regression_child"},
        {"execution_kind": "not-a-kind"},
        {"dispatch_state": "committed"},  # 准入回执不可能已派发
        {"dispatch_state": "unknown"},
        {"continuation_available": True},  # 无租约却声称可续跑
        {"recovery_semantics": "lease_resume"},
    ],
)
async def test_forged_or_contradictory_dispatch_fields_are_never_adopted(boundary, patch):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
        revision = row.revision
    state["reply_patch"].update(patch)
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502, response.text
    assert response.json() == {
        "detail": "UNAVAILABLE: Runtime selected admission dispatch semantics invalid",
        "code": "UNAVAILABLE",
    }
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        assert row.revision == revision


@pytest.mark.parametrize(
    "dropped",
    ["execution_kind", "dispatch_state", "continuation_available", "recovery_semantics"],
)
async def test_missing_dispatch_field_is_rejected_not_defaulted(boundary, dropped):
    client, _, state = boundary
    state["reply_drop"] = (dropped,)
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 502, response.text
    assert response.json()["code"] == "UNAVAILABLE"


# ---- D1（2026-11-11）：purpose 显式声明，回执种类只按所声明目的校验 ----
# Console 不再用本侧版本表推断 Runtime 应当回执什么；两侧共用同一 purpose→种类映射。


async def test_declared_purpose_follows_request_context_and_is_sent_outbound(boundary):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
    draft = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert draft.status_code == 200, draft.text
    assert draft.json()["execution_kind"] == "draft_debug_run" and state["outbound"]["purpose"] == "draft_run"
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.status = "published"
        await session.commit()
    formal = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert formal.status_code == 200, formal.text
    assert formal.json()["execution_kind"] == "formal_run" and state["outbound"]["purpose"] == "formal_run"
    # 发布闸门目的与版本当前状态无关：首次（从未推送的）draft 预发布同样声明 publish_gate。
    gate = await preflight.assert_publish_fresh("target", "1", _request(), OP)
    assert state["outbound"]["purpose"] == "publish_gate" and gate["execution_kind"] == "formal_run"


async def test_regression_child_purpose_is_declared_and_echoed(boundary):
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
    receipt = await preflight.inspect_admission("target", "1", _request(), OP, purpose="regression_child")
    assert receipt["execution_kind"] == "regression_child"
    assert state["outbound"]["purpose"] == "regression_child"


async def test_unknown_purpose_is_rejected_before_any_runtime_call(boundary):
    client, _, state = boundary
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        await preflight.inspect_admission("target", "1", _request(), OP, purpose="not-a-purpose")
    assert error.value.status_code == 422
    assert state["admission_calls"] == 0


# ---- C批C2（capability-catalog）：Console 侧 admitted scope 同源 fresh 派生 ----


async def test_catalog_custom_tool_admission_expectation_is_derived_not_whitelisted(boundary):
    """目录内自建工具：Console 期望行按目录派生（非静态白名单），回执校验通过。"""
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["notes.fetch"]}
        await session.commit()
    state["catalog_names"] = {"notes.fetch"}
    response = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert [row["name"] for row in value["admission"]["tools"]] == ["notes.fetch"]
    assert value["executes_actions"] is True and value["quality_eligible"] is True
    assert state["catalog_calls"] >= 1 and state["admission_calls"] == 1


async def test_unreachable_catalog_falls_back_to_legacy_expectation(boundary):
    """派生通道不可达：期望面 fail-closed 回退既有白名单——ticket.* 照常对齐；
    白名单外自建工具即使 Runtime 回执带行也因期望不符按敌意 502 拒绝，绝不放行。"""
    client, stored, state = boundary
    state["catalog_unreachable"] = True
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["ticket.get"]}
        await session.commit()
    legacy = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["executes_actions"] is True
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["notes.fetch"]}
        await session.commit()
    hostile = await client.get("/agents/target/versions/1/selected-admission", headers=HEADERS)
    assert hostile.status_code == 502, hostile.text
    assert hostile.json() == {
        "detail": "UNAVAILABLE: Runtime selected admission eligibility invalid",
        "code": "UNAVAILABLE",
    }


async def test_publish_gate_now_covers_catalog_custom_tools(boundary):
    """发布闸门不再按静态白名单跳过：仅声明目录自建工具的版本也必须 fresh 准入。"""
    client, stored, state = boundary
    async with stored.factory() as session:
        row = await session.scalar(select(db.AgentVersion))
        row.config = {"tools": ["notes.fetch"]}
        await session.commit()
    assert preflight.publish_gate_required({"config": {"tools": ["notes.fetch"]}}) is True
    assert preflight.publish_gate_required({"config": {"tools": ["echo"]}}) is False
    state["catalog_names"] = {"notes.fetch"}
    receipt = await preflight.assert_publish_fresh("target", "1", _request(), OP)
    assert receipt["admission"]["decision"] == "admitted"
    assert state["admission_calls"] == 1
