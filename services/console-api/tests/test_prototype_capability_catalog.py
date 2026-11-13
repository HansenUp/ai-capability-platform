"""原型授权目录：真实DB归属/快照 + 仅进程内HTTP替身，无外连与服务令牌升级。"""

from __future__ import annotations

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from console_api import capability_catalog, gateway_client, runtime_client

OP = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "default"}
USER = {"X-AI-User-Token": "opaque-user"}
TOOL = {
    "id": "cap.ticket.read",
    "name": "ticket.read",
    "description": "只读工单",
    "input_schema": {"type": "object"},
    "risk_level": "read",
    "data_class": "internal",
    "system": "ticket",
    "tenant": "default",
    "decision": "allow",
    "supports_dry_run": False,
    "requires_idempotency_key": False,
}


@pytest.fixture
def catalog(c, monkeypatch):
    name = "catalog-" + uuid4().hex[:12]
    created = c.post(
        "/agents",
        headers=OP,
        json={"agent_id": name, "version": "1", "config": {"tools": [], "discovery": {"scope": ["ticket"]}}},
    )
    assert created.status_code == 201
    identity = {
        "protocol": "workbench-v1",
        "auth_method": "user",
        "scope_id": "a" * 64,
        "tenant_id": "default",
        "subject": "human:alice",
        "actor": None,
        "client_id": "portal-web",
    }
    source = {"items": [deepcopy(TOOL)], "degraded": False}
    state = {"identity": identity, "source": source, "identity_status": 200, "gateway_status": 200, "change_draft": False}
    reads = []
    searches = []

    def identity_handler(request):
        reads.append(request)
        return httpx.Response(state["identity_status"], json=state["identity"])

    def gateway_handler(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "service-only", "expires_in": 300})
        searches.append(request)
        if state["change_draft"]:
            assert c.post("/agents", headers=OP, json={"agent_id": name, "version": "1", "config": {"tools": []}}).status_code == 201
        return httpx.Response(state["gateway_status"], json=state["source"])

    monkeypatch.setattr(capability_catalog, "_runtime_transport", httpx.MockTransport(identity_handler))
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:12345")
    monkeypatch.delenv("CONSOLE_OIDC_TOKEN_URL", raising=False)
    monkeypatch.delenv("CONSOLE_GATEWAY_CLIENT_SECRET", raising=False)
    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway_handler))
    app = FastAPI()
    app.include_router(capability_catalog.router)
    with TestClient(app) as client:
        yield client, f"/agents/{name}/versions/1/capability-catalog", state, reads, searches
    gateway_client.set_transport_for_tests(None)


def read(catalog, headers=None, params=None):
    client, path, *_ = catalog
    return client.get(path, headers=OP | USER | (headers or {}), params=params or {"query": "工单"})


def test_search_binds_real_identity_saved_scope_and_policy_decisions(catalog):
    client, path, state, reads, searches = catalog
    state["source"]["items"][0]["decision"] = "require_approval"
    state["source"]["items"][0]["unexpected_payload"] = "must-not-propagate"
    response = read(catalog)
    assert response.status_code == 200
    value = response.json()
    assert value["tools"][0]["decision"] == "require_approval"
    assert "unexpected_payload" not in value["tools"][0]
    assert value["subject"] == "human:alice" and value["tenant_id"] == "default"
    assert value["complete"] is False and value["snapshot_guaranteed"] is False
    assert len(value["config_digest"]) == 64
    assert value["skills"]["status"] == "not_supported" and value["skills"]["items"] == []
    assert reads[0].headers["authorization"] == "Bearer opaque-user"
    assert reads[0].url.path == "/v1/workbench/identity"
    assert searches[0].method == "POST" and searches[0].url.path == "/capabilities/search"
    assert searches[0].headers["authorization"] == "Bearer opaque-user"
    body = json.loads(searches[0].content)
    assert body == {
        "query": "工单",
        "agent_id": value["agent_id"],
        "agent_version": "1",
        "agent_tenant": "default",
        "scope": ["ticket"],
        "limit": 20,
        "taint": [],
    }
    assert response.headers["cache-control"] == "no-store"
    assert "opaque-user" not in response.text


def test_no_token_or_user_role_never_queries_upstream(catalog):
    client, path, _, reads, searches = catalog
    assert client.get(path, headers=OP, params={"query": "x"}).status_code == 401
    assert read(catalog, headers={"X-Console-Role": "USER"}).status_code == 403
    assert reads == searches == []


@pytest.mark.parametrize(
    "patch",
    [
        {"subject": "human:bob"},
        {"tenant_id": "other"},
        {"actor": "human:bob"},
        {"actor": "app:other"},
    ],
)
def test_operator_binding_and_delegation_fail_closed(catalog, patch):
    _, _, state, _, searches = catalog
    state["identity"].update(patch)
    assert read(catalog).status_code == 403
    assert searches == []


@pytest.mark.parametrize("patch", [{"auth_method": "dev"}, {"protocol": "other"}, {"scope_id": "bad"}])
def test_unverified_identity_response_not_accepted(catalog, patch):
    _, _, state, _, searches = catalog
    state["identity"].update(patch)
    assert read(catalog).status_code == 502
    assert searches == []


@pytest.mark.parametrize("status", [401, 403, 503])
def test_identity_rejection_or_outage_is_not_empty_success(catalog, status):
    _, _, state, _, searches = catalog
    state["identity_status"] = status
    assert read(catalog).status_code == (status if status in {401, 403} else 502)
    assert searches == []


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_gateway_failure_never_becomes_empty_success(catalog, status):
    _, _, state, _, _ = catalog
    state["gateway_status"] = status
    assert read(catalog).status_code == (status if status in {401, 403} else 502)


@pytest.mark.parametrize("change", ["foreign", "denied", "duplicate", "malformed", "over_limit"])
def test_bad_or_out_of_scope_policy_response_rejected(catalog, change):
    _, _, state, _, _ = catalog
    if change == "foreign":
        state["source"]["items"][0]["tenant"] = "other"
    elif change == "denied":
        state["source"]["items"][0]["decision"] = "deny"
    elif change == "duplicate":
        state["source"]["items"].append(deepcopy(TOOL))
    elif change == "malformed":
        state["source"] = {"items": [], "degraded": "false"}
    else:
        state["source"]["items"].append(TOOL | {"id": "cap.other", "name": "other"})
    assert read(catalog, params={"query": "x", "limit": "1" if change == "over_limit" else "20"}).status_code == 502


def test_valid_empty_search_is_explicitly_incomplete(catalog):
    _, _, state, _, _ = catalog
    state["source"] = {"items": [], "degraded": True}
    response = read(catalog)
    assert response.status_code == 200
    assert response.json()["tools"] == [] and response.json()["complete"] is False and response.json()["degraded"] is True


def test_assigned_agent_and_tenant_boundaries_checked(catalog):
    client, path, state, _, searches = catalog
    state["identity"]["subject"] = "human:bob"
    assert read(catalog, headers={"X-Console-User": "bob"}).status_code == 403
    assert searches == []
    state["identity"].update(subject="human:alice", tenant_id="other")
    assert read(catalog, headers={"X-Console-Tenant": "other", "X-Console-Role": "TENANT_ADMIN"}).status_code == 404
    state["identity"]["tenant_id"] = "default"
    assert client.get(path.replace("/versions/1/", "/versions/missing/"), headers=OP | USER, params={"query": "x"}).status_code == 404
    assert searches == []


def test_changed_draft_during_search_discards_results(catalog):
    _, _, state, _, _ = catalog
    state["change_draft"] = True
    assert read(catalog).status_code == 409


@pytest.mark.parametrize(
    "params,status",
    [
        ({"query": " "}, 422),
        ({"query": "x", "agent_tenant": "other"}, 400),
        ({"query": "x", "limit": "21"}, 422),
        ({"query": "x", "limit": "0"}, 422),
        ([("query", "x"), ("query", "y")], 400),
    ],
)
def test_query_cannot_override_bound_context(catalog, params, status):
    _, _, _, reads, searches = catalog
    assert read(catalog, params=params).status_code == status
    assert reads == searches == []


def test_conflicting_tokens_rejected_before_identity(catalog):
    _, _, _, reads, searches = catalog
    assert read(catalog, headers={"Authorization": "Bearer another-user"}).status_code == 400
    assert reads == searches == []


def test_identity_source_must_remain_local(catalog, monkeypatch):
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "https://outside.invalid")
    _, _, _, reads, searches = catalog
    assert read(catalog).status_code == 503
    assert reads == searches == []


def test_service_identity_does_not_replace_forwarded_user(catalog, monkeypatch):
    monkeypatch.setenv("CONSOLE_OIDC_TOKEN_URL", "http://127.0.0.1/token")
    monkeypatch.setenv("CONSOLE_GATEWAY_CLIENT_SECRET", "synthetic-client-secret")
    _, _, _, reads, searches = catalog
    assert read(catalog).status_code == 200
    assert reads[0].headers["authorization"] == "Bearer opaque-user"
    assert searches[0].headers["authorization"] == "Bearer service-only"
    assert searches[0].headers["x-ai-user-token"] == "opaque-user"


def test_failure_responses_are_not_cacheable(catalog):
    client, path, _, _, _ = catalog
    for params, headers in [({"query": "x"}, OP), ({"limit": 99}, OP | USER)]:
        response = client.get(path, headers=headers, params=params)
        assert response.status_code >= 400
        assert response.headers["cache-control"] == "no-store"
