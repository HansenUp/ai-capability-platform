"""Independent HTTP acceptance for saved and legacy execution constraints.

Uses real Console authorization, ORM and preflight; FakeRuntime only records outbound
calls, which must remain absent on every validation rejection.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from console_api.db import Agent, AgentVersion, SessionLocal

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}},
          "required": ["answer"], "additionalProperties": False}
BAD = [
    {"execution_limits": None}, {"execution_limits": True}, {"execution_limits": {"unknown": 2}},
    {"execution_limits": {"max_concurrent_runs": None}}, {"execution_limits": {"max_concurrent_runs": True}},
    {"execution_limits": {"max_concurrent_runs": 0}}, {"execution_limits": {"max_concurrent_runs": 1001}},
    {"context_metering": None}, {"context_metering": True}, {"context_metering": {"unknown": 2}},
    {"context_metering": {"max_input_tokens": None}}, {"context_metering": {"max_input_tokens": True}},
    {"context_metering": {"limits": {"unknown": 5}}}, {"context_metering": {"limits": {"history": False}}},
    {"context_metering": {"limits": None}}, {"context_metering": {"require_complete": "true"}},
    {"output_schema": None}, {"output_schema": True}, {"output_schema": {"type": "string", "unknown": 2}},
    {"output_schema": {}}, {"output_schema": {"type": "object"}},
    {"output_schema": {"type": "string", "$ref": "https://unreachable.invalid/schema"}},
]


@pytest.fixture
def owner():
    token = uuid.uuid4().hex[:12]
    return {"X-Console-User": "execution-owner", "X-Console-Role": "ADMIN", "X-Console-Tenant": "execution-" + token}


def draft(config=None):
    return {"agent_id": "execution-" + uuid.uuid4().hex[:12], "version": "1", "harness": "mock",
            "model_alias": "synthetic-local", "system_prompt": "Return JSON with answer string",
            "config": config or {}}


def rows(c, owner, aid):
    async def read():
        async with SessionLocal() as session:
            agents = list((await session.scalars(select(Agent).where(
                Agent.tenant_id == owner["X-Console-Tenant"], Agent.agent_id == aid))).all())
            versions = list((await session.scalars(select(AgentVersion).where(
                AgentVersion.tenant_id == owner["X-Console-Tenant"], AgentVersion.agent_id == aid))).all())
            return len(agents), [{"version": v.version, "config": v.config, "status": v.status} for v in versions]
    return c.portal.call(read)


@pytest.mark.parametrize("bad", BAD)
def test_invalid_constraints_rejected_before_any_agent_or_version_is_stored(c, runtime, owner, bad):
    body = draft(bad)
    start = len(runtime.calls)
    response = c.post("/agents", headers=owner, json=body)
    assert response.status_code == 422, response.text
    assert "execution constraints invalid" in response.json()["detail"]
    assert rows(c, owner, body["agent_id"]) == (0, [])
    assert runtime.calls[start:] == []


@pytest.mark.parametrize("bad", BAD)
def test_invalid_update_keeps_original_snapshot_and_extensions(c, runtime, owner, bad):
    original = {"custom_extension": {"nested": ["preserve", 3]}, "execution_limits": {"max_concurrent_runs": 2}}
    body = draft(original)
    assert c.post("/agents", headers=owner, json=body).status_code == 201
    start = len(runtime.calls)
    response = c.post("/agents", headers=owner, json=body | {"config": original | bad})
    assert response.status_code == 422, response.text
    assert rows(c, owner, body["agent_id"])[1] == [{"version": "1", "config": original, "status": "draft"}]
    assert runtime.calls[start:] == []


def test_valid_save_readback_preserves_contracts_extensions_and_existing_authorization(c, runtime, owner):
    config = {"tools": [], "execution_limits": {"max_concurrent_runs": 2}, "output_schema": SCHEMA,
              "context_metering": {"max_input_tokens": 1500, "limits": {"system": 500, "history": 900}, "require_complete": True},
              "custom_extension": {"nested": ["keep", {"marker": "opaque-value"}]}}
    body = draft(config)
    saved = c.post("/agents", headers=owner, json=body)
    assert saved.status_code == 201, saved.text
    assert saved.json()["config"] == config
    readback = c.get("/agents", headers=owner)
    assert readback.status_code == 200
    assert next(row for row in readback.json() if row["agent_id"] == body["agent_id"])["config"] == config
    denied = c.post("/agents", headers=owner | {"X-Console-User": "unassigned"}, json=body)
    assert denied.status_code == 403
    foreign = c.get("/agents", headers=owner | {"X-Console-Tenant": "other-tenant"})
    assert foreign.status_code == 200 and not any(row["agent_id"] == body["agent_id"] for row in foreign.json())
    forbidden_role = c.post("/agents", headers=owner | {"X-Console-Role": "USER"}, json=draft(config))
    assert forbidden_role.status_code == 403
    assert rows(c, owner, body["agent_id"])[1][0]["config"] == config
    readiness = c.get(f"/agents/{body['agent_id']}/versions/1/debug-readiness", headers=owner)
    assert readiness.status_code == 200 and readiness.json()["configuration_valid"] is True
    assert readiness.json()["runtime_validation"] == "not_checked"


@pytest.mark.parametrize("bad", BAD)
def test_legacy_invalid_snapshot_publish_is_rejected_before_any_runtime_call_and_preflight_reports_error(c, runtime, owner, bad):
    body = draft({"custom_extension": {"retain": True}})
    assert c.post("/agents", headers=owner, json=body).status_code == 201
    async def legacy_write():
        async with SessionLocal() as session:
            row = await session.scalar(select(AgentVersion).where(
                AgentVersion.tenant_id == owner["X-Console-Tenant"], AgentVersion.agent_id == body["agent_id"],
                AgentVersion.version == "1"))
            assert row is not None
            row.config = body["config"] | bad
            await session.commit()
    c.portal.call(legacy_write)
    start = len(runtime.calls)
    publish = c.post(f"/agents/{body['agent_id']}/versions/1/publish", headers=owner, json={"eval_passed": True})
    assert publish.status_code == 409, publish.text
    assert "execution constraints invalid" in publish.json()["detail"]
    assert runtime.calls[start:] == []
    readiness = c.get(f"/agents/{body['agent_id']}/versions/1/debug-readiness", headers=owner)
    assert readiness.status_code == 200
    value = readiness.json()
    assert value["configuration_valid"] is False
    assert any(issue["code"] == "execution_constraints_invalid" and issue["severity"] == "error" for issue in value["issues"])
    batch = c.post("/agents/preflight", headers=owner, json={"items": [{"agent_id": body["agent_id"], "version": "1"}]})
    assert batch.status_code == 200
    assert batch.json()["items"][0]["readiness"]["configuration_valid"] is False
    assert runtime.calls[start:] == []
    stored = rows(c, owner, body["agent_id"])[1][0]
    assert stored == {"version": "1", "config": body["config"] | bad, "status": "draft"}
    stranger = owner | {"X-Console-User": "unassigned"}
    assert c.post(f"/agents/{body['agent_id']}/versions/1/publish", headers=stranger, json={"eval_passed": True}).status_code == 403
    assert c.get(f"/agents/{body['agent_id']}/versions/1/debug-readiness", headers=stranger).status_code == 404
