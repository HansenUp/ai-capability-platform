"""Private dataset API: signed identities, immutable capture snapshots and CAS."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, quality_datasets
from runtime.quality import datasets
from runtime.state import db


@pytest.fixture
def setup(client, monkeypatch):
    from runtime.api.quality_capture import QualityCapture

    provider, tenant, agent = IdP(), "qds-" + uuid.uuid4().hex[:12], "qds-" + uuid.uuid4().hex[:12]
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    capture_id = str(uuid.uuid4())

    async def seed():
        async with db.SessionLocal() as session:
            session.add(
                db.AgentVersion(
                    agent_id=agent,
                    version="1",
                    tenant_id=tenant,
                    config={},
                    model_alias="default-chat",
                    system_prompt="",
                    status="published",
                )
            )
            session.add(
                QualityCapture(
                    capture_id=capture_id,
                    tenant_id=tenant,
                    subject="human:alice",
                    agent_id=agent,
                    source_run_id="run_" + uuid.uuid4().hex[:20],
                    source_digest="a" * 64,
                    preview_digest="b" * 64,
                    redaction_policy_version="public-text-v1",
                    input="Sanitized question",
                    expected_output="Sanitized answer",
                    source_binding={},
                    fields=["input", "output"],
                    request_id=str(uuid.uuid4()),
                    request_digest="c" * 64,
                )
            )
            await session.commit()

    asyncio.run(seed())
    app = FastAPI()
    app.include_router(quality_datasets.router)
    with TestClient(app) as http:
        yield http, provider, tenant, agent, capture_id
    auth.set_transport_for_tests(None)


def headers(setup, subject="alice", tenant=None):
    _, provider, own_tenant, _, _ = setup
    return bearer(provider.token({"sub": subject, "tenant": tenant or own_tenant}))


def create(setup, **overrides):
    http, _, _, agent, capture_id = setup
    return http.post(
        "/v1/quality/datasets",
        headers=headers(setup),
        json={"request_id": str(uuid.uuid4()), "agent_id": agent, "name": "Private corpus", "capture_ids": [capture_id], **overrides},
    )


def test_create_freeze_persists_immutable_sanitized_snapshot(setup):
    http, _, tenant, agent, capture_id = setup
    draft = create(setup)
    assert draft.status_code == 201, draft.text
    row = draft.json()
    path = "/v1/quality/datasets/" + row["dataset_id"]
    frozen = http.post(path + "/freeze", headers=headers(setup), json={"request_id": str(uuid.uuid4()), "expected_revision": 1})
    assert frozen.status_code == 200, frozen.text
    final = frozen.json()
    assert final["state"] == "frozen" and final["revision"] == 2 and len(final["dataset_digest"]) == 64
    assert http.get(path, headers=headers(setup)).json() == final
    rejected = http.put(
        path,
        headers=headers(setup),
        json={"request_id": str(uuid.uuid4()), "expected_revision": 2, "name": "Overwrite", "capture_ids": [capture_id]},
    )
    assert rejected.status_code == 409

    async def inspect():
        async with db.SessionLocal() as session:
            stored = await session.get(datasets.QualityDataset, row["dataset_id"])
            assert stored.tenant_id == tenant and stored.agent_id == agent
            assert stored.frozen_cases[0]["input"] == "Sanitized question"
            assert stored.frozen_cases[0]["redaction_policy_version"] == "public-text-v1"
            assert datasets.frozen_digest(stored, stored.frozen_cases) == final["dataset_digest"]
            audits = (await session.scalars(select(db.Audit).where(db.Audit.tenant_id == tenant))).all()
            assert len(audits) == 2
            assert "Sanitized question" not in str([a.detail for a in audits])

    asyncio.run(inspect())


def test_owner_tenant_and_capture_boundaries(setup):
    http, _, _, _, capture_id = setup
    row = create(setup).json()
    path = "/v1/quality/datasets/" + row["dataset_id"]
    for credentials in (headers(setup, "bob"), headers(setup, tenant="elsewhere")):
        assert http.get(path, headers=credentials).status_code == 404
        assert (
            http.post(path + "/freeze", headers=credentials, json={"request_id": str(uuid.uuid4()), "expected_revision": 1}).status_code
            == 404
        )
    assert http.get("/v1/quality/datasets", headers=headers(setup, "bob"), params={"agent_id": setup[3]}).json() == {"items": []}
    wrong_owner = http.post(
        "/v1/quality/datasets",
        headers=headers(setup, "bob"),
        json={"request_id": str(uuid.uuid4()), "agent_id": setup[3], "name": "stolen", "capture_ids": [capture_id]},
    )
    assert wrong_owner.status_code == 404
    assert "Sanitized question" not in wrong_owner.text


def test_idempotency_same_key_conflicting_payload_and_scoped_actions(setup):
    http = setup[0]
    request_id = str(uuid.uuid4())
    first = create(setup, request_id=request_id)
    again = create(setup, request_id=request_id)
    assert first.json() == again.json()
    assert create(setup, request_id=request_id, name="different").status_code == 409
    path = "/v1/quality/datasets/" + first.json()["dataset_id"]
    body = {"request_id": request_id, "expected_revision": 1}
    frozen = http.post(path + "/freeze", headers=headers(setup), json=body)
    assert frozen.status_code == 200
    assert http.post(path + "/freeze", headers=headers(setup), json=body).json() == frozen.json()
    assert http.post(path + "/freeze", headers=headers(setup), json=body | {"expected_revision": 2}).status_code == 409


def test_cas_stale_edit_and_freeze_are_rejected(setup):
    http, _, _, _, capture_id = setup
    row = create(setup).json()
    path = "/v1/quality/datasets/" + row["dataset_id"]
    body = {"request_id": str(uuid.uuid4()), "expected_revision": 1, "name": "New", "capture_ids": [capture_id]}
    edited = http.put(path, headers=headers(setup), json=body)
    assert edited.status_code == 200 and edited.json()["revision"] == 2
    assert http.put(path, headers=headers(setup), json=body | {"request_id": str(uuid.uuid4())}).status_code == 409
    assert (
        http.post(path + "/freeze", headers=headers(setup), json={"request_id": str(uuid.uuid4()), "expected_revision": 1}).status_code
        == 409
    )


def test_empty_freeze_duplicate_selection_and_validation_private(setup):
    http, _, _, _, capture_id = setup
    row = create(setup, capture_ids=[]).json()
    assert (
        http.post(
            "/v1/quality/datasets/" + row["dataset_id"] + "/freeze",
            headers=headers(setup),
            json={"request_id": str(uuid.uuid4()), "expected_revision": 1},
        ).status_code
        == 409
    )
    assert create(setup, capture_ids=[capture_id, capture_id]).status_code == 422
    result = create(setup, name="secret-never-echo" * 20)
    assert result.status_code == 422 and "secret-never-echo" not in result.text
    assert result.headers["Cache-Control"] == "no-store"
    assert result.headers["Vary"] == "Authorization"
    result = http.post(
        "/v1/quality/datasets/" + row["dataset_id"] + "/freeze",
        headers=headers(setup),
        json={"request_id": str(uuid.uuid4()), "expected_revision": True},
    )
    assert result.status_code == 422


def test_concurrent_edit_cas_has_single_winner(setup):
    http, _, _, _, capture_id = setup
    row = create(setup).json()
    path = "/v1/quality/datasets/" + row["dataset_id"]
    credentials = headers(setup)

    def edit(name):
        return http.put(
            path,
            headers=credentials,
            json={"request_id": str(uuid.uuid4()), "expected_revision": 1, "name": name, "capture_ids": [capture_id]},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as workers:
        statuses = list(workers.map(edit, ["one", "two"]))
    assert sorted(statuses) == [200, 409]
    assert http.get(path, headers=credentials).json()["revision"] == 2


def test_current_agent_revoke_blocks_read_and_idempotent_replay(setup, monkeypatch):
    from runtime.api.agent_access import AgentAccess

    http, _, tenant, agent, _ = setup
    request_id = str(uuid.uuid4())
    row = create(setup, request_id=request_id).json()
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")

    async def revoke():
        async with db.SessionLocal() as session:
            session.add(AgentAccess(tenant_id=tenant, agent_id=agent, groups=[], roles=[], allowlist=["human:bob"]))
            await session.commit()

    asyncio.run(revoke())
    assert http.get("/v1/quality/datasets/" + row["dataset_id"], headers=headers(setup)).status_code == 404
    assert create(setup, request_id=request_id).status_code == 404


def test_missing_capture_does_not_mutate_draft(setup):
    http, _, _, agent, _ = setup
    row = create(setup).json()
    path = "/v1/quality/datasets/" + row["dataset_id"]
    result = http.put(
        path,
        headers=headers(setup),
        json={"request_id": str(uuid.uuid4()), "expected_revision": 1, "name": "Do not write", "capture_ids": [str(uuid.uuid4())]},
    )
    assert result.status_code == 404
    assert http.get(path, headers=headers(setup)).json() == row
    result = http.post(
        "/v1/quality/datasets",
        headers=headers(setup),
        json={"request_id": str(uuid.uuid4()), "agent_id": agent, "name": "No client source", "capture_ids": [], "tenant_id": "elsewhere"},
    )
    assert result.status_code == 422 and "elsewhere" not in result.text


def test_concurrent_create_retry_returns_one_dataset_without_orphans(setup):
    http, _, tenant, agent, capture_id = setup
    body = {"request_id": str(uuid.uuid4()), "agent_id": agent, "name": "One corpus", "capture_ids": [capture_id]}
    credentials = headers(setup)

    def submit(_):
        return http.post("/v1/quality/datasets", headers=credentials, json=body)

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(submit, range(2)))
    assert [r.status_code for r in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()

    async def count():
        async with db.SessionLocal() as session:
            rows = (await session.scalars(select(datasets.QualityDataset).where(datasets.QualityDataset.tenant_id == tenant))).all()
            assert len(rows) == 1

    asyncio.run(count())


def test_request_receipt_is_read_only_owned_and_action_scoped(setup):
    http = setup[0]
    request_id = str(uuid.uuid4())
    result = create(setup, request_id=request_id).json()
    path = "/v1/quality/datasets/requests/" + request_id
    receipt = http.get(path, params={"action": "create"}, headers=headers(setup))
    assert receipt.status_code == 200 and receipt.json() == result
    assert receipt.headers["Cache-Control"] == "no-store"
    assert http.get(path, params={"action": "edit"}, headers=headers(setup)).status_code == 404
    assert http.get(path, params={"action": "create"}, headers=headers(setup, "bob")).status_code == 404
    assert http.get(path, params={"action": "create"}, headers=headers(setup, tenant="other")).status_code == 404
