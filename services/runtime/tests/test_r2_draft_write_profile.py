"""Synthetic write admission preserves the real policy/approval boundary."""

from __future__ import annotations

import dataclasses
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP

from ai_contract import RiskLevel, RunEventType, RunState
from runtime.api import agent_access, auth
from runtime.execution import draft_tools as tools
from runtime.guard import gate
from runtime.loop import runner, toolbroker
from runtime.state import db
from runtime.state.eventlog import EventLog


@pytest.fixture
def profile(client, monkeypatch):
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_WRITE", "1")
    monkeypatch.setattr(tools, "settings", dataclasses.replace(tools.settings, runtime_env="dev", tool_dispatch="local"))
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, auth_required=True, runtime_env="dev"))
    monkeypatch.setitem(tools.LOCAL_TOOLS, tools.TOOL, tools.LOCAL_TOOLS[tools.TOOL].model_copy(update={"data_class": "public"}))
    return db.AgentVersion(
        tenant_id="default", agent_id="write-" + uuid4().hex[:12], version="1", harness="mock",
        model_alias="mock", system_prompt="", config={
            "tools": [tools.TOOL], "data_class": "public", "draft_tools": {"policy": tools.POLICY},
        },
    )


def test_default_tool_registry_is_internal():
    # Tests must not turn the production/default descriptor public.
    assert tools.LOCAL_TOOLS[tools.TOOL].data_class == "internal"
    assert tools.LOCAL_TOOLS[tools.TOOL].risk_level == RiskLevel.WRITE_HIGH


def test_explicit_profile_requires_public_unchanged_write_descriptor(profile):
    evidence = tools.validate_specs(profile)
    assert evidence["schema"] == tools.SCHEMA
    assert evidence["rules"]["business_effect"] is False
    assert evidence["rules"]["quality"] == "no-inherited-readonly-quality-eligibility"
    assert len(evidence["spec_digest"]) == 64


@pytest.mark.parametrize("change", [
    {"risk_level": RiskLevel.READ}, {"supports_dry_run": False}, {"requires_idempotency_key": False},
    {"data_class": "internal"}, {"capability_id": "cap.other"}, {"input_schema": {}},
])
def test_lowered_or_altered_descriptor_rejected(profile, change):
    with pytest.raises(HTTPException, match="descriptor"):
        tools.validate_specs(profile, [tools.LOCAL_TOOLS[tools.TOOL].model_copy(update=change)])


@pytest.mark.parametrize("patch", [
    {"draft_tools": {"policy": tools.POLICY, "skip_approval": True}},
    {"tools": [tools.TOOL, "mail.send"]}, {"tools": ["mail.send"]},
    {"quality_tools": {"policy": "local-readonly-tools-v1"}},
    {"user_input": True}, {"synthetic_rag": {"document_id": "x"}},
    {"local_generation": {"policy": "locked-local-chat-v1"}}, {"parallel_tool_calls": True},
])
def test_profile_rejects_implicit_extensions(profile, patch):
    profile.config = deepcopy(profile.config) | patch
    with pytest.raises(HTTPException, match="unsupported"):
        tools.bounded(profile)


def test_disabled_profile_and_remote_dispatch_rejected(profile, monkeypatch):
    monkeypatch.delenv("RUNTIME_DRAFT_WRITE")
    with pytest.raises(HTTPException) as exc:
        tools.bounded(profile)
    assert exc.value.status_code == 503
    monkeypatch.setenv("RUNTIME_DRAFT_WRITE", "1")
    monkeypatch.setattr(tools, "settings", dataclasses.replace(tools.settings, tool_dispatch="remote"))
    with pytest.raises(HTTPException) as exc:
        tools.bounded(profile)
    assert exc.value.status_code == 503


@pytest.mark.parametrize("value", [
    None, {}, {"ids": ["T-REAL-1"]}, {"ids": ["T-SYNTHETIC-1"] * 2},
    {"ids": ["T-SYNTHETIC-1"], "notify": True}, {"ids": ["T-SYNTHETIC-1"] * 4},
    {"ids": [123]}, {"ids": ["T-SYNTHETIC-../secret"]},
])
def test_synthetic_namespace_is_explicit(value):
    with pytest.raises(HTTPException):
        tools.validate_input(value)


async def test_profile_preserves_approval_expiry_params_and_policy_deny(profile, monkeypatch):
    # The real gate, rather than an admission helper, decides execution rights.
    def response(request):
        return httpx.Response(200, json={
            "engine": "synthetic", "policy_version": "1",
            "results": [{"decision": "allow", "policy_ids": ["synthetic-write"]}],
        })

    monkeypatch.setattr(gate, "_policy_transport", httpx.MockTransport(response))
    ctx = gate.GateContext(subject="human:alice", agent_id=profile.agent_id, tenant_id="default", run_id="run_synthetic")
    args = {"ids": ["T-SYNTHETIC-1"]}
    tools.validate_input(args)
    spec = tools.LOCAL_TOOLS[tools.TOOL]
    waiting = await gate.evaluate(ctx, spec, args, "call-1")
    assert waiting.decision == "require_approval"
    ctx.approved_call_ids["call-1"] = {
        "params_hash": gate.params_hash(args),
        "expires_at": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(),
    }
    allowed = await gate.evaluate(ctx, spec, args, "call-1")
    assert allowed.decision == "allow"
    assert allowed.idempotency_key == waiting.idempotency_key
    assert (await gate.evaluate(ctx, spec, args, "call-1")).idempotency_key == allowed.idempotency_key
    assert (await gate.evaluate(ctx, spec, {"ids": ["T-SYNTHETIC-2"]}, "call-1")).decision == "require_approval"
    ctx.approved_call_ids["call-1"]["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    assert (await gate.evaluate(ctx, spec, args, "call-1")).decision == "require_approval"
    ctx.approved_call_ids["call-1"]["expires_at"] = (datetime.now(UTC) + timedelta(seconds=60)).isoformat()

    def deny(request):
        return httpx.Response(200, json={
            "engine": "synthetic", "policy_version": "2",
            "results": [{"decision": "deny", "policy_ids": ["revoked"]}],
        })

    monkeypatch.setattr(gate, "_policy_transport", httpx.MockTransport(deny))
    assert (await gate.evaluate(ctx, spec, args, "call-1")).decision == "deny"


async def test_approval_owner_acl_never_infers_stored_roles(profile, monkeypatch):
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    async with db.SessionLocal() as session:
        row = agent_access.AgentAccess(
            tenant_id="default", agent_id=profile.agent_id,
            allowlist=["alice"], roles=[], groups=[],
        )
        session.add(row)
        await session.commit()
        row_id = row.id
    await tools.validate_owner_access(profile, "human:alice")
    async with db.SessionLocal() as session:
        row = await session.get(agent_access.AgentAccess, row_id)
        row.allowlist, row.roles = [], ["developer"]
        await session.commit()
    with pytest.raises(HTTPException) as exc:
        await tools.validate_owner_access(profile, "human:alice")
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException):
        await tools.validate_owner_access(profile, "service:alice")


@pytest.mark.parametrize("decision", ["approved", "rejected", "unknown"])
async def test_actual_broker_keeps_approval_execution_and_unknown_boundary(profile, monkeypatch, decision):
    """Exercise real runner/broker events; local writes never invoke business I/O."""
    provider = IdP()
    monkeypatch.setattr(auth, "settings", dataclasses.replace(
        auth.settings, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE,
    ))
    monkeypatch.setattr(toolbroker, "settings", dataclasses.replace(toolbroker.settings, tool_dispatch="local"))
    auth.set_transport_for_tests(provider.transport())
    token = provider.token({"sub": "alice", "tenant": "default"})
    original = toolbroker._dev_execute
    executed = []

    async def tracked(tool, value, dry_run=False):
        if not dry_run:
            executed.append(value)
            if decision == "unknown":
                raise TimeoutError("synthetic unknown injection")
        return await original(tool, value, dry_run=dry_run)

    monkeypatch.setattr(toolbroker, "_dev_execute", tracked)
    messages = [{"role": "user", "content": '!tool ticket.close_batch {"ids":["T-SYNTHETIC-1"]}'}]
    try:
        principal = dataclasses.replace(auth.principal_from_claims({"sub": "alice", "tenant": "default"}), token=token)
        await tools.validate_current(profile, principal)
        run_id = await runner.create_run(profile, "human:alice", None, initial_messages=messages)
        first = [item async for item in runner.drive(run_id, profile, "human:alice", messages, credential=token)]
        cards = [item for item in first if item.type == "card"]
        assert cards, [item.model_dump(mode="json") for item in first]
        card = cards[0]
        assert executed == []
        async with db.SessionLocal() as session:
            log = EventLog(session)
            await log.append(run_id, RunEventType.TOOL_REJECTED if decision == "rejected" else RunEventType.TOOL_APPROVED, {
                "call_id": card.payload["call_id"], "params_hash": card.payload["params_hash"],
                "approver": "human:bob", "expires_at": (datetime.now(UTC) + timedelta(seconds=60)).isoformat(),
            })
            await log.transition(run_id, RunState.FAILED if decision == "rejected" else RunState.WORKING, decision)
            await session.commit()
        if decision != "rejected":
            _ = [item async for item in runner.drive(run_id, profile, "human:alice", messages, credential=token)]
        async with db.SessionLocal() as session:
            run = await session.get(db.Run, run_id)
            events = await EventLog(session).list(run_id)
        assert len(executed) == (0 if decision == "rejected" else 1)
        assert sum(item.type == RunEventType.TOOL_EXECUTED for item in events) == (1 if decision == "approved" else 0)
        assert run.state == {"approved": "completed", "rejected": "failed", "unknown": "input-required"}[decision]
        if decision == "unknown":
            assert any(item.type == RunEventType.RUN_ERROR and item.payload.get("code") == "UNKNOWN_TOOL_RESULT" for item in events)
    finally:
        auth.set_transport_for_tests(None)
