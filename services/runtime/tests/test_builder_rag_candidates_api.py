"""Real reader HTTP boundary, with an empty catalog substitute and no model."""
import asyncio
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from runtime.api import builder_rag_candidates as api
from runtime.api import builder_rag_profiles
from runtime.api.auth import Principal, current_principal


@pytest.fixture
def candidate_endpoint(monkeypatch):
    from runtime.api.audit import AuditMiddleware
    from runtime.main import app
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(builder_rag_profiles.factory.ingestion.auth, "settings",
        replace(builder_rag_profiles.factory.ingestion.auth.settings, runtime_env="dev", auth_required=True))
    calls = []
    async def catalog(session, principal, limit):
        calls.append((principal.subject, limit))
        return {"items": []}
    async def no_audit(*args, **kwargs):
        pass
    monkeypatch.setattr(builder_rag_profiles.factory, "catalog", catalog)
    monkeypatch.setattr(AuditMiddleware, "_record", no_audit)
    previous = dict(app.dependency_overrides)
    identity = {"value": Principal(subject="human:candidate-reader", tenant_id="candidate-tenant",
        auth_method="user", token="synthetic-current-human")}  # noqa: S106 - synthetic test identity
    app.dependency_overrides[current_principal] = lambda: identity["value"]
    client = TestClient(app)
    try:
        yield client, calls, identity
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_registered_reader_has_current_identity_and_explicit_unavailable_modes(candidate_endpoint):
    client, calls, _ = candidate_endpoint
    response = client.get("/v1/builder/rag/candidate-profiles")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["items"] == [] and len(body["unavailable"]) == 2
    assert body["complete"] is False and body["selection_is_authorization"] is False
    assert body["evidence"]["subject"] == "human:candidate-reader"
    assert body["evidence"]["tenant_id"] == "candidate-tenant"
    assert body["evidence"]["executes_actions"] is False
    assert calls == [("human:candidate-reader", 1)]


@pytest.mark.parametrize("changes", [
    {"subject": "agent:other"}, {"auth_method": "service"}, {"token": None},
    {"actor": "app:other", "client_id": "actual"},
])
def test_reader_rejects_non_current_human_before_catalog(candidate_endpoint, changes):
    client, calls, identity = candidate_endpoint
    identity["value"] = replace(identity["value"], **changes)
    assert client.get("/v1/builder/rag/candidate-profiles").status_code == 403
    assert calls == []


def test_reader_rejects_caller_scope_selectors(candidate_endpoint):
    client, calls, _ = candidate_endpoint
    response = client.get("/v1/builder/rag/candidate-profiles?tenant=other&document_id=other")
    assert response.status_code == 422 and calls == []


def test_reader_has_total_wall_budget_and_no_partial_success(candidate_endpoint, monkeypatch):
    client, _, _ = candidate_endpoint
    async def slow(*args):
        await asyncio.sleep(1)
        return {"items": [{"must_not": "be returned"}]}
    original_timeout = asyncio.timeout
    monkeypatch.setattr(api.candidates, "collect", slow)
    monkeypatch.setattr(api.asyncio, "timeout", lambda _: original_timeout(0.01))
    response = client.get("/v1/builder/rag/candidate-profiles")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "RAG_CANDIDATES_TIMEOUT"
    assert "items" not in response.json()
