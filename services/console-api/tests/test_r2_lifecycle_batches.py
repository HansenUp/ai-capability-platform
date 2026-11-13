"""真实临时账本验证一次执行、逐项恢复和未知写关闭；外部生命周期回调显式替身。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from console_api import lifecycle_batches as lb
from console_api.auth import Operator, Role
from console_api.db import SessionLocal

ADMIN = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "default"}
TENANT = ADMIN | {"X-Console-Role": "TENANT_ADMIN"}


@pytest.fixture
def batches(c, monkeypatch):
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setenv("CONSOLE_LIFECYCLE_BATCHES", "1")
    monkeypatch.setattr(lb.runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:8080")
    monkeypatch.setattr(lb.runtime_client, "TOKEN_URL", None)
    name = "batch-" + uuid4().hex[:12]
    body = {
        "agent_id": name,
        "version": "1",
        "system_prompt": "private prompt",
        "harness": "mock",
        "config": {"private": "private extension"},
    }
    assert c.post("/agents", headers=ADMIN, json=body).status_code == 201
    calls = []
    outcome = {"kind": "success"}

    async def execute(action, agent_id, version, parameters, op, digest):
        calls.append({"action": action, "agent_id": agent_id, "version": version, "parameters": parameters, "digest": digest})
        async with SessionLocal() as session:
            await lb.assert_mutation_allowed(session, op, agent_id, version)
        if outcome["kind"] == "unknown":
            raise RuntimeError("sensitive credential must not be echoed")
        if outcome["kind"] == "reject":
            raise HTTPException(422, "gate denied")
        return {"agent_id": agent_id, "version": version, "status": "published", "system_prompt": "must not leak"}

    async def observe(action, agent_id, version, parameters, op, digest):
        return {"observed": outcome.get("observed", False), "evidence": {"state": "published"}}

    monkeypatch.setattr(lb, "_execute_callback", execute)
    monkeypatch.setattr(lb, "_observe_callback", observe)
    app = FastAPI()
    app.include_router(lb.router)
    with TestClient(app) as client:
        yield client, c, name, body, calls, outcome


def prepare(batches, *, action="publish", items=None, headers=None, batch_id=None):
    client, _, name, *_ = batches
    payload = {
        "batch_id": batch_id or str(uuid4()),
        "action": action,
        "items": items or [{"agent_id": name, "version": "1", "eval_passed": True}],
    }
    return client.post("/lifecycle-batches", headers=headers or ADMIN, json=payload), payload


def confirm(value):
    return {"revision": value["revision"], "fingerprint": value["fingerprint"]}


def action(batches, value, verb="execute", index=0, headers=None):
    return batches[0].post(f"/lifecycle-batches/{value['batch_id']}/items/{index}/{verb}", headers=headers or ADMIN, json=confirm(value))


def test_prepare_is_frozen_idempotent_and_does_not_publish(batches):
    client, c, name, _, calls, _ = batches
    response, payload = prepare(batches)
    assert response.status_code == 201
    value = response.json()
    assert value["items"][0]["status"] == "PREPARED" and not value["transactional"]
    assert "private prompt" not in response.text and "private extension" not in response.text
    assert not calls
    assert next(row for row in c.get("/agents", headers=ADMIN).json() if row["agent_id"] == name)["status"] == "draft"
    repeated = client.post("/lifecycle-batches", headers=ADMIN, json=payload)
    assert repeated.json() == value
    payload["items"][0]["canary_percent"] = 10
    assert client.post("/lifecycle-batches", headers=ADMIN, json=payload).status_code == 409
    assert response.headers["cache-control"] == "no-store"


def test_explicit_execute_once_then_acknowledge_releases_claim(batches):
    value = prepare(batches)[0].json()
    response = action(batches, value)
    assert response.status_code == 200
    value = response.json()
    assert value["items"][0]["status"] == "COMMITTED" and len(batches[4]) == 1
    assert "must not leak" not in response.text
    assert action(batches, value).status_code == 409
    ack = action(batches, value, "acknowledge")
    assert ack.status_code == 200 and ack.json()["items"][0]["acknowledged"]
    assert action(batches, ack.json(), "acknowledge").status_code == 409
    assert len(batches[4]) == 1


def test_unknown_survives_reload_cannot_retry_cancel_or_ack(batches):
    batches[5]["kind"] = "unknown"
    value = action(batches, prepare(batches)[0].json()).json()
    assert value["status"] == "PENDING_OBSERVATION"
    assert value["items"][0]["status"] == "UNKNOWN"
    assert "sensitive credential" not in str(value)
    response = batches[0].get(f"/lifecycle-batches/{value['batch_id']}", headers=ADMIN)
    assert response.json() == value
    assert action(batches, value).status_code == 409
    assert action(batches, value, "acknowledge").status_code == 409
    assert batches[0].post(f"/lifecycle-batches/{value['batch_id']}/cancel", headers=ADMIN, json=confirm(value)).status_code == 409
    observed = action(batches, value, "observe").json()
    assert observed["items"][0]["status"] == "UNKNOWN" and len(batches[4]) == 1
    batches[5]["observed"] = True
    observed = action(batches, observed, "observe").json()
    assert observed["items"][0]["status"] == "OBSERVED"
    assert observed["items"][0]["result"]["effect"] == "target_state_observed_not_causal_proof"
    assert action(batches, observed, "acknowledge").status_code == 200
    assert len(batches[4]) == 1


@pytest.mark.anyio
async def test_resource_claim_blocks_direct_writes_until_owner_ack(batches):
    batches[5]["kind"] = "unknown"
    value = action(batches, prepare(batches)[0].json()).json()
    async with SessionLocal() as session:
        with pytest.raises(HTTPException) as caught:
            await lb.assert_mutation_allowed(session, Operator("alice", "default", Role.ADMIN), batches[2], "*")
        assert caught.value.status_code == 409
    batches[5]["observed"] = True
    value = action(batches, value, "observe").json()
    assert action(batches, value, "acknowledge").status_code == 200
    async with SessionLocal() as session:
        await lb.assert_mutation_allowed(session, Operator("alice", "default", Role.ADMIN), batches[2], "1")


def test_other_user_and_tenant_cannot_read_execute_or_ack(batches):
    value = prepare(batches)[0].json()
    for headers in [TENANT | {"X-Console-User": "bob"}, TENANT | {"X-Console-Tenant": "foreign"}]:
        assert batches[0].get(f"/lifecycle-batches/{value['batch_id']}", headers=headers).status_code == 404
        assert action(batches, value, headers=headers).status_code == 404
    assert not batches[4]


def test_permission_and_configuration_are_rechecked_before_effect(batches):
    value = prepare(batches)[0].json()
    changed = batches[3] | {"system_prompt": "updated"}
    assert batches[1].post("/agents", headers=ADMIN, json=changed).status_code == 201
    assert action(batches, value).status_code == 409
    assert not batches[4]


def test_denied_gate_and_zero_allowlist_do_not_execute(batches):
    items = [{"agent_id": batches[2], "version": "1", "eval_passed": False}]
    value = prepare(batches, items=items)[0].json()
    assert value["items"][0]["checks"]
    assert action(batches, value).status_code == 409
    items[0].update(canary_percent=0, canary_allowlist=[])
    value = prepare(batches, items=items)[0].json()
    assert value["items"][0]["checks"]
    assert action(batches, value).status_code == 409 and not batches[4]


def test_cancel_only_prepared_preserves_already_committed_items(batches):
    name = batches[2]
    body = batches[3] | {"version": "2"}
    assert batches[1].post("/agents", headers=ADMIN, json=body).status_code == 201
    value = prepare(
        batches, items=[{"agent_id": name, "version": "1", "eval_passed": True}, {"agent_id": name, "version": "2", "eval_passed": True}]
    )[0].json()
    value = action(batches, value).json()
    response = batches[0].post(f"/lifecycle-batches/{value['batch_id']}/cancel", headers=ADMIN, json=confirm(value))
    assert [x["status"] for x in response.json()["items"]] == ["COMMITTED", "CANCELLED"]
    assert len(batches[4]) == 1


def test_same_agent_cannot_be_executed_through_a_second_batch(batches):
    first = action(batches, prepare(batches)[0].json()).json()
    second = prepare(batches)[0].json()
    assert action(batches, second).status_code == 409
    first = action(batches, first, "acknowledge").json()
    assert first["items"][0]["acknowledged"]
    assert action(batches, second).status_code == 200


def test_stale_revision_and_digest_are_not_accepted(batches):
    value = prepare(batches)[0].json()
    wrong = value | {"revision": value["revision"] + 1}
    assert action(batches, wrong).status_code == 409
    response, _ = prepare(batches, items=[{"agent_id": batches[2], "version": "1", "expected_digest": "a" * 64}])
    assert response.status_code == 409 and not batches[4]


def test_owner_assignment_requires_tenant_admin_and_exact_users(batches):
    items = [{"agent_id": batches[2], "version": "1", "users": ["alice", "bob", "alice"]}]
    assert prepare(batches, action="assign_admins", items=items)[0].status_code == 403
    value = prepare(batches, action="assign_admins", items=items, headers=TENANT)[0].json()
    assert value["items"][0]["parameters"] == {"users": ["alice", "bob"]}
    assert action(batches, value).status_code == 403
    assert action(batches, value, headers=TENANT).status_code == 200


def test_visibility_explicit_empty_scope_is_not_assumed_from_missing_fields(batches):
    items = [{"agent_id": batches[2], "version": "1"}]
    assert prepare(batches, action="set_visibility", items=items)[0].status_code == 422
    items[0].update(groups=[], roles=[], allowlist=[])
    value = prepare(batches, action="set_visibility", items=items)[0].json()
    assert value["items"][0]["parameters"] == {"groups": [], "roles": [], "allowlist": []}
    assert action(batches, value).status_code == 200


def test_offline_rejects_draft_and_freezes_unique_request_id(batches):
    value = prepare(batches, action="offline")[0].json()
    assert value["items"][0]["checks"]
    assert value["items"][0]["parameters"]["request_id"] == value["batch_id"] + ":0"
    assert action(batches, value).status_code == 409 and not batches[4]


def test_default_off_production_and_nonlocal_sources_fail_closed(batches, monkeypatch):
    monkeypatch.delenv("CONSOLE_LIFECYCLE_BATCHES")
    assert prepare(batches)[0].status_code == 503
    monkeypatch.setenv("CONSOLE_LIFECYCLE_BATCHES", "1")
    monkeypatch.setenv("CONSOLE_ENV", "prod")
    assert prepare(batches)[0].status_code == 503
    monkeypatch.setenv("CONSOLE_ENV", "dev")
    monkeypatch.setattr(lb.runtime_client, "RUNTIME_ADMIN_URL", "https://outside.invalid")
    assert prepare(batches)[0].status_code == 503 and not batches[4]


@pytest.mark.parametrize("patch", [{"action": "delete"}, {"items": []}, {"extra": True}])
def test_invalid_batch_shape_rejected(batches, patch):
    payload = {"batch_id": str(uuid4()), "action": "publish", "items": [{"agent_id": batches[2], "version": "1"}]} | patch
    response = batches[0].post("/lifecycle-batches", headers=ADMIN, json=payload)
    assert response.status_code == 422 and response.headers["cache-control"] == "no-store"


def test_rejection_is_not_retried_and_needs_explicit_owner_ack(batches):
    batches[5]["kind"] = "reject"
    value = action(batches, prepare(batches)[0].json()).json()
    assert value["items"][0]["status"] == "REJECTED"
    assert action(batches, value).status_code == 409
    assert action(batches, value, "acknowledge").status_code == 200
    assert len(batches[4]) == 1


def test_assignment_revocation_hides_existing_batch_and_idempotent_replay(batches):
    client, c, name, *_ = batches
    response, payload = prepare(batches)
    assert c.put(f"/agents/{name}/admins", headers=TENANT, json={"users": ["bob"]}).status_code == 200
    assert client.get(f"/lifecycle-batches/{response.json()['batch_id']}", headers=ADMIN).status_code == 404
    assert client.post("/lifecycle-batches", headers=ADMIN, json=payload).status_code == 404
    assert not batches[4]


def test_more_than_twenty_or_agent_level_duplicate_targets_are_rejected(batches):
    item = {"agent_id": batches[2], "version": "1", "users": ["alice"]}
    assert prepare(batches, action="assign_admins", items=[item, item | {"version": "2"}], headers=TENANT)[0].status_code == 422
    assert prepare(batches, items=[{"agent_id": f"a{i}", "version": "1"} for i in range(21)])[0].status_code == 422


def test_nonlocal_evaluation_and_idp_sources_are_not_called(batches, monkeypatch):
    monkeypatch.setattr(lb.eval_gate, "MODE", "langfuse")
    monkeypatch.setenv("LANGFUSE_HOST", "https://outside.invalid")
    assert prepare(batches)[0].status_code == 503
    monkeypatch.setattr(lb.eval_gate, "MODE", "flag")
    monkeypatch.setattr(lb.runtime_client, "TOKEN_URL", "https://outside.invalid/token")
    assert prepare(batches)[0].status_code == 503 and not batches[4]


@pytest.mark.anyio
async def test_disabling_feature_cannot_release_persistent_unknown_claim(batches, monkeypatch):
    batches[5]["kind"] = "unknown"
    action(batches, prepare(batches)[0].json())
    monkeypatch.delenv("CONSOLE_LIFECYCLE_BATCHES")
    async with SessionLocal() as session:
        with pytest.raises(HTTPException) as caught:
            await lb.assert_mutation_allowed(session, Operator("alice", "default", Role.ADMIN), batches[2], "*")
        assert caught.value.status_code == 409


def test_existing_publish_service_is_used_with_frozen_digest_and_original_gate(batches, monkeypatch):
    from console_api import main

    async def execute(kind, agent_id, version, parameters, op, digest):
        assert kind == "publish"
        return await main.publish(agent_id, version, main.PublishIn(**parameters, expected_digest=digest), op)

    monkeypatch.setattr(lb, "_execute_callback", execute)
    value = action(batches, prepare(batches)[0].json()).json()
    assert value["items"][0]["status"] == "COMMITTED"
    versions = batches[1].get("/agents", headers=ADMIN).json()
    assert next(row for row in versions if row["agent_id"] == batches[2])["status"] == "published"


def test_existing_admin_and_visibility_services_apply_exact_explicit_changes(batches, monkeypatch):
    from console_api import main

    async def execute(kind, agent_id, version, parameters, op, digest):
        if kind == "assign_admins":
            return await main.replace_agent_admins(agent_id, main.AgentAdminsIn(**parameters), op)
        return await main.set_visibility(agent_id, main.VisibilityIn(**parameters), op)

    monkeypatch.setattr(lb, "_execute_callback", execute)
    items = [{"agent_id": batches[2], "version": "1", "users": ["alice", "bob"]}]
    value = prepare(batches, action="assign_admins", items=items, headers=TENANT)[0].json()
    value = action(batches, value, headers=TENANT).json()
    assert value["items"][0]["status"] == "COMMITTED"
    assert batches[1].get(f"/agents/{batches[2]}/admins", headers=TENANT).json()["users"] == ["alice", "bob"]
    assert action(batches, value, "acknowledge", headers=TENANT).status_code == 200
    items = [{"agent_id": batches[2], "version": "1", "groups": ["support"], "roles": [], "allowlist": ["human:alice"]}]
    value = prepare(batches, action="set_visibility", items=items)[0].json()
    value = action(batches, value).json()
    assert value["items"][0]["status"] == "COMMITTED"
    assert value["items"][0]["result"]["value"] == {"groups": ["support"], "roles": [], "allowlist": ["human:alice"]}


def test_management_snapshot_change_is_not_overwritten(batches):
    items = [{"agent_id": batches[2], "version": "1", "users": ["alice", "bob"]}]
    value = prepare(batches, action="assign_admins", items=items, headers=TENANT)[0].json()
    assert batches[1].put(f"/agents/{batches[2]}/admins", headers=TENANT, json={"users": ["alice", "carol"]}).status_code == 200
    assert action(batches, value, headers=TENANT).status_code == 409
    assert not batches[4]


@pytest.mark.anyio
async def test_missing_claim_storage_fails_closed_even_when_feature_is_off(monkeypatch):
    from sqlalchemy.exc import OperationalError

    class UnavailableSession:
        async def get(self, *args):
            raise OperationalError("select claim", {}, RuntimeError("unavailable"))

    monkeypatch.delenv("CONSOLE_LIFECYCLE_BATCHES", raising=False)
    with pytest.raises(HTTPException) as caught:
        await lb.assert_mutation_allowed(UnavailableSession(), Operator("alice", "default", Role.ADMIN), "a", "1")
    assert caught.value.status_code == 503
