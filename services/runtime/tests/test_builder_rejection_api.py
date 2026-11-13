"""Real HTTP failure boundary; completion is substituted, never model evidence."""
import hashlib
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from ai_contract.builder_context_transport import HEADER, make_context_header
from runtime.api import builder_planner as api
from runtime.api.auth import Principal, current_principal
from runtime.execution import builder_planner as planner
from runtime.execution.builder_failure import rejected_plan_evidence


@pytest.fixture
def rejection_endpoint(monkeypatch):
    from runtime.api.audit import AuditMiddleware
    from runtime.main import app

    monkeypatch.setenv("RUNTIME_BUILDER_PLANNER", "1")
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "32" * 32)
    monkeypatch.setattr(api.auth, "settings", replace(api.auth.settings, runtime_env="dev", auth_required=True))
    async def no_audit(*args, **kwargs):
        pass
    monkeypatch.setattr(AuditMiddleware, "_record", no_audit)
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[current_principal] = lambda: Principal(
        subject="human:rejection-reader", tenant_id="rejection-tenant", auth_method="user",
        token="synthetic-current-human")  # noqa: S106 - synthetic test identity
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def request_body():
    caps = {"protocol": "builder-planning-context-v1", "query": "公开介绍",
            **{key: {"status": "unsupported", "items": []} for key in ("tools", "skills", "resources", "models")},
            "complete": False, "selection_is_authorization": False}
    caps["context_digest"] = hashlib.sha256(planner.canonical(caps).encode()).hexdigest()
    return planner.PlanInput(message="创建公开介绍助手。", capabilities=caps).model_dump(mode="json")


def install_rejection(monkeypatch, change=None):
    async def complete(body):
        digest = hashlib.sha256(planner.canonical(body.model_dump(mode="json")).encode()).hexdigest()
        exc = planner.PlannerError("BUILDER_PATCH_INVALID", "synthetic-sensitive-provider-message")
        exc.failure_evidence = rejected_plan_evidence(code=exc.code, input_digest=digest,
            raw_native="synthetic-sensitive-native-output",
            inference_evidence={"model_selection": "qwen2.5-14b", "planning_policy": "builder-typed-patch-v4",
                                "input_tokens": 123, "output_tokens": 7}).model_dump(mode="json")
        if change:
            change(exc.failure_evidence)
        raise exc
    monkeypatch.setattr(planner, "complete", complete)


def post(client):
    body = request_body()
    proof = make_context_header(body, tenant="rejection-tenant", subject="human:rejection-reader", session_id="a" * 64)
    return client.post("/v1/builder/plan", json=body, headers={HEADER: proof})


def test_failed_http_receipt_is_scoped_and_non_executable(rejection_endpoint, monkeypatch):
    install_rejection(monkeypatch)
    response = post(rejection_endpoint)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    detail = response.json()["detail"]
    envelope = detail["failure_evidence"]
    assert envelope["tenant_id"] == "rejection-tenant"
    assert envelope["subject"] == "human:rejection-reader"
    assert envelope["context_session_id"] == "a" * 64
    assert envelope["context_origin"] == "console_signed_snapshot"
    rejected = envelope["rejected"]
    assert rejected["code"] == detail["code"] == "BUILDER_PATCH_INVALID"
    assert rejected["state"] == "failed" and rejected["decision"] == "unavailable"
    assert rejected["confirmable"] is False and rejected["executes_actions"] is False
    assert rejected["usage"] == {"input_tokens": 123, "output_tokens": 7}
    assert rejected["raw_output_sha256"] == hashlib.sha256(b"synthetic-sensitive-native-output").hexdigest()
    assert "synthetic-sensitive" not in response.text


@pytest.mark.parametrize("change", [
    lambda d: d.update(input_digest="0" * 64),
    lambda d: d.update(code="BUILDER_CONTEXT_EXCEEDED"),
    lambda d: d.update(raw_output="synthetic-sensitive-native-output"),
    lambda d: d.update(proposal_action_id="must-never-confirm"),
    lambda d: d.update(confirmable=True),
    lambda d: d.update(confirmable=0),
    lambda d: d.update(executes_actions=0),
    lambda d: d.update(failure_stage="provider-private-message"),
    lambda d: d.update(usage={"input_tokens": True, "output_tokens": 7}),
])
def test_unbound_or_extra_failure_metadata_is_discarded(rejection_endpoint, monkeypatch, change):
    install_rejection(monkeypatch, change)
    response = post(rejection_endpoint)
    assert response.status_code == 503
    assert "failure_evidence" not in response.json()["detail"]
    assert "synthetic-sensitive" not in response.text
    assert "must-never-confirm" not in response.text


@pytest.mark.parametrize("native,expected", [
    ("RAG_GENERATIVE_TIMEOUT", "BUILDER_INFERENCE_TIMEOUT"),
    ("RAG_GENERATIVE_CANCELLED", "BUILDER_INFERENCE_CANCELLED"),
    ("RAG_GENERATIVE_MODEL_INVALID", "BUILDER_MODEL_UNAVAILABLE"),
    ("RAG_GENERATIVE_MODEL_UNAVAILABLE", "BUILDER_MODEL_UNAVAILABLE"),
    ("private-unknown-error", "BUILDER_PLAN_UNAVAILABLE"),
])
def test_native_failure_codes_have_fixed_explanations(rejection_endpoint, monkeypatch, native, expected):
    async def complete(body):
        raise planner.model.GenerativeModelError(native, "synthetic-sensitive-provider-message")
    monkeypatch.setattr(planner, "complete", complete)
    response = post(rejection_endpoint)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == expected
    assert "synthetic-sensitive" not in response.text
    assert "private-unknown-error" not in response.text
