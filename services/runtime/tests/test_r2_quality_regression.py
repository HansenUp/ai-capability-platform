"""Real model-free Run execution, immutable bindings and no-replay recovery."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from runtime.api import quality_regressions as api
from runtime.api.auth import Principal, current_principal
from runtime.quality import common, datasets, regression
from runtime.state import db

OWNER = Principal("human:quality-owner", tenant_id="quality-regression", auth_method="user", token="synthetic-test")  # noqa: S106


@pytest.fixture
async def context(client):
    agent_id = "quality-" + uuid4().hex[:12]
    dataset_id = str(uuid4())
    cases = [
        {
            "case_id": str(uuid4()),
            "capture_id": str(uuid4()),
            "capture_digest": "a" * 64,
            "source_digest": "b" * 64,
            "redaction_policy_version": "public-text-pii-v1",
            "input": "hello",
            "expected_output": "[mock:0 skills/1 tools] 你说：hello",
        }
    ]
    async with db.SessionLocal() as session:
        agent = db.AgentVersion(
            agent_id=agent_id,
            version="1",
            tenant_id=OWNER.tenant_id,
            harness="mock",
            model_alias="mock",
            system_prompt="synthetic",
            config={"tools": [], "skills": []},
            status="published",
            rollout_percent=0,
            rollout_allowlist=[OWNER.subject],
        )
        session.add(agent)
        await session.flush()
        config_digest = common.config_digest(agent)
        dataset = datasets.QualityDataset(
            dataset_id=dataset_id,
            tenant_id=OWNER.tenant_id,
            subject=OWNER.subject,
            agent_id=agent_id,
            name="private",
            state="frozen",
            revision=2,
            capture_ids=[cases[0]["capture_id"]],
            frozen_cases=cases,
        )
        dataset.dataset_digest = datasets.frozen_digest(dataset, cases)
        session.add(dataset)
        await session.commit()
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[current_principal] = lambda: OWNER
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://quality.test") as http:
        yield (
            http,
            app,
            {
                "request_id": str(uuid4()),
                "dataset_id": dataset_id,
                "agent_id": agent_id,
                "agent_version": "1",
                "expected_config_digest": config_digest,
                "consent": True,
            },
        )


async def test_real_run_and_idempotent_read_only_recovery(context):
    http, _, body = context
    first = await http.post("/v1/quality/regressions", json=body)
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["status"] == "COMPLETED", result
    assert result["summary"] == {"selected_count": 1, "verified_count": 1, "passed_count": 1, "pass_rate": 1.0}
    child_id = result["children"][0]["run_id"]
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, child_id)
        assert not run.durable and run.state == "completed"
        assert await session.get(db.RunInput, child_id) is not None
    repeated = await http.post("/v1/quality/regressions", json=body)
    assert repeated.json()["children"][0]["run_id"] == child_id
    receipt = await http.get("/v1/quality/regressions/by-request/" + body["request_id"])
    assert receipt.status_code == 200 and receipt.json()["regression_id"] == result["regression_id"]
    conflict = await http.post("/v1/quality/regressions", json=body | {"expected_config_digest": "f" * 64})
    assert conflict.status_code == 409


async def test_owner_and_tenant_cannot_observe_receipts(context):
    http, app, body = context
    result = (await http.post("/v1/quality/regressions", json=body)).json()
    for principal in (replace(OWNER, subject="human:other"), replace(OWNER, tenant_id="other")):
        app.dependency_overrides[current_principal] = lambda principal=principal: principal
        assert (await http.get("/v1/quality/regressions/" + result["regression_id"])).status_code == 404
        assert (await http.get("/v1/quality/regressions/by-request/" + body["request_id"])).status_code == 404


async def test_unknown_execution_is_not_replayed_or_bypassed(context, monkeypatch):
    http, _, body = context
    calls = 0

    async def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("lost execution response")
        yield  # pragma: no cover

    monkeypatch.setattr(api.runner, "drive", interrupted)
    result = (await http.post("/v1/quality/regressions", json=body)).json()
    assert result["status"] == "UNKNOWN", result
    run_id = result["children"][0]["run_id"]
    for _ in range(2):
        again = await http.get("/v1/quality/regressions/" + result["regression_id"])
        assert again.json()["children"][0]["run_id"] == run_id
        await http.post("/v1/quality/regressions", json=body)
    assert calls == 1
    bypass = await http.post("/v1/quality/regressions", json=body | {"request_id": str(uuid4())})
    assert bypass.status_code == 409


async def test_candidate_change_and_nonpublic_config_refused(context):
    http, _, body = context
    assert (await http.post("/v1/quality/regressions", json=body | {"expected_config_digest": "0" * 64})).status_code == 409
    async with db.SessionLocal() as session:
        agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == body["agent_id"]))
        agent.config = {"tools": [], "data_class": "confidential"}
        await session.commit()
    assert (await http.post("/v1/quality/regressions", json=body)).status_code == 409


async def test_tampered_event_invalidates_evidence(context):
    http, _, body = context
    result = (await http.post("/v1/quality/regressions", json=body)).json()
    run_id = result["children"][0]["run_id"]
    async with db.SessionLocal() as session:
        created = await session.get(db.RunEventRow, (run_id, 1))
        created.payload = created.payload | {"rollout": "unrelated-run"}
        await session.commit()
    observed = (await http.get("/v1/quality/regressions/" + result["regression_id"])).json()
    assert observed["summary"]["pass_rate"] is None
    assert observed["children"][0]["verdict"] == "not_verifiable"


async def test_cancel_unknown_run_and_keep_incomplete_denominator(context, monkeypatch):
    http, _, body = context

    async def interrupted(*args, **kwargs):
        raise RuntimeError("interrupted")
        yield  # pragma: no cover

    monkeypatch.setattr(api.runner, "drive", interrupted)
    result = (await http.post("/v1/quality/regressions", json=body)).json()
    response = await http.post("/v1/quality/regressions/" + result["regression_id"] + "/cancel")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CANCELLED"
    assert response.json()["summary"]["selected_count"] == 1
    assert response.json()["summary"]["pass_rate"] is None


async def test_consent_and_private_validation(context):
    http, _, body = context
    response = await http.post("/v1/quality/regressions", json=body | {"consent": 1, "secret": "must-not-echo"})
    assert response.status_code == 422
    assert "must-not-echo" not in response.text
    assert response.headers["cache-control"] == "no-store"
    async with db.SessionLocal() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(regression.QualityRegression)
                .where(regression.QualityRegression.request_id == body["request_id"])
            )
            == 0
        )


async def test_first_admission_refusal_has_no_child_run(context):
    http, _, body = context
    async with db.SessionLocal() as session:
        agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == body["agent_id"]))
        agent.config = agent.config | {"execution_limits": {"max_concurrent_runs": 1}}
        body["expected_config_digest"] = common.config_digest(agent)
        session.add(
            db.Run(
                run_id="run_" + uuid4().hex[:20],
                tenant_id=OWNER.tenant_id,
                subject=OWNER.subject,
                agent_id=agent.agent_id,
                agent_version=agent.version,
                model_alias="mock",
                state="submitted",
                last_seq=0,
            )
        )
        await session.commit()
    response = await http.post("/v1/quality/regressions", json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "REJECTED_NO_EFFECT"
    async with db.SessionLocal() as session:
        assert await session.get(db.Run, result["children"][0]["run_id"]) is None
    assert result["summary"]["pass_rate"] is None


async def test_second_admission_refusal_keeps_partial_evidence(context, monkeypatch):
    from runtime.execution.concurrency import ConcurrencyLimitExceeded

    http, _, body = context
    async with db.SessionLocal() as session:
        dataset = await session.get(datasets.QualityDataset, body["dataset_id"])
        case = dataset.frozen_cases[0]
        dataset.frozen_cases = [case, case | {"case_id": str(uuid4()), "capture_id": str(uuid4())}]
        dataset.dataset_digest = datasets.frozen_digest(dataset, dataset.frozen_cases)
        await session.commit()
    original = api.runner.persist_run
    calls = 0

    async def refuse_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ConcurrencyLimitExceeded(1, 1)
        return await original(*args, **kwargs)

    monkeypatch.setattr(api.runner, "persist_run", refuse_second)
    result = (await http.post("/v1/quality/regressions", json=body)).json()
    assert result["status"] == "STOPPED_PARTIAL", result
    assert result["summary"]["selected_count"] == 2 and result["summary"]["verified_count"] == 1
    assert result["summary"]["pass_rate"] is None
    assert calls == 2
    await http.post("/v1/quality/regressions", json=body)
    assert calls == 2


async def test_concurrent_same_request_dispatches_once(context):
    http, _, body = context
    responses = await asyncio.gather(*(http.post("/v1/quality/regressions", json=body) for _ in range(2)))
    assert all(response.status_code == 200 for response in responses), [response.text for response in responses]
    results = [response.json() for response in responses]
    assert results[0]["regression_id"] == results[1]["regression_id"]
    assert results[0]["children"][0]["run_id"] == results[1]["children"][0]["run_id"]
    async with db.SessionLocal() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(regression.QualityRegressionChild)
                .where(regression.QualityRegressionChild.regression_id == results[0]["regression_id"])
            )
            == 1
        )
