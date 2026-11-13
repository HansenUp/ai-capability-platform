"""Signed HTTP ownership and single-current-report orchestration; no real model."""
from test_auth import bearer
from test_r2_quality_report import setup as setup

from runtime.quality import report


def test_owned_envelope_uses_one_current_report_without_claiming_diagnostic_authority(setup, monkeypatch):
    client, _, _, _, owner, row = setup
    original = report.build
    calls = []
    async def counted(*args, **kwargs):
        calls.append(1)
        return await original(*args, **kwargs)
    monkeypatch.setattr(report, "build", counted)
    response = client.get("/v1/quality/regressions/" + row["regression_id"] + "/report-applicability", headers=owner)
    assert response.status_code == 200, response.text
    value = response.json()
    assert len(calls) == 1
    assert value["protocol"] == "owned-quality-applicability-v1"
    assert value["report"]["regression_id"] == row["regression_id"]
    assert value["report"]["selected_count"] == 1
    assert value["release_authorized"] is False and value["executes_actions"] is False
    assert value["diagnosis"] is None and value["server_source_binding"] is None
    assert value["unavailable_reason"]  # non-RAG fixture is never fabricated into a precise RAG diagnosis
    assert response.headers["cache-control"] == "no-store"


def test_foreign_and_anonymous_cannot_obtain_or_trigger_report_recomputation(setup, monkeypatch):
    client, provider, tenant, _, _, row = setup
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("Unauthorized report computation")
    monkeypatch.setattr(report, "build", forbidden)
    path = "/v1/quality/regressions/" + row["regression_id"] + "/report-applicability"
    for claims in ({"tenant": tenant, "sub": "other"}, {"tenant": "other-tenant", "sub": "alice"}):
        response = client.get(path, headers=bearer(provider.token(claims)))
        assert response.status_code == 404 and "report_id" not in response.text
    assert client.get(path).status_code == 401
