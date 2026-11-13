"""Signed mode binding and one-shot real draft HTTP receipts."""

from __future__ import annotations

from sqlalchemy import select
from test_r2_draft_debug import (
    body,
    debug_client,  # noqa: F401
    evidence,
    headers,
)

from runtime import draft_execution
from runtime.harness import registry
from runtime.harness.mock import MockHarness
from runtime.state import db


def test_real_mode_executes_without_publishing_and_cannot_replay(debug_client, client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    http, provider = debug_client
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"]["config"] = {"tools": []}
    request = body(**request)
    credentials = headers(provider)
    response = http.post("/v1/draft-debug/attempts", headers=credentials, json=request)
    assert response.status_code == 200, response.text
    prepared = response.json()
    assert prepared["execution_mode"] == "local_real" and prepared["formal_run"] is False
    path = "/v1/draft-debug/attempts/" + prepared["attempt_id"]
    started = http.post(path + "/execute", headers=credentials, json=evidence(prepared))
    assert started.status_code == 200, started.text
    result = started.json()
    assert result["status"] == "COMMITTED" and result["result"]["run_state"] == "completed"
    assert result["result"]["run_id"].startswith("run_")
    assert http.post(path + "/execute", headers=credentials, json=evidence(prepared)).status_code == 409

    async def inspect():
        async with db.SessionLocal() as session:
            versions = (await session.scalars(select(db.AgentVersion).where(db.AgentVersion.agent_id == "unpublished-source"))).all()
            assert versions == []
            created = await session.get(db.RunEventRow, (result["result"]["run_id"], 1))
            assert created.payload["rollout"] == "isolated-draft:" + prepared["attempt_id"]

    client.portal.call(inspect)


def test_real_mode_requires_its_own_console_signature(debug_client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    http, provider = debug_client
    request = body(mock_override=False)
    request["execution_mode"] = "local_real"
    response = http.post("/v1/draft-debug/attempts", headers=headers(provider), json=request)
    assert response.status_code == 403


def test_unknown_receipt_preserves_real_run_for_observation(debug_client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    http, provider = debug_client
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"]["config"] = {"tools": []}
    request = body(**request)
    credentials = headers(provider)
    response = http.post("/v1/draft-debug/attempts", headers=credentials, json=request)
    assert response.status_code == 200, response.text
    prepared = response.json()
    original = draft_execution.execute

    async def lost_reply(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic lost reply")

    monkeypatch.setattr(draft_execution, "execute", lost_reply)
    path = "/v1/draft-debug/attempts/" + prepared["attempt_id"]
    result = http.post(path + "/execute", headers=credentials, json=evidence(prepared)).json()
    assert result["status"] == "FAILED_UNKNOWN"
    assert result["execution_mode"] == "local_real" and result["result"]["run_id"].startswith("run_")
    assert http.get(path, headers=credentials).json()["result"]["run_id"] == result["result"]["run_id"]
    assert http.post(path + "/execute", headers=credentials, json=evidence(result)).status_code == 409


def test_revoked_real_stream_is_denied_before_headers_and_legacy_case_is_rejected(debug_client, monkeypatch):  # noqa: F811
    from runtime.api import agent_access

    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    http, provider = debug_client
    request = body(execution_mode="local_real", mock_override=False)
    request["snapshot"]["config"] = {"tools": []}
    request = body(**request)
    credentials = headers(provider)
    prepared = http.post("/v1/draft-debug/attempts", headers=credentials, json=request).json()
    path = "/v1/draft-debug/attempts/" + prepared["attempt_id"]
    result = http.post(path + "/execute", headers=credentials, json=evidence(prepared)).json()
    assert result["status"] == "COMMITTED"
    assert (
        http.post(
            path + "/case",
            headers=credentials,
            json={
                "fingerprint": result["fingerprint"],
                "revision": result["revision"],
                "label": "synthetic",
                "confirm": True,
            },
        ).status_code
        == 409
    )

    async def denied(*_args):
        return False

    monkeypatch.setattr(agent_access, "allowed", denied)
    assert http.get(path + "/stream", headers=credentials).status_code == 403
