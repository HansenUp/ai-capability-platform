"""Independent Console CAS regression at real API/ORM and Runtime synchronization boundaries."""

from __future__ import annotations

import asyncio
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from console_api import runtime_client, tenant_governance
from console_api.db import Agent, AgentVersion, SessionLocal


@pytest.fixture
def candidate(c):
    headers = {"X-Console-User": "candidate-owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": "console-cas-" + uuid.uuid4().hex[:9]}
    body = {
        "agent_id": "console-cas-" + uuid.uuid4().hex[:10],
        "version": "1",
        "system_prompt": "synthetic frozen input",
        "model_alias": "mock-original",
        "harness": "mock",
        "config": {"tools": ["echo"], "marker": "original"},
    }
    response = c.post("/agents", headers=headers, json=body)
    assert response.status_code == 201, response.text
    # A stale write must never become a way around existing assignment/tenant checks.
    denied = c.post("/agents", headers=headers | {"X-Console-User": "not-assigned"}, json=body | {"model_alias": "unauthorized"})
    assert denied.status_code == 403
    return c, headers, body, f"/agents/{body['agent_id']}/versions/1/publish"


def snapshot(c, headers, aid):
    async def read():
        async with SessionLocal() as session:
            row = await session.scalar(
                select(AgentVersion).where(
                    AgentVersion.tenant_id == headers["X-Console-Tenant"], AgentVersion.agent_id == aid, AgentVersion.version == "1"
                )
            )
            assert row is not None
            return {"status": row.status, "config": row.config, "model_alias": row.model_alias, "revision": row.revision}

    return c.portal.call(read)


def pushed_snapshots(runtime, aid, start):
    return [
        body for method, path, body in runtime.calls[start:] if method == "POST" and path == "/admin/agents" and body.get("agent_id") == aid
    ]


@pytest.mark.parametrize("change", ["config", "model_alias", "both"])
def test_concurrent_save_during_runtime_sync_never_publishes_different_console_config(candidate, runtime, monkeypatch, change):
    c, headers, original, path = candidate
    entered, release = threading.Event(), asyncio.Event()
    call = runtime_client.call

    async def paused_call(method, endpoint, **kwargs):
        if method == "POST" and endpoint == "/admin/agents" and kwargs.get("json", {}).get("agent_id") == original["agent_id"]:
            entered.set()
            await release.wait()
        return await call(method, endpoint, **kwargs)

    monkeypatch.setattr(runtime_client, "call", paused_call)
    updated = dict(original)
    if change in {"config", "both"}:
        updated["config"] = {"tools": ["echo"], "marker": "saved-during-runtime-sync"}
    if change in {"model_alias", "both"}:
        updated["model_alias"] = "mock-new-draft-version"
    start = len(runtime.calls)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, path, headers=headers, json={"eval_passed": True})
        try:
            assert entered.wait(5), "publish did not reach Runtime snapshot boundary"
            saved = c.post("/agents", headers=headers, json=updated)
            assert saved.status_code == 201, saved.text
        finally:
            c.portal.call(release.set)
        published = pending.result(timeout=10)
    assert published.status_code == 409, published.text
    detail = str(published.json().get("detail", "")).lower()
    assert "runtime" in detail and ("read" in detail or "核对" in detail), published.text
    current = snapshot(c, headers, original["agent_id"])
    assert current == {"status": "draft", "config": updated["config"], "model_alias": updated["model_alias"], "revision": 2}
    pushes = pushed_snapshots(runtime, original["agent_id"], start)
    assert len(pushes) == 1
    assert pushes[0]["config"] == original["config"] and pushes[0]["model_alias"] == original["model_alias"]
    assert pushes[0]["system_prompt"] == original["system_prompt"]
    assert any(
        method == "POST" and endpoint == f"/admin/agents/{original['agent_id']}/versions/1/publish"
        for method, endpoint, _ in runtime.calls[start:]
    )  # Remote may have committed: no cross-service rollback claim.
    audits = c.get("/audit/search", headers=headers, params={"action": "agent.publish", "object": original["agent_id"] + "@1"})
    assert audits.status_code == 200 and audits.json()["items"] == []


def test_console_late_draft_commit_cannot_overwrite_a_published_snapshot(candidate, runtime, monkeypatch):
    c, headers, original, path = candidate
    entered, release = threading.Event(), asyncio.Event()
    commit = AsyncSession.commit
    quota_checked = []

    async def existing_agent_quota_only(session, op, aid):
        # A normal quota upsert already holds SQLite's database-wide writer lock,
        # preventing this chosen interleaving. Isolate snapshot CAS, not quota behavior:
        # this target is a real existing Agent and this save cannot consume a new slot.
        assert op.tenant == headers["X-Console-Tenant"] and aid == original["agent_id"]
        exists = await session.scalar(select(Agent.id).where(Agent.tenant_id == op.tenant, Agent.agent_id == aid))
        assert exists is not None
        quota_checked.append(aid)

    monkeypatch.setattr(tenant_governance, "enforce_agent_quota", existing_agent_quota_only)

    async def delayed_commit(session):
        if any(
            isinstance(row, AgentVersion)
            and row.tenant_id == headers["X-Console-Tenant"]
            and row.agent_id == original["agent_id"]
            and row.status == "draft"
            and row.config.get("marker") == "late-save"
            for row in session.dirty
        ):
            entered.set()
            await release.wait()
        await commit(session)

    monkeypatch.setattr(AsyncSession, "commit", delayed_commit)
    updated = original | {"model_alias": "late-mutated-alias", "config": {"tools": ["echo"], "marker": "late-save"}}
    start = len(runtime.calls)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, "/agents", headers=headers, json=updated)
        try:
            assert entered.wait(5), "save did not reach its commit boundary"
            published = c.post(path, headers=headers, json={"eval_passed": True})
            assert published.status_code == 200, published.text
        finally:
            c.portal.call(release.set)
        saved = pending.result(timeout=10)
    assert saved.status_code == 409, saved.text
    assert quota_checked == [original["agent_id"]]
    assert snapshot(c, headers, original["agent_id"]) == {
        "status": "published",
        "model_alias": original["model_alias"],
        "config": original["config"],
        "revision": 2,
    }
    pushes = pushed_snapshots(runtime, original["agent_id"], start)
    assert len(pushes) == 1 and pushes[0]["config"] == original["config"] and pushes[0]["model_alias"] == original["model_alias"]
