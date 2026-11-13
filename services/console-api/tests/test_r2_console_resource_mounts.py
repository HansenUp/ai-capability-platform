"""Console resource mount bridge: operator identity, exact-version validation, no credential upgrade."""

import json
from copy import deepcopy

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from test_prototype_capability_catalog import OP, USER, catalog  # noqa: F401

from console_api import resource_mounts
from console_api.auth import Operator, Role, require

MOUNT = {"kind": "knowledge", "resource_id": "handbook", "version": "1", "sha256": "b" * 64}
ITEM = MOUNT | {"title": "合成手册", "media_type": "text/plain", "source": "local-synthetic-versioned", "data_class": "internal"}


@pytest.fixture
def resources(catalog, monkeypatch, c):  # noqa: F811
    _, path, identity_state, identity_reads, _ = catalog
    state = {
        "status": 200,
        "items": [ITEM | {"content": "must-not-propagate", "subjects": ["private"]}],
        "resources": [deepcopy(ITEM)],
        "complete": False,
        "change_draft": False,
    }
    calls = []
    name = path.split("/")[2]

    def source(request):
        calls.append(request)
        if state["change_draft"]:
            assert c.post("/agents", headers=OP, json={"agent_id": name, "version": "1", "config": {"updated": True}}).status_code == 201
        return httpx.Response(
            state["status"],
            json={
                "protocol": "resource-mounts-v1",
                "items": state["items"],
                "resources": state["resources"],
                "complete": state["complete"],
                "checked_at": "2026-11-05T00:00:00Z",
            },
        )

    monkeypatch.setattr(resource_mounts, "_transport", httpx.MockTransport(source))
    app = FastAPI()
    app.include_router(resource_mounts.router)

    @app.post("/validate-config")
    async def validate_config(request: Request, body: dict, op: Operator = Depends(require(Role.ADMIN))):
        token = await resource_mounts.validate_config(body, op, request)
        return {"has_user_token": token == USER["X-AI-User-Token"] if token else False}

    with TestClient(app) as client:
        yield client, path.replace("capability-catalog", "resource-catalog"), state, calls, identity_state, identity_reads


def test_resource_catalog_binds_saved_agent_and_current_human_without_content_leaks(resources):
    client, path, _, calls, _, identities = resources
    response = client.get(path, headers=OP | USER)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["subject"] == "human:alice" and value["tenant_id"] == "default"
    assert len(value["config_digest"]) == 64
    assert value["items"] == [ITEM]
    assert value["complete"] is False
    assert response.headers["cache-control"] == "no-store"
    assert calls[0].headers["authorization"] == identities[0].headers["authorization"] == "Bearer opaque-user"
    assert calls[0].url.path == "/v1/resources/catalog"
    assert dict(calls[0].url.params) == {"limit": "20"}


@pytest.mark.parametrize("identity", [{"subject": "human:other"}, {"tenant_id": "other"}, {"actor": "human:other"}])
def test_wrong_human_or_tenant_never_reads_resource_source(resources, identity):
    client, path, _, calls, state, _ = resources
    state["identity"].update(identity)
    assert client.get(path, headers=OP | USER).status_code == 403
    assert calls == []


def test_source_failure_is_not_an_empty_or_verified_catalog(resources):
    client, path, state, *_ = resources
    state["status"] = 503
    assert client.get(path, headers=OP | USER).status_code == 503
    state["status"], state["complete"] = 200, True
    assert client.get(path, headers=OP | USER).status_code == 502


def test_unauthorized_assignment_and_query_scope_override_rejected(resources):
    client, path, _, calls, *_ = resources
    assert client.get(path, headers=OP | USER | {"X-Console-User": "outsider"}).status_code == 403
    assert client.get(path, headers=OP | USER, params={"tenant": "other"}).status_code == 400
    assert client.get(path, headers=OP | USER, params=[("limit", "1"), ("limit", "2")]).status_code == 400
    assert calls == []


def test_validate_config_checks_exact_supplied_references_with_same_user_token(resources):
    client, _, _, calls, *_ = resources
    response = client.post("/validate-config", headers=OP | USER, json={"resource_mounts": [MOUNT], "extension": {"retained": True}})
    assert response.status_code == 200 and response.json() == {"has_user_token": True}
    assert json.loads(calls[0].content) == {"mounts": [MOUNT]}
    assert calls[0].headers["authorization"] == "Bearer opaque-user"
    assert calls[0].url.path == "/v1/resources/validate"


@pytest.mark.parametrize("value", [[], [ITEM | {"sha256": "c" * 64}], [ITEM | {"version": "latest"}]])
def test_source_must_validate_exact_count_and_frozen_version(resources, value):
    client, _, state, *_ = resources
    state["resources"] = value
    assert client.post("/validate-config", headers=OP | USER, json={"resource_mounts": [MOUNT]}).status_code == 502


def test_revoked_reference_and_missing_user_credentials_never_save_success(resources):
    client, _, state, calls, *_ = resources
    state["status"] = 409
    assert client.post("/validate-config", headers=OP | USER, json={"resource_mounts": [MOUNT]}).status_code == 409
    size = len(calls)
    assert client.post("/validate-config", headers=OP, json={"resource_mounts": [MOUNT]}).status_code == 401
    assert len(calls) == size


def test_legacy_config_does_not_request_resource_identity_or_source(resources):
    client, _, _, calls, _, identities = resources
    assert client.post("/validate-config", headers=OP, json={"tools": ["echo"]}).json() == {"has_user_token": False}
    assert calls == identities == []


def test_saved_source_change_during_catalog_read_rejected(resources):
    client, path, state, *_ = resources
    state["change_draft"] = True
    assert client.get(path, headers=OP | USER).status_code == 409
