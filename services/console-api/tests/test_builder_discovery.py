"""Create-context real route/HTTP contracts, without an Agent or any business write."""
from copy import deepcopy

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from console_api import builder_discovery, capability_catalog, resource_mounts, runtime_client

HEADERS = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "local",
           "X-AI-User-Token": "signed-human"}
ITEM = {"kind": "knowledge", "resource_id": "handbook", "version": "1", "sha256": "a" * 64,
        "title": "手册", "media_type": "text/plain", "source": "local-synthetic-versioned", "data_class": "internal"}


@pytest.fixture
def context(monkeypatch):
    state = {"identity_status": 200, "status": 200, "complete": False, "items": [deepcopy(ITEM)],
             "identity": {"protocol": "workbench-v1", "auth_method": "user", "scope_id": "a" * 64,
                          "tenant_id": "local", "subject": "human:alice", "actor": None}}
    identities, calls = [], []

    def identity(request):
        identities.append(request)
        return httpx.Response(state["identity_status"], json=state["identity"])

    def resources(request):
        calls.append(request)
        return httpx.Response(state["status"], json={"protocol": "resource-mounts-v1", "items": state["items"],
                                                    "complete": state["complete"]})

    monkeypatch.setattr(capability_catalog, "_runtime_transport", httpx.MockTransport(identity))
    monkeypatch.setattr(resource_mounts, "_transport", httpx.MockTransport(resources))
    monkeypatch.setattr(runtime_client, "RUNTIME_ADMIN_URL", "http://127.0.0.1:12345")
    app = FastAPI()
    app.include_router(builder_discovery.router)
    with TestClient(app) as client:
        yield client, state, identities, calls


def test_no_saved_agent_needed_and_only_metadata_projected(context):
    client, state, identities, calls = context
    state["items"][0].update(content="secret", subjects=["private"], roles=["admin"])
    response = client.get("/builder/create-context", headers=HEADERS)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["resources"]["items"] == [ITEM]
    assert value["resources"]["status"] == "verified_matches"
    assert value["scope"] == {"type": "create", "terminal_human_required": True, "saved_agent_required": False}
    assert value["subject"] == "human:alice" and value["tenant_id"] == "local"
    assert value["save_revalidation_required"] and not value["selection_is_authorization"]
    assert all(value[key]["status"] == "unsupported" and value[key]["items"] == [] for key in ("models", "tools", "skills"))
    assert response.headers["cache-control"] == "no-store"
    assert calls[0].method == "GET" and calls[0].url.path == "/v1/resources/catalog"
    assert dict(calls[0].url.params) == {"limit": "20"}
    assert identities[0].headers["authorization"] == calls[0].headers["authorization"] == "Bearer signed-human"
    assert "signed-human" not in response.text


@pytest.mark.parametrize("change", [{"subject": "human:bob"}, {"tenant_id": "other"}, {"auth_method": "service"}])
def test_wrong_bound_identity_never_reads_catalog(context, change):
    client, state, _, calls = context
    state["identity"].update(change)
    response = client.get("/builder/create-context", headers=HEADERS)
    assert response.status_code in (403, 502)
    assert response.headers["cache-control"] == "no-store" and calls == []


def test_role_and_missing_or_conflicting_terminal_token_rejected(context):
    client, _, _, calls = context
    assert client.get("/builder/create-context", headers=HEADERS | {"X-Console-Role": "USER"}).status_code == 403
    assert client.get("/builder/create-context", headers={k: v for k, v in HEADERS.items() if k != "X-AI-User-Token"}).status_code == 401
    assert client.get("/builder/create-context", headers=HEADERS | {"Authorization": "Bearer other"}).status_code == 400
    assert calls == []


@pytest.mark.parametrize("query", ["tenant=other", "agent_id=hidden", "limit=1&limit=2", "kind=knowledge&kind=dataset"])
def test_scope_and_duplicate_query_overrides_rejected_before_reads(context, query):
    client, _, identities, calls = context
    response = client.get("/builder/create-context?" + query, headers=HEADERS)
    assert response.status_code == 400 and calls == identities == []


def test_kind_limit_and_empty_result_are_real_bounded_queries(context):
    client, state, _, calls = context
    state["items"] = []
    response = client.get("/builder/create-context?kind=dataset&limit=2", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["resources"]["status"] == "no_verified_matches"
    assert dict(calls[0].url.params) == {"limit": "2", "kind": "dataset"}
    assert not response.json()["complete"]


@pytest.mark.parametrize("items", [[ITEM, ITEM], [ITEM | {"sha256": "bad"}], [ITEM | {"tenant_id": "other"}],
                                  [ITEM | {"kind": "dataset"}], ["bad"]])
def test_bad_upstream_or_wrong_scope_fails_closed(context, items):
    client, state, _, _ = context
    state["items"] = items
    assert client.get("/builder/create-context?kind=knowledge", headers=HEADERS).status_code == 502


def test_revocation_or_unavailable_source_is_not_empty_success(context):
    client, state, _, _ = context
    state["status"] = 403
    assert client.get("/builder/create-context", headers=HEADERS).status_code == 403
    state["status"] = 503
    assert client.get("/builder/create-context", headers=HEADERS).status_code == 503
    state["status"], state["complete"] = 200, True
    assert client.get("/builder/create-context", headers=HEADERS).status_code == 502
