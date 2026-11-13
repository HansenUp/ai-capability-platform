"""Fresh selected-tool admission: real gateway reads, reason codes, no side effects.

The section48 observation API keeps its fixed-False semantics (covered by
test_builder_tool_compatibility_v1.py); everything here is the new admission
contract: fresh catalog+PDP double reads per call, stable rejection reason
codes, receipt bound to the exact payload digest, and draft Run creation
rejected before any state transition (attempt, revision, events, Run).
"""

from __future__ import annotations

import time
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, idp  # noqa: F401

from runtime.api import auth, draft_debug
from runtime.api import builder_selected_admission as admission_api
from runtime.api.auth import Principal
from runtime.execution import builder_tool_compatibility_v1 as compat
from runtime.execution import selected_admission_v1 as admission
from runtime.quality import common
from runtime.state import db

HEADERS_PATH = "/v1/builder/selected-admission"


@pytest.fixture
def boundary(idp, monkeypatch):  # noqa: F811
    body = {
        "agent_id": "not-registered-target",
        "version": "1",
        "payload": {
            "system_prompt": "public",
            "model_alias": "default-chat",
            "harness": "mock",
            "config": {"tools": ["ticket.get"]},
        },
    }
    state = {
        "calls": [],
        "catalog_calls": 0,
        "decision": "allow",
        "drift": False,
        "missing": False,
        "unavailable": False,
        # C批C2：目录可含自建工具（默认空集=只有请求的 names 全在目录时逐名返回）。
        "catalog_names": None,
    }

    async def gateway(method, path, *, user_token, **kwargs):
        state["calls"].append((method, path))
        if state["unavailable"]:
            raise httpx.ConnectError("controlled unavailable")
        if path == "/capabilities":
            state["catalog_calls"] += 1
            names = kwargs["params"]["names"].split(",")
            if state["catalog_names"] is not None:
                names = [n for n in names if n in state["catalog_names"]]
            specs = [
                {
                    "name": name,
                    "description": "read-only synthetic",
                    "input_schema": {
                        "type": "object",
                        "properties": {"id": {"type": "integer" if state["drift"] and state["catalog_calls"] == 2 else "string"}},
                    },
                    "capability_id": "cap." + name,
                    "risk_level": "read",
                    "data_class": "public",
                    "tenant": "test",
                    "system": "synthetic",
                }
                for name in names
            ]
            return httpx.Response(
                200, json={"subject": "human:alice", "agent": body["agent_id"], "tools": [] if state["missing"] else specs}
            )
        assert path == "/authz/check"
        assert kwargs["json"]["approved"] is False and kwargs["json"]["taint"] == []
        return httpx.Response(200, json={"decision": state["decision"], "reason": state.get("reason")})

    monkeypatch.setattr(compat.gateway_client, "request", gateway)
    app = FastAPI()
    app.include_router(admission_api.router)
    with TestClient(app) as client:
        yield client, body, state, {"Authorization": "Bearer " + idp.token({"sub": "alice", "tenant": "test"})}


def test_admitted_selected_receipt_binds_payload_and_current_catalog(boundary):
    client, body, state, headers = boundary
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["protocol"] == admission.PROTOCOL
    assert value["admission"] == {
        "decision": "admitted",
        "reason_code": None,
        "tools": [{"name": "ticket.get", "schema_digest": value["admission"]["tools"][0]["schema_digest"], "decision": "allow"}],
    }
    assert value["executes_actions"] is True and value["quality_eligible"] is True
    # Eligibility never claims per-call authorization or a frozen snapshot.
    assert value["authorizes_actions"] is False and value["snapshot_guaranteed"] is False
    assert value["config_digest"] == compat.digest(body["payload"])
    # C批C2：回执标注 admitted scope 来源（目录 fresh 派生，非静态白名单）。
    assert value["admitted_tools_source"] == "gateway_catalog"
    assert response.headers["Cache-Control"] == "no-store"
    # Fresh derivation + double read: 3 catalog reads + per-tool decisions ×2, on this call only.
    assert len(state["calls"]) == 5 and state["calls"].count(("GET", "/capabilities")) == 3
    assert "input_schema" not in response.text and "synthetic" not in response.text


@pytest.mark.parametrize(
    "change,expected,reason",
    [
        ("deny", 403, "REVOKED"),
        ("require_approval", 403, "REVOKED"),
        # C批C2：目录可读但不含该工具 → 准入面判定 UNSUPPORTED_TOOL（自本批由旧 UNAVAILABLE 迁移）。
        ("missing", 403, "UNSUPPORTED_TOOL"),
        ("unavailable", 502, "UNAVAILABLE"),
        ("policy_unavailable", 502, "UNAVAILABLE"),
        ("drift", 409, "SCHEMA_STALE"),
    ],
)
def test_rejections_carry_stable_reason_codes_and_never_fall_back(boundary, change, expected, reason):
    client, body, state, headers = boundary
    if change in {"missing", "drift", "unavailable"}:
        state[change] = True
    elif change == "policy_unavailable":
        state.update(decision="deny", reason="policy_unavailable")
    else:
        state["decision"] = change
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == expected, response.text
    assert response.json()["detail"].startswith(reason + ": ")
    if "code" in response.json():
        assert response.json()["code"] == reason


def test_unsupported_tool_is_rejected_right_after_the_fresh_derivation_read(boundary):
    """目录不含的声明工具：恰好一次目录派生读后即拒（无任何决策读），不猜、不放行。"""
    client, body, state, headers = boundary
    body["payload"]["config"]["tools"] = ["mail.send"]
    state["catalog_names"] = set()  # 目录可读但不含该工具（目录内自建工具见下方 C批C2 用例）
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 403, response.text
    assert response.json()["detail"].startswith("UNSUPPORTED_TOOL: ")
    assert state["calls"] == [("GET", "/capabilities")]


# ---- C批C2（capability-catalog）：admitted scope 从网关目录 fresh 派生 ----


def test_catalog_published_custom_tool_is_admitted(boundary):
    """目录内已发布自建工具（非首版白名单）可准入：五阶段前的 fresh 目录+PDP 双读照常覆盖。"""
    client, body, state, headers = boundary
    state["catalog_names"] = {"notes.fetch"}
    body["payload"]["config"]["tools"] = ["notes.fetch"]
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["admitted_tools_source"] == "gateway_catalog"
    assert value["effective_tools"] == ["notes.fetch"]
    assert value["executes_actions"] is True and value["quality_eligible"] is True
    assert [row["name"] for row in value["admission"]["tools"]] == ["notes.fetch"]
    assert state["calls"].count(("GET", "/capabilities")) == 3


def test_unreachable_catalog_falls_back_to_legacy_whitelist_annotated(boundary):
    """目录不可达：fail-closed 回退既有 {ticket.get, ticket.search} 基线——白名单内工具
    继续走既有校验面（不可达仍 502 UNAVAILABLE 拒绝，绝不放行），白名单外 UNSUPPORTED_TOOL。"""
    client, body, state, headers = boundary
    state["unavailable"] = True
    body["payload"]["config"]["tools"] = ["notes.fetch"]
    rejected = client.post(HEADERS_PATH, json=body, headers=headers)
    assert rejected.status_code == 403, rejected.text
    assert rejected.json()["detail"].startswith("UNSUPPORTED_TOOL: ")
    assert "legacy whitelist fallback" in rejected.json()["detail"]
    body["payload"]["config"]["tools"] = ["ticket.get"]
    unavailable = client.post(HEADERS_PATH, json=body, headers=headers)
    assert unavailable.status_code == 502, unavailable.text
    assert unavailable.json()["detail"].startswith("UNAVAILABLE: ")


def test_binding_removal_rejects_on_fresh_reread(boundary):
    """撤绑定/下架后：同一工具的下一次 fresh 准入按 UNSUPPORTED_TOOL 拒绝（无缓存通过）。"""
    client, body, state, headers = boundary
    assert client.post(HEADERS_PATH, json=body, headers=headers).status_code == 200
    # 目录撤下（binding 移除 / status 下架在网关侧同为 GET /capabilities 不再返回）：
    state["catalog_names"] = set()
    revoked = client.post(HEADERS_PATH, json=body, headers=headers)
    assert revoked.status_code == 403, revoked.text
    assert revoked.json()["detail"].startswith("UNSUPPORTED_TOOL: ")


@pytest.mark.parametrize("tools", [[], ["echo"]])
def test_none_and_local_echo_do_not_claim_action_eligibility(boundary, tools):
    client, body, state, headers = boundary
    body["payload"]["config"]["tools"] = tools
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["tool_mode"] == ("none" if not tools else "selected")
    assert value["executes_actions"] is False and value["quality_eligible"] is False
    assert value["admission"]["tools"] == []
    assert state["calls"] == []


def test_expected_catalog_digest_detects_stale_admission(boundary):
    client, body, _, headers = boundary
    fresh = client.post(HEADERS_PATH, json=body, headers=headers).json()
    body["expected_catalog_digest"] = fresh["catalog_digest"]
    assert client.post(HEADERS_PATH, json=body, headers=headers).status_code == 200
    body["expected_catalog_digest"] = "a" * 64
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 409 and response.json()["detail"].startswith("SCHEMA_STALE: ")


def test_invalid_token_is_rejected_before_any_gateway_read(boundary):
    client, body, state, _ = boundary
    assert client.post(HEADERS_PATH, json=body, headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert state["calls"] == []


# ---- 草稿调试 Run 创建路径接入：拒绝在 PREPARED→EXECUTING 之前，无副作用 ----


@pytest.fixture
def draft_env(client, monkeypatch):
    provider = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        replace(auth.settings, runtime_env="dev", auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(provider.transport())
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    secret = "local-admission-" + "x" * 40
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", secret)
    tenant = "adm-" + uuid4().hex[:10]
    token = provider.token({"sub": "alice", "tenant": tenant})
    state = {"calls": [], "catalog_calls": 0, "decision": "allow"}

    async def gateway(method, path, *, user_token, **kwargs):
        state["calls"].append((method, path))
        if path == "/capabilities":
            state["catalog_calls"] += 1
            params = kwargs.get("params") or {}
            names = params.get("names", "ticket.get").split(",")
            # Echo the caller binding (admission validates subject/agent strictly;
            # the assembler queries the same channel and needs a request-bound
            # response for raise_for_status).
            return httpx.Response(
                200,
                request=httpx.Request(method, "http://gw.test" + path),
                json={
                    "subject": params.get("subject", "human:alice"),
                    "agent": params.get("agent", "*"),
                    "tools": [
                        {
                            "name": name,
                            "description": "read-only synthetic",
                            "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}},
                            "capability_id": "cap." + name,
                            "risk_level": "read",
                            "data_class": "public",
                            "tenant": tenant,
                            "system": "synthetic",
                        }
                        for name in names
                    ],
                },
            )
        assert path == "/authz/check"
        return httpx.Response(200, json={"decision": state["decision"], "reason": None})

    monkeypatch.setattr(compat.gateway_client, "request", gateway)
    principal = Principal(subject="human:alice", tenant_id=tenant, auth_method="user", token=token)
    yield client, {"Authorization": "Bearer " + token}, principal, secret, tenant, state
    auth.set_transport_for_tests(None)


def _prepare_body(draft_env, tools):
    client, owner, principal, _, tenant, _ = draft_env
    snapshot = {
        "agent_id": "adm-draft-" + uuid4().hex[:12],
        "version": "1",
        "model_alias": "mock",
        "harness": "mock",
        "system_prompt": "Synthetic admission draft",
        "config": {"tools": tools, "data_class": "public"},
    }
    typed = draft_debug.PrepareBody(
        attempt_id=str(uuid4()),
        snapshot=draft_debug.Snapshot(**snapshot),
        text="Synthetic admission greeting",
        execution_mode="local_real",
        source_digest=common.digest({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}),
        console_receipt={"issued_at": int(time.time()), "signature": "0" * 64},
    )
    body = typed.model_dump()
    body["console_receipt"]["signature"] = draft_debug.console_signature(typed, principal, draft_env[3])
    return snapshot, body


def _execute(client, owner, principal, secret, row):
    issued = int(time.time())
    evidence = {
        "fingerprint": row["fingerprint"],
        "revision": row["revision"],
        "console_receipt": {
            "issued_at": issued,
            "signature": draft_debug.execution_signature(
                row["attempt_id"], row["fingerprint"], row["revision"], row["snapshot_digest"], issued, principal, secret
            ),
        },
    }
    return client.post("/v1/draft-debug/attempts/" + row["attempt_id"] + "/execute", headers=owner, json=evidence)


def test_admitted_draft_run_creates_real_run_with_fresh_admission(draft_env, monkeypatch):
    monkeypatch.setenv(admission.ENFORCEMENT_FLAG, "1")
    client, owner, principal, secret, _, state = draft_env
    snapshot, body = _prepare_body(draft_env, ["ticket.get"])
    registered = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert registered.status_code == 200, registered.text
    row = registered.json()
    assert row["status"] == "PREPARED"
    executed = _execute(client, owner, principal, secret, row)
    assert executed.status_code == 200, executed.text
    assert executed.json()["result"]["run_state"] == "completed"
    assert executed.json()["result"]["run_id"]

    async def check():
        async with db.SessionLocal() as session:
            runs = list((await session.scalars(select(db.Run).where(db.Run.agent_id == snapshot["agent_id"]))).all())
            assert len(runs) == 1

    client.portal.call(check)
    # Admission ran fresh at prepare, at the execute gate and inside the executor
    # (derivation + 2 catalog + 2 decision reads each); the extra catalog read is
    # the normal assembler discovery, which is not part of admission.
    assert state["catalog_calls"] == 10 and len(state["calls"]) == 16


def test_revoked_between_prepare_and_execute_rejects_without_side_effects(draft_env, monkeypatch):
    monkeypatch.setenv(admission.ENFORCEMENT_FLAG, "1")
    client, owner, principal, secret, _, state = draft_env
    snapshot, body = _prepare_body(draft_env, ["ticket.get"])
    registered = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert registered.status_code == 200, registered.text
    row = registered.json()
    prepared_revision = row["revision"]
    state["decision"] = "deny"
    rejected = _execute(client, owner, principal, secret, row)
    assert rejected.status_code == 403, rejected.text
    assert rejected.json()["detail"].startswith("REVOKED: ")
    # The route-level DebugRoute handler must not swallow the stable reason code:
    # the admission rejection reason (REVOKED) is passed through verbatim as `code`.
    assert rejected.json()["code"] == "REVOKED"
    # The attempt is exactly as it was: PREPARED, same revision, not acknowledged.
    after = client.get("/v1/draft-debug/attempts/" + row["attempt_id"], headers=owner).json()
    assert after["status"] == "PREPARED" and after["revision"] == prepared_revision and after["acknowledged"] is False

    async def check():
        async with db.SessionLocal() as session:
            assert list((await session.scalars(select(db.Run).where(db.Run.agent_id == snapshot["agent_id"]))).all()) == []
            events = list(
                (
                    await session.scalars(
                        select(db.DebugEvent).where(db.DebugEvent.debug_id == row["debug_id"]).order_by(db.DebugEvent.seq)
                    )
                ).all()
            )
            assert events == []

    client.portal.call(check)


def test_revoked_at_prepare_creates_no_attempt(draft_env, monkeypatch):
    monkeypatch.setenv(admission.ENFORCEMENT_FLAG, "1")
    client, owner, _, _, _, state = draft_env
    state["decision"] = "require_approval"
    _, body = _prepare_body(draft_env, ["ticket.get"])
    rejected = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert rejected.status_code == 403, rejected.text
    assert rejected.json()["detail"].startswith("REVOKED: ")


def test_enforcement_flag_off_keeps_legacy_draft_path(draft_env, monkeypatch):
    monkeypatch.delenv(admission.ENFORCEMENT_FLAG, raising=False)
    client, owner, principal, secret, _, state = draft_env
    _, body = _prepare_body(draft_env, ["ticket.get"])
    registered = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert registered.status_code == 200, registered.text
    executed = _execute(client, owner, principal, secret, registered.json())
    assert executed.status_code == 200, executed.text
    assert executed.json()["result"]["run_state"] == "completed"
    # No admission was consulted (no /authz/check, no double catalog read); the
    # single catalog read is the pre-existing assembler discovery, unchanged.
    assert state["calls"] == [("GET", "/capabilities")]


# ---- C-SEL-15：回执三字段＋unknown 恢复语义如实标注 ----


def _seed_version(client, status, agent_id, version="1"):
    async def seed():
        async with db.SessionLocal() as session:
            session.add(
                db.AgentVersion(
                    agent_id=agent_id,
                    version=version,
                    tenant_id="test",
                    status=status,
                    revision=1,
                    model_alias="default-chat",
                    harness="mock",
                    system_prompt="public",
                    config={"tools": ["ticket.get"]},
                )
            )
            await session.commit()

    client.portal.call(seed)


def _admit(client, body, headers, agent_id):
    # 就地改写 fixture 载荷：假网关按同一个 body 回显 agent 绑定。
    body["agent_id"] = agent_id
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_dispatch_receipt_fields_are_derived_from_persisted_version_status(boundary):
    """execution_kind 只由持久化 AgentVersion.status 派生，调用方声明不参与。"""
    client, body, _, headers = boundary
    _seed_version(client, "draft", "kind-draft")
    draft = _admit(client, body, headers, "kind-draft")
    assert draft["execution_kind"] == "draft_debug_run"
    assert draft["dispatch_state"] == "none"
    assert draft["continuation_available"] is False
    assert draft["recovery_semantics"] == "readonly_recovery"

    _seed_version(client, "published", "kind-formal")
    formal = _admit(client, body, headers, "kind-formal")
    assert formal["execution_kind"] == "formal_run"
    assert formal["dispatch_state"] == "none" and formal["continuation_available"] is False

    # 没有持久化派发目标：只能是 admission_only，绝不猜成 draft/formal。
    unbound = _admit(client, body, headers, "not-registered-target")
    assert unbound["execution_kind"] == "admission_only"
    assert unbound["dispatch_state"] == "none" and unbound["continuation_available"] is False
    assert unbound["recovery_semantics"] == "readonly_recovery"


def test_dispatch_receipt_never_claims_dispatch_from_request_body(boundary):
    """请求体多带三字段既不被接受也不改变回执（字段由 Runtime 生成）。"""
    client, body, _, headers = boundary
    forged = {
        **body,
        "agent_id": "not-registered-target",
        "execution_kind": "formal_run",
        "dispatch_state": "committed",
        "continuation_available": True,
    }
    response = client.post(HEADERS_PATH, json=forged, headers=headers)
    assert response.status_code == 422, response.text
    value = _admit(client, body, headers, "not-registered-target")
    assert value["execution_kind"] == "admission_only" and value["dispatch_state"] == "none"
    assert value["continuation_available"] is False


def test_attempt_receipt_reports_persisted_dispatch_state_readonly(draft_env):
    client, owner, _, _, _, _ = draft_env
    _, body = _prepare_body(draft_env, ["ticket.get"])
    registered = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert registered.status_code == 200, registered.text
    row = registered.json()
    assert row["execution_kind"] == "draft_debug_run"
    assert row["dispatch_state"] == "prepared"
    assert row["continuation_available"] is False
    assert row["recovery_semantics"] == "readonly_recovery"

    async def set_status(status):
        async with db.SessionLocal() as session:
            current = await session.get(db.DebugAttempt, row["attempt_id"])
            current.status = status
            await session.commit()

    # 各持久化状态映射为各自 dispatch_state；恢复始终只是只读核对（无租约）。
    for status, expected in (
        ("EXECUTING", "dispatched"),
        ("COMMITTED", "committed"),
        ("FAILED_UNKNOWN", "unknown"),
        ("CANCELED", "canceled"),
    ):
        client.portal.call(set_status, status)
        receipt = client.get("/v1/draft-debug/attempts/" + row["attempt_id"], headers=owner).json()
        assert receipt["status"] == status and receipt["dispatch_state"] == expected
        assert receipt["continuation_available"] is False
        assert receipt["recovery_semantics"] == "readonly_recovery"


# ---- D1（2026-11-11）：execution_kind 由本次请求声明的 purpose 决定 ----
# 不再从任一持久化版本表推断"另一侧应当看到什么"：首次 0% 预发布时 Runtime 尚无
# 版本行，按表推断只会得到 admission_only，与 Console 期望矛盾并 502。


@pytest.mark.parametrize(
    "purpose,expected",
    [
        ("publish_gate", "formal_run"),
        ("draft_run", "draft_debug_run"),
        ("formal_run", "formal_run"),
        ("regression_child", "regression_child"),
    ],
)
def test_stated_purpose_decides_execution_kind(boundary, purpose, expected):
    """声明的 purpose 就是唯一来源；持久化状态与之相反也不改变回执种类。"""
    client, body, _, headers = boundary
    # 故意让持久化状态与目的相反：purpose 优先，回执不得被版本行改写。
    _seed_version(client, "published" if purpose == "draft_run" else "draft", "purpose-" + purpose)
    body["purpose"] = purpose  # 就地声明目的（假网关按同一 body 回显 agent 绑定）
    value = _admit(client, body, headers, "purpose-" + purpose)
    assert value["execution_kind"] == expected
    assert value["dispatch_state"] == "none"
    assert value["continuation_available"] is False
    assert value["recovery_semantics"] == "readonly_recovery"


def test_unpushed_publish_gate_is_formal_run_not_admission_only(boundary):
    """D1 正向：Runtime 无该版本行（从未推送）时，发布闸门准入仍回执 formal_run。"""
    client, body, _, headers = boundary
    body["purpose"] = "publish_gate"
    value = _admit(client, body, headers, "never-pushed-target")
    assert value["execution_kind"] == "formal_run"
    assert value["admission"]["decision"] == "admitted"
    assert value["dispatch_state"] == "none" and value["continuation_available"] is False


@pytest.mark.parametrize("purpose", ["publish", "Formal_Run", "draft", "", None, 1, ["formal_run"]])
def test_out_of_domain_purpose_is_rejected_not_defaulted(boundary, purpose):
    """目的越域/类型不符一律 422；不静默回退成按表推断或 admission_only。"""
    client, body, _, headers = boundary
    body.update(purpose=purpose, agent_id="not-registered-target")
    response = client.post(HEADERS_PATH, json=body, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "selected admission purpose invalid"


def test_client_cannot_override_receipt_kind_through_purpose_alias(boundary):
    """客户端仍不能直接声明 execution_kind；只有受控 purpose 枚举参与回执。"""
    client, body, _, headers = boundary
    forged = {**body, "agent_id": "not-registered-target", "execution_kind": "formal_run"}
    response = client.post(HEADERS_PATH, json=forged, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "selected admission snapshot invalid"
