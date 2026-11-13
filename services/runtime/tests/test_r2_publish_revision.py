"""Independent actual-API CAS regression; local signed users and temporary SQLite."""

from __future__ import annotations

import asyncio
import dataclasses
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime import model_versions
from runtime.api import auth
from runtime.state.db import AgentVersion, SessionLocal


@pytest.fixture
def publisher(client, monkeypatch):
    idp = IdP()
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE),
    )
    auth.set_transport_for_tests(idp.transport())
    tenant = "cas-" + uuid.uuid4().hex[:8]
    headers = bearer(idp.token({"sub": "release-reviewer", "tenant": tenant, "realm_access": {"roles": ["platform-admin"]}}))
    aid = "publish-cas-" + uuid.uuid4().hex[:12]
    body = {
        "agent_id": aid,
        "version": "1",
        "tenant_id": tenant,
        "model_alias": "mock-original",
        "harness": "mock",
        "system_prompt": "synthetic review",
        "config": {"tools": ["echo"], "marker": "original"},
    }
    assert client.post("/admin/agents", headers=headers, json=body).status_code == 201
    path = f"/admin/agents/{aid}/versions/1/publish?tenant_id={tenant}"
    try:
        yield client, headers, body, path
    finally:
        auth.set_transport_for_tests(None)


def read_snapshot(client, aid):
    async def read():
        async with SessionLocal() as session:
            row = await session.scalar(select(AgentVersion).where(AgentVersion.agent_id == aid, AgentVersion.version == "1"))
            assert row is not None
            return {"status": row.status, "config": row.config, "model_alias": row.model_alias, "revision": row.revision}

    return client.portal.call(read)


@pytest.mark.parametrize("change", ["config", "model_alias", "both"])
def test_draft_changed_while_publish_validation_waits_cannot_be_published(publisher, monkeypatch, change):
    client, headers, body, path = publisher
    entered, release = threading.Event(), asyncio.Event()

    async def paused_validation(*args, **kwargs):
        entered.set()
        await release.wait()
        return model_versions.ExecutionPlan("not_applicable", {})

    monkeypatch.setattr(model_versions, "validate_publish", paused_validation)
    updated = dict(body)
    if change in {"config", "both"}:
        updated["config"] = {"tools": ["echo"], "marker": "saved-during-publish"}
    if change in {"model_alias", "both"}:
        updated["model_alias"] = "mock-new-draft-version"
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, path, headers=headers, json={"eval_passed": True})
        try:
            assert entered.wait(5), "publisher did not reach validation boundary"
            saved = client.post("/admin/agents", headers=headers, json=updated)
            assert saved.status_code == 201, saved.text
        finally:
            client.portal.call(release.set)
        response = pending.result(timeout=10)
    assert response.status_code == 409, response.text
    snapshot = read_snapshot(client, body["agent_id"])
    assert snapshot["status"] == "draft"
    assert snapshot["config"] == updated["config"] and snapshot["model_alias"] == updated["model_alias"]
    assert snapshot["revision"] == 2


async def _no_wait_validation(*args, **kwargs):
    return model_versions.ExecutionPlan("not_applicable", {})


def test_late_draft_commit_cannot_overwrite_a_successfully_published_snapshot(publisher, monkeypatch):
    client, headers, body, path = publisher
    entered, release = threading.Event(), asyncio.Event()
    original_commit = AsyncSession.commit

    async def delayed_draft_commit(session):
        if any(
            isinstance(row, AgentVersion)
            and row.agent_id == body["agent_id"]
            and row.status == "draft"
            and row.config.get("marker") == "late-writer"
            for row in session.dirty
        ):
            entered.set()
            await release.wait()
        await original_commit(session)

    monkeypatch.setattr(AsyncSession, "commit", delayed_draft_commit)
    monkeypatch.setattr(model_versions, "validate_publish", _no_wait_validation)
    updated = body | {"model_alias": "late-mutable-alias", "config": {"tools": ["echo"], "marker": "late-writer"}}
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, "/admin/agents", headers=headers, json=updated)
        try:
            assert entered.wait(5), "draft update did not reach commit boundary"
            published = client.post(path, headers=headers, json={"eval_passed": True})
            assert published.status_code == 200, published.text
        finally:
            client.portal.call(release.set)
        response = pending.result(timeout=10)
    assert response.status_code == 409, response.text
    snapshot = read_snapshot(client, body["agent_id"])
    assert snapshot["status"] == "published"
    assert snapshot["model_alias"] == body["model_alias"] and snapshot["config"] == body["config"]
    assert snapshot["revision"] == 2
