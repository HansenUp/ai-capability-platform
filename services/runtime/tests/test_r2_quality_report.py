"""Formal report recomputation from real model-free child Runs and faulted evidence."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, quality_regressions, quality_reports
from runtime.quality import common, datasets, regression, report
from runtime.state import db


@pytest.fixture
def setup(client, monkeypatch):
    provider, tenant, agent_id = IdP(), "qr-" + uuid.uuid4().hex[:12], "qr-" + uuid.uuid4().hex[:12]
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    dataset_id, case_id = str(uuid.uuid4()), str(uuid.uuid4())

    async def seed():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=tenant,
                harness="mock",
                model_alias="default-chat",
                system_prompt="",
                config={"tools": [], "skills": [], "data_class": "public"},
                status="published",
                rollout_percent=0,
                rollout_allowlist=["human:alice"],
            )
            session.add(agent)
            cases = [
                {
                    "case_id": case_id,
                    "capture_id": case_id,
                    "capture_digest": "a" * 64,
                    "source_digest": "b" * 64,
                    "input": "Quality hello",
                    "expected_output": "[mock:0 skills/1 tools] 你说：Quality hello",
                    "redaction_policy_version": "public-text-pii-v1",
                }
            ]
            dataset = datasets.QualityDataset(
                dataset_id=dataset_id,
                tenant_id=tenant,
                subject="human:alice",
                agent_id=agent_id,
                name="Private",
                state="frozen",
                revision=2,
                capture_ids=[case_id],
                frozen_cases=cases,
            )
            dataset.dataset_digest = datasets.frozen_digest(dataset, cases)
            session.add(dataset)
            await session.flush()
            digest = common.config_digest(agent)
            await session.commit()
            return digest

    digest = asyncio.run(seed())
    app = FastAPI()
    app.include_router(quality_regressions.router)
    app.include_router(quality_reports.router)
    app.include_router(quality_reports.admin_router)
    with TestClient(app) as http:
        owner = bearer(provider.token({"tenant": tenant, "sub": "alice"}))
        body = {
            "request_id": str(uuid.uuid4()),
            "dataset_id": dataset_id,
            "agent_id": agent_id,
            "agent_version": "1",
            "expected_config_digest": digest,
            "consent": True,
        }
        started = http.post("/v1/quality/regressions", headers=owner, json=body)
        assert started.status_code == 200, started.text
        value = started.json()
        assert value["status"] == "COMPLETED", value
        yield http, provider, tenant, agent_id, owner, value
    auth.set_transport_for_tests(None)


def read(setup):
    http, _, _, _, owner, value = setup
    return http.get("/v1/quality/regressions/" + value["regression_id"] + "/report", headers=owner)


def test_complete_evidence_passes_and_admin_summary_does_not_disclose_private_identifiers(setup):
    http, provider, tenant, _, _, regression_view = setup
    result = read(setup)
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    value = result.json()
    assert value["status"] == "COMPLETED" and value["publish_eligible"] is True and value["reasons"] == []
    assert value["selected_count"] == value["verified_count"] == value["passed_count"] == 1
    headers = bearer(provider.token({"tenant": tenant, "sub": "operator", "realm_access": {"roles": ["platform-admin"]}}))
    minimal = http.get("/admin/quality/reports/" + regression_view["regression_id"], params={"tenant_id": tenant}, headers=headers)
    assert minimal.status_code == 200 and minimal.json()["publish_eligible"] is True
    serialized = minimal.text
    assert "human:alice" not in serialized and "Quality hello" not in serialized
    assert regression_view["children"][0]["run_id"] not in serialized
    assert "dataset_id" not in minimal.json()["binding"]


@pytest.mark.parametrize("subject,tenant,admin", [("bob", None, False), ("alice", "foreign", False), ("bob", None, True)])
def test_owner_report_never_expands_to_admin_or_foreign_identity(setup, subject, tenant, admin):
    http, provider, own_tenant, _, _, value = setup
    claims = {"tenant": tenant or own_tenant, "sub": subject}
    if admin:
        claims["realm_access"] = {"roles": ["platform-admin"]}
    response = http.get("/v1/quality/regressions/" + value["regression_id"] + "/report", headers=bearer(provider.token(claims)))
    assert response.status_code == 404 and "Quality hello" not in response.text


def test_admin_summary_still_requires_same_tenant_and_role(setup):
    http, provider, tenant, _, owner, value = setup
    path = "/admin/quality/reports/" + value["regression_id"]
    assert http.get(path, params={"tenant_id": tenant}, headers=owner).status_code == 403
    other = bearer(provider.token({"tenant": "foreign", "realm_access": {"roles": ["platform-admin"]}}))
    assert http.get(path, params={"tenant_id": tenant}, headers=other).status_code == 404


@pytest.mark.parametrize("fault", ["output", "gap", "snapshot", "dataset", "cancelled", "partial", "missing", "policy"])
def test_changed_or_incomplete_authority_never_passes(setup, monkeypatch, fault):
    _, _, tenant, agent_id, _, value = setup

    async def corrupt():
        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, value["regression_id"])
            if fault in {"cancelled", "partial"}:
                row.status = "CANCELLED" if fault == "cancelled" else "STOPPED_PARTIAL"
            elif fault == "snapshot":
                agent = await session.scalar(
                    select(db.AgentVersion).where(db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == agent_id)
                )
                agent.system_prompt = "changed"
            elif fault == "dataset":
                dataset = await session.get(datasets.QualityDataset, row.dataset_id)
                dataset.frozen_cases = [{**dataset.frozen_cases[0], "input": "tampered"}]
            else:
                child = await session.scalar(
                    select(regression.QualityRegressionChild).where(regression.QualityRegressionChild.regression_id == row.regression_id)
                )
                if fault == "missing":
                    await session.delete(child)
                elif fault in {"output", "gap"}:
                    event = await session.scalar(
                        select(db.RunEventRow).where(db.RunEventRow.run_id == child.run_id, db.RunEventRow.type == "model.response")
                    )
                    if fault == "gap":
                        await session.delete(event)
                    else:
                        event.payload = {**event.payload, "text": "incorrect"}
            await session.commit()

    asyncio.run(corrupt())
    if fault == "policy":
        monkeypatch.setenv("QUALITY_MIN_ITEMS", "2")
    response = read(setup)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["publish_eligible"] is False and value["reasons"]
    if fault in {"gap", "missing", "dataset"}:
        assert value["pass_rate"] is None


def test_release_uses_database_report_not_upload_flag_and_rechecks_owner_acl(setup, monkeypatch):
    _, _, tenant, agent_id, _, value = setup

    async def verify():
        from runtime.api.agent_access import AgentAccess

        async with db.SessionLocal() as session:
            agent = await session.scalar(
                select(db.AgentVersion).where(db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == agent_id)
            )
            assert await report.check_release(session, agent, "quality:" + value["regression_id"]) is None
            assert await report.check_release(session, agent, "quality:" + str(uuid.uuid4()))
            assert await report.check_release(session, agent, "flag:true")
            session.add(AgentAccess(tenant_id=tenant, agent_id=agent_id, groups=["private"], roles=[], allowlist=[]))
            await session.commit()
        monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
        async with db.SessionLocal() as session:
            agent = await session.scalar(
                select(db.AgentVersion).where(db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == agent_id)
            )
            reason = await report.check_release(session, agent, "quality:" + value["regression_id"])
            assert "AUTHORIZATION" in reason

    asyncio.run(verify())


@pytest.mark.parametrize(
    "name,bad", [("QUALITY_MIN_ITEMS", "0"), ("QUALITY_MIN_ITEMS", "x"), ("QUALITY_MIN_PASS_RATE", "nan"), ("QUALITY_MIN_PASS_RATE", "1.1")]
)
def test_invalid_server_policy_is_unavailable(monkeypatch, name, bad):
    from fastapi import HTTPException

    monkeypatch.setenv(name, bad)
    with pytest.raises(HTTPException) as exc:
        report.policy()
    assert exc.value.status_code == 503
