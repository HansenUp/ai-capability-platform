"""R2 Console真实入口集成：冻结发布、同步失败、审计、配额和生命周期回调。"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from console_api import draft_debug_proxy, runtime_client

ADMIN = {"X-Console-User": "owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": "r2-console"}


def new_agent(c, headers=None):
    headers = headers or (ADMIN | {"X-Console-Tenant": "r2-" + uuid.uuid4().hex[:10]})
    name = "integration-" + uuid.uuid4().hex[:10]
    body = {
        "agent_id": name,
        "version": "1",
        "system_prompt": "私有人设",
        "harness": "mock",
        "config": {"tools": ["echo"], "extension": {"retained": True}},
    }
    response = c.post("/agents", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return name, body, headers


def test_publish_frozen_digest_rejects_changed_configuration_before_runtime(c, runtime):
    name, body, headers = new_agent(c)
    digest = c.get(f"/agents/{name}/versions/1/debug-readiness", headers=headers).json()["config_digest"]
    assert c.post("/agents", headers=headers, json=body | {"system_prompt": "已修改"}).status_code == 201
    before = len(runtime.calls)
    response = c.post(f"/agents/{name}/versions/1/publish", headers=headers, json={"eval_passed": True, "expected_digest": digest})
    assert response.status_code == 409
    assert len(runtime.calls) == before
    assert next(r for r in c.get("/agents", headers=headers).json() if r["agent_id"] == name)["status"] == "draft"
    fresh = c.get(f"/agents/{name}/versions/1/debug-readiness", headers=headers).json()["config_digest"]
    assert (
        c.post(f"/agents/{name}/versions/1/publish", headers=headers, json={"eval_passed": True, "expected_digest": fresh}).status_code
        == 200
    )


def test_visibility_sync_failure_never_commits_console_range(c, runtime, monkeypatch):
    name, _, headers = new_agent(c)
    monkeypatch.setenv("CONSOLE_VISIBILITY_RUNTIME_SYNC", "1")
    path = f"/admin/agents/{name}/visibility"
    monkeypatch.setitem(runtime.fail_paths, ("PUT", path), 503)
    response = c.put(f"/agents/{name}/visibility", headers=headers, json={"allowlist": ["alice"], "roles": [], "groups": []})
    assert response.status_code == 502
    visible = c.get(f"/agents/{name}/visibility", headers=headers)
    assert visible.status_code == 200 and visible.json()["allowlist"] == []
    assert c.get(f"/audit/search?action=permission.change&object={name}", headers=headers).json()["items"] == []


def test_audit_detail_checks_current_assignment_and_never_exposes_prompt(c):
    name, _, headers = new_agent(c)
    records = c.get(f"/audit/search?action=agent.create&object={name}@1", headers=headers).json()["items"]
    record = records[0]
    response = c.get(f"/audit/{record['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json()["detail"]["after"]["config_digest"]
    assert "私有人设" not in response.text
    assert c.get(f"/audit/{record['id']}", headers=headers | {"X-Console-User": "unassigned"}).status_code == 404
    assert c.get(f"/audit/{record['id']}", headers=headers | {"X-Console-Tenant": "other"}).status_code == 404


def test_quota_helper_is_enforced_by_actual_create_draft_entry(c):
    headers = ADMIN | {"X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "quota-main-" + uuid.uuid4().hex[:10]}
    response = c.put("/tenant-governance", headers=headers, json={"display_name": "配额", "max_agents": 1})
    assert response.status_code == 200, response.text
    name, body, _ = new_agent(c, headers)
    assert c.post("/agents", headers=headers, json=body | {"version": "2"}).status_code == 201
    assert c.post("/agents", headers=headers, json=body | {"agent_id": name + "-other"}).status_code == 409
    assert len({r["agent_id"] for r in c.get("/agents", headers=headers).json()}) == 1


def test_real_lifecycle_callbacks_publish_assign_visibility_and_offline(c, runtime, monkeypatch):
    monkeypatch.setenv("CONSOLE_LIFECYCLE_BATCHES", "1")
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:8080")
    headers = ADMIN | {"X-Console-Role": "TENANT_ADMIN", "X-Console-Tenant": "callbacks-" + uuid.uuid4().hex[:10]}
    name, _, _ = new_agent(c, headers)

    def execute(action: str, parameters: dict[str, Any]):
        response = c.post(
            "/lifecycle-batches",
            headers=headers,
            json={"batch_id": str(uuid.uuid4()), "action": action, "items": [{"agent_id": name, "version": "1", **parameters}]},
        )
        assert response.status_code == 201, response.text
        batch = response.json()
        path = f"/lifecycle-batches/{batch['batch_id']}/items/0"
        response = c.post(path + "/execute", headers=headers, json={"revision": batch["revision"], "fingerprint": batch["fingerprint"]})
        assert response.status_code == 200, response.text
        batch = response.json()
        assert batch["items"][0]["status"] == "COMMITTED", batch
        acknowledged = c.post(
            path + "/acknowledge", headers=headers, json={"revision": batch["revision"], "fingerprint": batch["fingerprint"]}
        )
        assert acknowledged.status_code == 200, acknowledged.text
        assert acknowledged.json()["items"][0]["acknowledged"] is True
        return batch

    execute("publish", {"eval_passed": True})
    assert next(r for r in c.get("/agents", headers=headers).json() if r["agent_id"] == name)["status"] == "published"
    execute("assign_admins", {"users": ["owner", "alice"]})
    assert c.get(f"/agents/{name}/admins", headers=headers).json()["users"] == ["alice", "owner"]
    execute("set_visibility", {"groups": [], "roles": ["support"], "allowlist": ["alice"]})
    assert c.get(f"/agents/{name}/visibility", headers=headers).json()["roles"] == ["support"]
    execute("offline", {})
    assert next(r for r in c.get("/agents", headers=headers).json() if r["agent_id"] == name)["status"] == "offline"
    assert any(method == "POST" and path.endswith("/offline") for method, path, _ in runtime.calls)


@pytest.mark.parametrize("execution_mode", ["mock_only", "local_real"])
def test_console_draft_proxy_receipt_matches_runtime_contract_and_rejects_stale_source(c, monkeypatch, execution_mode):
    from runtime.api.auth import Principal
    from runtime.api.draft_debug import PrepareBody, console_signature, execution_signature

    name, body, headers = new_agent(c)
    digest = c.get(f"/agents/{name}/versions/1/debug-readiness", headers=headers).json()["config_digest"]
    secret = "test-draft-receipt-" + "x" * 32
    monkeypatch.setenv("CONSOLE_DRAFT_DEBUG", "1")
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", secret)
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:8080")

    async def identity(token, op):
        assert token == "test-direct-user"  # noqa: S105 -- synthetic transport marker, not a credential
        return "human:" + op.user

    monkeypatch.setattr(draft_debug_proxy, "_identity", identity)
    principal = Principal(subject="human:owner", tenant_id=headers["X-Console-Tenant"], auth_method="user")
    attempt_id = str(uuid.uuid4())
    fingerprint = "a" * 64
    received = []

    def transport(request):
        value = json.loads(request.content) if request.content else None
        received.append((request.method, request.url.path, value))
        if request.url.path == "/v1/draft-debug/attempts" and request.method == "POST":
            parsed = PrepareBody.model_validate(value)
            assert parsed.console_receipt.signature == console_signature(parsed, principal, secret)
            assert parsed.snapshot.agent_id == name and parsed.snapshot.system_prompt == "私有人设"
            assert parsed.execution_mode == execution_mode
        if request.url.path.endswith("/execute"):
            receipt = value["console_receipt"]
            assert receipt["signature"] == execution_signature(attempt_id, fingerprint, 1, digest, receipt["issued_at"], principal, secret)
        return httpx.Response(
            200, json={"source_agent": name, "source_version": "1", "snapshot_digest": digest, "fingerprint": fingerprint,
                       "revision": 1, "execution_mode": execution_mode}
        )

    monkeypatch.setattr(draft_debug_proxy, "_transport", httpx.MockTransport(transport))
    direct = headers | {"X-AI-User-Token": "test-direct-user"}
    prepared = c.post(
        "/draft-debug/attempts",
        headers=direct,
        json={"attempt_id": attempt_id, "agent_id": name, "version": "1", "text": "echo", "expected_digest": digest,
              "mock_override": execution_mode == "mock_only", "execution_mode": execution_mode},
    )
    assert prepared.status_code == 200, prepared.text
    executed = c.post(f"/draft-debug/attempts/{attempt_id}/execute", headers=direct, json={"fingerprint": fingerprint, "revision": 1})
    assert executed.status_code == 200, executed.text
    assert c.post("/agents", headers=headers, json=body | {"system_prompt": "changed"}).status_code == 201
    count = len(received)
    stale = c.post(f"/draft-debug/attempts/{attempt_id}/execute", headers=direct, json={"fingerprint": fingerprint, "revision": 1})
    assert stale.status_code == 409
    assert len(received) == count + 1 and received[-1][0] == "GET"
    assert (
        c.post(
            "/draft-debug/attempts",
            headers=direct | {"X-Console-User": "unassigned"},
            json={
                "attempt_id": str(uuid.uuid4()),
                "agent_id": name,
                "version": "1",
                "text": "echo",
                "expected_digest": digest,
                "mock_override": True,
            },
        ).status_code
        == 403
    )


def test_runtime_conflict_with_different_snapshot_never_publishes(c, runtime):
    name, _, headers = new_agent(c)
    key = ("GET", f"/admin/agents/{name}/versions/1/snapshot-digest")
    runtime.responses[key] = {"tenant_id": headers["X-Console-Tenant"], "snapshot_digest": "0" * 64}
    runtime.fail_paths[("POST", "/admin/agents")] = 409
    start = len(runtime.calls)
    try:
        response = c.post(f"/agents/{name}/versions/1/publish", headers=headers, json={"eval_passed": True})
    finally:
        runtime.fail_paths.pop(("POST", "/admin/agents"), None)
        runtime.responses.pop(key, None)
    assert response.status_code == 409
    assert not any(method == "POST" and path.endswith("/publish") for method, path, _ in runtime.calls[start:])
    assert next(row for row in c.get("/agents", headers=headers).json() if row["agent_id"] == name)["status"] == "draft"
