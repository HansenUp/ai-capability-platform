"""预检只读读取真实临时Console库；无模型、工具、Gateway或Langfuse调用。"""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from console_api import agent_preflight, eval_gate

ADMIN = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "default"}
TENANT_ADMIN = ADMIN | {"X-Console-Role": "TENANT_ADMIN"}


@pytest.fixture
def preflight(c, runtime, monkeypatch):
    name = "preflight-" + uuid4().hex[:12]
    body = {
        "agent_id": name,
        "version": "1",
        "system_prompt": "private-system-prompt",
        "model_alias": "mock-model",
        "harness": "mock",
        "config": {"core_tool_limit": 7, "custom": {"secret": "private-extension"}},
    }
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    external_calls = []

    async def forbidden(*args, **kwargs):
        external_calls.append((args, kwargs))
        raise AssertionError("readiness must not call external sources")

    monkeypatch.setattr(httpx.AsyncClient, "request", forbidden)
    app = FastAPI()
    app.include_router(agent_preflight.router)
    with TestClient(app) as client:
        yield client, c, name, body, runtime, external_calls


def read(preflight, headers=None):
    client, _, name, *_ = preflight
    return client.get(f"/agents/{name}/versions/1/debug-readiness", headers=ADMIN | (headers or {}))


def test_default_tools_and_custom_limit_are_reported_without_modification(preflight):
    client, c, name, body, runtime, external_calls = preflight
    before = c.get("/agents", headers=ADMIN).json()
    audit_before = c.get("/audit", headers=ADMIN).json()
    calls_before = len(runtime.calls)
    response = read(preflight)
    assert response.status_code == 200
    value = response.json()
    assert value["summary"]["tools_declared"] is False
    assert value["summary"]["configured_tool_names"] == ["echo"]
    assert value["summary"]["core_tool_limit"] == 7
    assert value["configuration_valid"] is True
    assert value["draft_execution_supported"] is False and value["mutations"] is False
    assert value["evaluation"]["status"] == "not_checked"
    assert value["summary"]["capability_authorization"] == "not_checked"
    assert len(value["config_digest"]) == 64
    assert "private-system-prompt" not in response.text and "private-extension" not in response.text
    assert "usage" not in value and "passed" not in value
    assert "open_existing_run_debug" not in value["next_actions"]
    assert c.get("/agents", headers=ADMIN).json() == before
    assert c.get("/audit", headers=ADMIN).json() == audit_before
    assert len(runtime.calls) == calls_before and external_calls == []
    assert response.headers["cache-control"] == "no-store"


def test_explicit_empty_tools_stay_empty_and_policy_is_not_evaluation(preflight, monkeypatch):
    _, c, _, body, *_ = preflight
    body["config"] = {"tools": [], "core_tool_limit": 0}
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    monkeypatch.setattr(eval_gate, "MODE", "langfuse")
    result = read(preflight).json()
    assert result["summary"]["tools_declared"] is True
    assert result["summary"]["configured_tool_names"] == []
    assert result["summary"]["core_tool_limit"] == 0
    assert result["evaluation"]["policy"]["mode"] == "langfuse"
    assert result["evaluation"]["status"] == "not_checked"


@pytest.mark.parametrize(
    ("config", "code"),
    [
        ({"tools": "echo"}, "invalid_tools"),
        ({"tools": [None]}, "invalid_tools"),
        ({"core_tool_limit": True}, "invalid_core_tool_limit"),
        ({"core_tool_limit": -1}, "invalid_core_tool_limit"),
        ({"core_tool_limit": 1.5}, "invalid_core_tool_limit"),
        ({"skills": "unsupported"}, "invalid_skills"),
        ({"skills": [{"name": "skill", "version": 1}]}, "invalid_skills"),
        ({"redlines": []}, "invalid_redlines"),
        ({"redlines": {"deny_tools": "echo"}}, "invalid_redline_tools"),
    ],
)
def test_invalid_configuration_is_diagnostic_not_silent_fix(preflight, config, code):
    _, c, name, body, *_ = preflight
    body["config"] = config
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    result = read(preflight).json()
    assert result["configuration_valid"] is False
    assert code in [item["code"] for item in result["issues"]]
    saved = next(row for row in c.get("/agents", headers=ADMIN).json() if row["agent_id"] == name)
    assert saved["config"] == config


def test_limit_truncation_is_warning_not_runtime_permission_or_mutation(preflight):
    _, c, _, body, *_ = preflight
    body["config"] = {"tools": ["echo", "other"], "core_tool_limit": 1}
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    result = read(preflight).json()
    assert result["configuration_valid"] is True
    assert {
        "code": "tools_truncated_by_limit",
        "severity": "warning",
        "message": "工具引用数超过当前预装上限，Runtime 可能截断；请核对。",
    } in result["issues"]
    assert result["summary"]["configured_tool_names"] == ["echo", "other"]


def test_skill_summary_does_not_echo_extension_or_claim_signature_validation(preflight):
    _, c, _, body, *_ = preflight
    body["config"] = {"skills": [{"name": "skill", "version": "1", "private": "not-returned"}]}
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    response = read(preflight)
    assert response.json()["summary"]["skill_references"] == [{"name": "skill", "version": "1"}]
    assert "not-returned" not in response.text


def test_permission_tenant_and_nonexistent_have_no_resource_metadata(preflight):
    client, _, name, *_ = preflight
    denied = read(preflight, {"X-Console-User": "bob"})
    missing = client.get("/agents/absent/versions/1/debug-readiness", headers=ADMIN)
    foreign = read(preflight, {"X-Console-Tenant": "foreign", "X-Console-Role": "TENANT_ADMIN"})
    assert denied.status_code == missing.status_code == foreign.status_code == 404
    assert denied.json() == missing.json() == foreign.json() == {"detail": "Agent version unavailable"}
    assert name not in denied.text
    assert all(response.headers["cache-control"] == "no-store" for response in [denied, missing, foreign])
    assert read(preflight, {"X-Console-Role": "USER"}).status_code == 403


def test_batch_mixed_authorization_is_per_item_and_does_not_leak(preflight):
    client, c, name, body, runtime, external_calls = preflight
    other = "other-" + uuid4().hex[:10]
    assert c.post("/agents", headers=TENANT_ADMIN | {"X-Console-User": "other"}, json=body | {"agent_id": other}).status_code == 201
    calls_before = len(runtime.calls)
    targets = [{"agent_id": name, "version": "1"}, {"agent_id": other, "version": "1"}, {"agent_id": "missing", "version": "1"}]
    response = client.post("/agents/preflight", headers=ADMIN, json={"items": targets})
    assert response.status_code == 200
    result = response.json()
    assert [item["status"] for item in result["items"]] == ["checked", "unavailable", "unavailable"]
    assert set(result["items"][1]) == set(result["items"][2]) == {"agent_id", "version", "status"}
    assert result["mutations"] is False
    assert len(runtime.calls) == calls_before and external_calls == []


def test_batch_expected_digest_detects_changed_snapshot_without_returning_replacement(preflight):
    client, c, name, body, *_ = preflight
    digest = read(preflight).json()["config_digest"]
    target = {"agent_id": name, "version": "1", "expected_digest": digest}
    assert client.post("/agents/preflight", headers=ADMIN, json={"items": [target]}).json()["items"][0]["status"] == "checked"
    assert c.post("/agents", headers=ADMIN, json=body | {"system_prompt": "new prompt"}).status_code == 201
    result = client.post("/agents/preflight", headers=ADMIN, json={"items": [target]}).json()
    assert result["items"] == [{"agent_id": name, "version": "1", "status": "changed"}]


@pytest.mark.parametrize(
    "body",
    [
        {"items": []},
        {"items": [{"agent_id": "a", "version": "1"}] * 2},
        {"items": [{"agent_id": f"a-{i}", "version": "1"} for i in range(21)]},
        {"items": [{"agent_id": "a", "version": "1", "expected_digest": "invalid"}]},
        {"items": [{"agent_id": "a", "version": "1", "tenant": "foreign"}]},
        {"items": [{"agent_id": "a", "version": "1"}], "publish": True},
    ],
)
def test_batch_rejects_invalid_unbounded_or_write_like_input(preflight, body):
    client, *_ = preflight
    response = client.post("/agents/preflight", headers=ADMIN, json=body)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"


def test_user_cannot_batch_preflight(preflight):
    client, _, name, *_ = preflight
    response = client.post(
        "/agents/preflight", headers=ADMIN | {"X-Console-Role": "USER"}, json={"items": [{"agent_id": name, "version": "1"}]}
    )
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
