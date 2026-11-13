"""Same-request envelope bridge, current scope and late identity guard."""
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from console_api import builder_quality as bridge


def context(c, monkeypatch, *, corrupt=None, revoke=False):
    tenant, rid = uuid4().hex, str(uuid4())
    headers = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": tenant,
        "X-AI-User-Token": "synthetic-applicability"}
    sid = c.post("/builder/sessions", headers=headers, json={"agent_id": "quality-target", "version": "1"}).json()["session"]["id"]
    binding = {"tenant_id": tenant, "owner": "human:alice", "agent_id": "quality-target", "agent_version": "1"}
    report = {"report_id": "quality:" + rid, "regression_id": rid, "binding": binding, "publish_eligible": False}
    envelope = {"protocol": "owned-quality-applicability-v1", "report": report, "diagnosis": None,
        "server_source_binding": None, "unavailable_reason": "CURRENT_SOURCE_UNAVAILABLE",
        "executes_actions": False, "release_authorized": False}
    if corrupt:
        corrupt(envelope)
    calls, identities = [], []
    async def identity(*_args):
        identities.append(1)
        if revoke and len(identities) >= 3:
            raise HTTPException(403, "identity revoked")
        return "human:alice"
    def remote(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json=deepcopy(envelope) if request.url.path.endswith("/report-applicability") else
            {"regression_id": rid, "binding": binding})
    monkeypatch.setattr(bridge, "_identity", identity)
    monkeypatch.setattr(bridge, "_transport", httpx.MockTransport(remote))
    return headers, f"/builder/sessions/{sid}/quality/regressions/{rid}/report-applicability", calls


def test_unavailable_diagnosis_keeps_exact_original_report_and_never_dispatches_write(c, monkeypatch):
    headers, path, calls = context(c, monkeypatch)
    response = c.get(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["diagnosis"] is None
    assert response.json()["report"]["publish_eligible"] is False
    assert response.json()["release_authorized"] is False
    assert len(calls) == 2 and all(method == "GET" for method, _ in calls)


@pytest.mark.parametrize("corrupt", [
    lambda e: e.update(release_authorized=True),
    lambda e: e.update(protocol="unknown"),
    lambda e: e["report"].update(report_id="quality:other"),
    lambda e: e["report"]["binding"].update(owner="human:foreign"),
    lambda e: e.update(server_source_binding={"unverified": True}),
])
def test_corrupted_envelope_cannot_be_rendered_as_a_verified_diagnosis(c, monkeypatch, corrupt):
    headers, path, _ = context(c, monkeypatch, corrupt=corrupt)
    response = c.get(path, headers=headers)
    assert response.status_code in {404, 502}
    assert "quality-target" not in response.text


def test_late_identity_revocation_discards_remote_report(c, monkeypatch):
    headers, path, calls = context(c, monkeypatch, revoke=True)
    response = c.get(path, headers=headers)
    assert response.status_code == 403
    assert len(calls) == 2
    assert "quality:" not in response.text
