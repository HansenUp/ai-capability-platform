"""Real signed package/resolve/publish/Runner/ToolBroker; scripted 0 LLM.

Dedicated process-local fixture uses actual Gateway Skill HTTP handlers with its
explicit dev service identity mode. It is not production JWT or NL qualification.
No assembler/load_locked/Broker/materializer/sandbox patch is used.
"""

import asyncio
import dataclasses
import hashlib
import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from test_s9c_helpers import SKILL_MD, Signer, build, tgz, write_jwks

from capability_gateway import config as gateway_config
from capability_gateway import state
from capability_gateway.catalog import MemoryCatalog
from capability_gateway.main import app as gateway_app
from capability_gateway.skill_repo import MemorySkillRepo, SkillEvent, SkillVersion, now
from capability_gateway.skill_store import FsStore
from runtime import gateway_client
from runtime.api import admin
from runtime.loop import toolbroker
from runtime.skills import store


@pytest.fixture
def signed_formal(tmp_path, monkeypatch):
    # Keep this small fixture result inline using the existing configuration knob.
    # No tool execution, assembly or signed loading function is replaced.
    monkeypatch.setattr(toolbroker, "settings", dataclasses.replace(toolbroker.settings, tool_result_offload_tokens=4096))
    signer = Signer()
    files, manifest_sha = build(signer, sandbox="none")
    package = tgz(files)
    manifest = json.loads(files["manifest.json"])
    monkeypatch.setenv("SKILLS_DIR", str(tmp_path / "materialized"))
    monkeypatch.setenv("SKILL_TRUST_KEYS_FILE", str(write_jwks(tmp_path / "trust.json", signer)))
    monkeypatch.setenv("SKILL_REVOCATION_TTL_S", "0")
    monkeypatch.setattr(gateway_config, "KEYCLOAK_TOKEN_URL", None)
    monkeypatch.setattr(gateway_config, "GATEWAY_ADMIN_TOKEN", "isolated-test-admin")
    repo = MemorySkillRepo()
    objects = FsStore(str(tmp_path / "objects"))
    monkeypatch.setattr(state, "skills", repo)
    monkeypatch.setattr(state, "skill_store", objects)
    monkeypatch.setattr(state, "catalog", MemoryCatalog())
    record = SkillVersion(
        name="demo-skill",
        version="1.0.0",
        tenant="default",
        status="listed",
        manifest=manifest,
        manifest_sha256=manifest_sha,
        source_key="source",
        source_sha256=hashlib.sha256(package).hexdigest(),
        package_key="package",
        package_sha256=hashlib.sha256(package).hexdigest(),
        submitted_by="fixture",
        listed_at=now(),
    )

    async def seed():
        await objects.put("package", package)
        await repo.create(
            record, SkillEvent(name=record.name, version=record.version, event="fixture_initialized", actor="test", detail={})
        )

    asyncio.run(seed())
    gateway_client.set_transport_for_tests(httpx.ASGITransport(app=gateway_app))
    monkeypatch.setattr(admin, "settings", dataclasses.replace(admin.settings, tool_dispatch="gateway"))
    local = tmp_path / "skills/demo-skill"
    local.mkdir(parents=True)
    (local / "SKILL.md").write_bytes(b"UNSIGNED-LOCAL-DECOY")
    monkeypatch.chdir(tmp_path)
    store.revocations.reset()
    yield SimpleNamespace(signer=signer, sha=manifest_sha, record=record, repo=repo, objects=objects, path=tmp_path)
    gateway_client.set_transport_for_tests(None)
    store.revocations.reset()


def create(client, *, tools=None, tenant="default"):
    agent = "signed-formal-" + uuid.uuid4().hex[:10]
    r = client.post(
        "/admin/agents",
        json={
            "agent_id": agent,
            "version": "1",
            "tenant_id": tenant,
            "harness": "mock",
            "config": {
                "tools": ["ticket.search"] if tools is None else tools,
                "skills": [{"name": "demo-skill", "version": "1.0.0"}],
                "skills_mode": "progressive",
            },
        },
    )
    assert r.status_code == 201, r.text
    return agent


def publish(client, agent):
    return client.post(f"/admin/agents/{agent}/versions/1/publish", json={"eval_passed": True})


def execute(client, agent):
    response = client.post(
        "/v1/messages", json={"agent_id": agent, "messages": [{"role": "user", "content": '!tool load_skill {"name":"demo-skill"}'}]}
    )
    assert response.status_code == 200, response.text
    rid = response.headers["x-run-id"]
    # Fully consume the normal message stream before reading durable actual events.
    list(response.iter_lines())
    events = client.get(f"/v1/runs/{rid}/events").json()
    return rid, events


def test_normal_publish_runner_broker_consumes_real_signed_content(client, signed_formal, record_property):
    agent = create(client)
    result = publish(client, agent)
    assert result.status_code == 200, result.text
    expected = {"name": "demo-skill", "version": "1.0.0", "manifest_sha256": signed_formal.sha}
    assert result.json()["skills_lock"] == [expected]
    run_id, events = execute(client, agent)
    assembled = next(e["payload"] for e in events if e["type"] == "context.assembled")
    assert assembled["skills_lock"] == [expected] and assembled["skills_mode"] == "progressive"
    requested = [e for e in events if e["type"] == "tool.requested"]
    assert len(requested) == 1 and requested[0]["payload"]["tool"] == "load_skill"
    result = next(e["payload"] for e in events if e["type"] == "tool.result")
    assert result["status"] == "ok" and result["output"]["content"] == SKILL_MD
    assert "UNSIGNED-LOCAL-DECOY" not in json.dumps(events)
    assert result["skill"]["manifest_sha256"] == signed_formal.sha
    assert result["skill"]["sha256"] == hashlib.sha256(SKILL_MD.encode()).hexdigest()
    assert result["data_class"] == "internal"
    assert (signed_formal.path / "materialized/demo-skill/1.0.0/SKILL.md").read_text() == SKILL_MD
    record_property("actual_run_id", run_id)
    record_property("actual_agent_id", agent)
    record_property("signed_manifest_sha256", signed_formal.sha)
    record_property("actual_skill_result", json.dumps(result, ensure_ascii=False))
    record_property("execution_mode", "normal published messages; actual Runner/Broker; scripted MockHarness, not NL/LLM")


def test_missing_dependency_actual_resolve_blocks_publish(client, signed_formal, record_property):
    agent = create(client, tools=[])
    response = publish(client, agent)
    assert response.status_code == 409, response.text
    assert "capability_not_granted" in response.text
    record_property("actual_publish_rejection", response.text)
    assert not (signed_formal.path / "materialized").exists()


def test_actual_revocation_blocks_existing_published_run_without_unsigned_fallback(client, signed_formal, record_property):
    agent = create(client)
    assert publish(client, agent).status_code == 200
    _, first = execute(client, agent)
    assert any(e["type"] == "tool.result" and e["payload"]["status"] == "ok" for e in first)

    async def revoke():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway_app), base_url="http://gateway") as remote:
            response = await remote.post(
                "/skills/demo-skill/versions/1.0.0/revoke",
                headers={"X-Gateway-Admin-Token": "isolated-test-admin", "X-AI-Tenant": "default", "X-AI-Subject": "human:test-admin"},
                json={"reason": "isolated real revocation test"},
            )
            assert response.status_code == 200, response.text

    asyncio.run(revoke())
    store.revocations.reset()
    run_id, events = execute(client, agent)
    assert not any(e["type"] == "tool.requested" for e in events)
    assert "SKILL_REVOKED" in json.dumps(events)
    record_property("actual_rejected_run_id", run_id)
    record_property(
        "actual_failure_events", json.dumps([e for e in events if e["type"] in {"run.failed", "run.state", "error"}], ensure_ascii=False)
    )
    assert "BODY-MARKER" not in json.dumps(events)
    assert "UNSIGNED-LOCAL-DECOY" not in json.dumps(events)


def test_untrusted_signature_fails_before_harness_and_no_local_fallback(client, signed_formal, record_property):
    agent = create(client)
    assert publish(client, agent).status_code == 200
    write_jwks(signed_formal.path / "trust.json", Signer())
    run_id, events = execute(client, agent)
    assert not any(e["type"] in {"model.request", "tool.requested", "tool.result"} for e in events)
    assert "SKILL_VERIFY_FAILED" in json.dumps(events)
    record_property("actual_rejected_run_id", run_id)
    record_property(
        "actual_failure_events", json.dumps([e for e in events if e["type"] in {"run.failed", "run.state", "error"}], ensure_ascii=False)
    )
    assert "BODY-MARKER" not in json.dumps(events)
    assert "UNSIGNED-LOCAL-DECOY" not in json.dumps(events)


def test_actual_resolver_rejects_foreign_target_tenant(client, signed_formal, record_property):
    agent = create(client, tenant="foreign-tenant")
    response = publish(client, agent)
    assert response.status_code == 409, response.text
    assert "skill_tenant_mismatch" in response.text
    record_property("actual_publish_rejection", response.text)
    assert not (signed_formal.path / "materialized").exists()
