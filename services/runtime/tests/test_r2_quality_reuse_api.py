"""Signed HTTP reuse contract, including unavailable and private baselines."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import select
from test_r2_quality_datasets import create, headers
from test_r2_quality_datasets import setup as dataset_setup  # noqa: F401

from runtime.state import db


@pytest.fixture
def setup(dataset_setup):  # noqa: F811 - pytest resolves the imported fixture
    return dataset_setup


def test_reuse_http_draft_has_nullable_policy_and_does_not_write(setup):
    http = setup[0]
    draft = create(setup).json()
    path = "/v1/quality/datasets/" + draft["dataset_id"]
    response = http.get(path + "/compatibility", params={"agent_version": "1"}, headers=headers(setup))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema"] == "quality-dataset-compatibility-v1"
    assert body["status"] == "unavailable" and body["policy_digest"] is None
    assert body["compatible"] is False and body["next_action"] == "resolve_unavailable"
    assert http.get(path, headers=headers(setup)).json() == draft


def test_reuse_http_frozen_ready_still_does_not_create_regression(setup):
    http, _, tenant, agent, _ = setup

    async def configure():
        async with db.SessionLocal() as session:
            row = await session.scalar(
                select(db.AgentVersion).where(
                    db.AgentVersion.tenant_id == tenant, db.AgentVersion.agent_id == agent, db.AgentVersion.version == "1"
                )
            )
            row.config = {"tools": [], "skills": []}
            row.model_alias = "mock"
            row.harness = "mock"
            await session.commit()

    asyncio.run(configure())
    draft = create(setup).json()
    path = "/v1/quality/datasets/" + draft["dataset_id"]
    frozen = http.post(path + "/freeze", headers=headers(setup), json={"request_id": str(uuid.uuid4()), "expected_revision": 1})
    assert frozen.status_code == 200, frozen.text
    response = http.get(path + "/compatibility", params={"agent_version": "1"}, headers=headers(setup))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready" and body["compatible"] is True
    assert body["case_count"] == body["compatible_cases"] == 1
    assert body["next_action"] == "run_regression"
    assert "expected_output" not in body and "report_id" not in body
    assert http.get(path, headers=headers(setup)).json() == frozen.json()
    for credentials in [headers(setup, "bob"), headers(setup, tenant="elsewhere")]:
        assert http.get(path + "/compatibility", params={"agent_version": "1"}, headers=credentials).status_code == 404
    assert http.get(path + "/compatibility", params={"agent_version": "1"}).status_code == 401
    assert http.get(path + "/compatibility", params={"agent_version": ""}, headers=headers(setup)).status_code == 422
