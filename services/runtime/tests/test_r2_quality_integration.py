"""Real signed-human Run -> capture -> frozen dataset -> regression -> release."""

from __future__ import annotations

import dataclasses
import uuid

import httpx
import pytest
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime import gateway_client
from runtime.api import auth
from runtime.quality.common import digest


@pytest.fixture
def quality_chain(client, monkeypatch):
    idp = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings,
            auth_required=True,
            runtime_env="dev",
            jwks_url=JWKS_URL,
            jwt_issuer=ISSUER,
            jwt_audience=AUDIENCE,
        ),
    )
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    auth.set_transport_for_tests(idp.transport())
    tenant = "chain-" + uuid.uuid4().hex[:10]
    agent = "chain-" + uuid.uuid4().hex[:10]
    owner = bearer(idp.token({"sub": "alice", "tenant": tenant}))
    admin = bearer(idp.token({"sub": "admin", "tenant": tenant, "realm_access": {"roles": ["platform-admin"]}}))
    body = {
        "agent_id": agent,
        "version": "1",
        "tenant_id": tenant,
        "system_prompt": "public test",
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {"tools": [], "skills": [], "data_class": "public"},
    }
    response = client.post("/admin/agents", json=body, headers=admin)
    assert response.status_code == 201, response.text
    response = client.post(
        f"/admin/agents/{agent}/versions/1/publish", headers=admin, json={"rollout_percent": 0, "rollout_allowlist": ["human:alice"]}
    )
    assert response.status_code == 200, response.text

    # A quality regression child Run now passes fresh selected admission first
    # (P1-A / C-SEL-12); this product-shaped gateway echoes the requested
    # subject/agent binding and allows the read-only PDP decision.
    def gateway(request):
        if request.url.path == "/authz/check":
            return httpx.Response(200, json={"decision": "allow", "reason": None})
        assert request.url.path == "/capabilities"
        params = request.url.params
        from runtime.quality import tool_evidence

        spec = tool_evidence.LOCAL_TOOLS["ticket.get"].model_dump(mode="json")
        return httpx.Response(
            200,
            json={
                "subject": params.get("subject"),
                "agent": params.get("agent"),
                "tools": [spec | {"tenant": tenant, "system": "ticket"}],
            },
        )

    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway))
    yield client, idp, owner, admin, tenant, agent, body
    gateway_client.set_transport_for_tests(None)
    auth.set_transport_for_tests(None)


def build_chain(context):
    client, _, owner, admin, tenant, agent, body = context
    source = client.post(
        "/v1/messages",
        headers=owner,
        json={"agent_id": agent, "agent_version": "1", "messages": [{"role": "user", "content": "public quality sample"}], "stream": False},
    )
    assert source.status_code == 200, source.text
    run_id = source.json()["run_id"]
    run = client.get("/v1/runs/" + run_id, headers=owner)
    assert run.status_code == 200, run.text
    selection = {"run_id": run_id, "fields": ["input", "output"], "expected_last_seq": run.json()["last_seq"]}
    preview = client.post("/v1/quality/captures/preview", json=selection, headers=owner)
    assert preview.status_code == 200, preview.text
    request_id = str(uuid.uuid4())
    capture = client.post(
        "/v1/quality/captures",
        headers=owner,
        json={**selection, "request_id": request_id, "consent": True, "preview_digest": preview.json()["preview_digest"]},
    )
    assert capture.status_code == 200, capture.text
    receipt = client.get("/v1/quality/captures/by-request/" + request_id, headers=owner)
    assert receipt.json() == capture.json()
    dataset = client.post(
        "/v1/quality/datasets",
        headers=owner,
        json={"request_id": str(uuid.uuid4()), "agent_id": agent, "name": "Public baseline", "capture_ids": [capture.json()["capture_id"]]},
    )
    assert dataset.status_code == 201, dataset.text
    dataset = client.post(
        "/v1/quality/datasets/" + dataset.json()["dataset_id"] + "/freeze",
        headers=owner,
        json={"request_id": str(uuid.uuid4()), "expected_revision": 1},
    )
    assert dataset.status_code == 200, dataset.text
    configuration = digest({key: body[key] for key in ("system_prompt", "model_alias", "harness", "config")})
    command = {
        "request_id": str(uuid.uuid4()),
        "dataset_id": dataset.json()["dataset_id"],
        "agent_id": agent,
        "agent_version": "1",
        "expected_config_digest": configuration,
        "consent": True,
    }
    regression = client.post("/v1/quality/regressions", headers=owner, json=command)
    assert regression.status_code == 200, regression.text
    result = regression.json()
    assert result["status"] == "COMPLETED", result
    assert len(result["children"]) == 1
    assert client.post("/v1/quality/regressions", headers=owner, json=command).json()["children"] == result["children"]
    report = client.get("/v1/quality/regressions/" + result["regression_id"] + "/report", headers=owner)
    assert report.status_code == 200, report.text
    assert report.json()["publish_eligible"] is True, report.text
    return result, report.json(), configuration


def test_authoritative_chain_promotes_only_with_bound_report(quality_chain, monkeypatch):
    client, idp, owner, admin, tenant, agent, _ = quality_chain
    result, report, _ = build_chain(quality_chain)
    summary = client.get("/admin/quality/reports/" + result["regression_id"], headers=admin, params={"tenant_id": tenant})
    assert summary.status_code == 200, summary.text
    assert summary.json()["publish_eligible"] is True
    assert not {"owner", "source_run_id", "children", "input", "expected_output"}.intersection(summary.json())
    assert "owner" not in summary.json()["binding"]
    outsider = bearer(idp.token({"sub": "bob", "tenant": tenant}))
    assert client.get("/v1/quality/regressions/" + result["regression_id"] + "/report", headers=outsider).status_code == 404
    monkeypatch.setenv("RUNTIME_QUALITY_GATE", "1")
    path = f"/admin/agents/{agent}/versions/1/rollout"
    assert client.put(path, headers=admin, json={"percent": 100, "allowlist": []}).status_code == 409
    promoted = client.put(path, headers=admin, json={"percent": 100, "allowlist": [], "eval_run_ref": report["report_id"]})
    assert promoted.status_code == 200, promoted.text
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "2")
    rejected = client.put(path, headers=admin, json={"percent": 100, "allowlist": [], "eval_run_ref": report["report_id"]})
    assert rejected.status_code == 409, rejected.text
