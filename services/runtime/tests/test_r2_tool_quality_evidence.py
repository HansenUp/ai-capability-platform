"""Real signed authorization and broker-shaped read-only evidence contracts."""

from __future__ import annotations

import asyncio
import dataclasses
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP

from runtime.api import auth
from runtime.guard import gate
from runtime.quality import tool_evidence as tools
from runtime.state import db


@pytest.fixture
def setup(client, monkeypatch):
    provider, agent_id = IdP(), "tq-" + uuid4().hex[:12]
    monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
    monkeypatch.setattr(tools, "settings", dataclasses.replace(tools.settings, runtime_env="dev", tool_dispatch="local"))
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    for name in tools.ALLOWED:
        monkeypatch.setitem(tools.LOCAL_TOOLS, name, tools.LOCAL_TOOLS[name].model_copy(update={"data_class": "public"}))
    auth.set_transport_for_tests(provider.transport())
    allowed = {"value": True}

    def policy(request):
        return httpx.Response(
            200,
            json={
                "engine": "synthetic",
                "policy_version": "1",
                "results": [
                    {
                        "decision": "allow" if allowed["value"] else "deny",
                        "policy_ids": ["read-only"],
                    }
                ],
            },
        )

    # Restore the session baseline rather than disabling policy for later files.
    monkeypatch.setattr(gate, "_policy_transport", httpx.MockTransport(policy))
    # Fresh selected admission before a quality regression child Run now reads the
    # gateway catalog + PDP (P1-A / C-SEL-12). This shared fixture provides the
    # product-shaped gateway answers, echoing the requested subject/agent binding.
    from runtime import gateway_client

    def gateway(request):
        if request.url.path == "/authz/check":
            return httpx.Response(200, json={"decision": "allow", "reason": None})
        assert request.url.path == "/capabilities"
        params = request.url.params
        spec = tools.LOCAL_TOOLS["ticket.get"].model_dump(mode="json")
        return httpx.Response(
            200,
            json={
                "subject": params.get("subject"),
                "agent": params.get("agent"),
                "tools": [spec | {"tenant": "default", "system": "ticket"}],
            },
        )

    gateway_client.set_transport_for_tests(httpx.MockTransport(gateway))
    token = provider.token({"sub": "alice", "tenant": "default"})
    principal = dataclasses.replace(auth.principal_from_claims({"sub": "alice", "tenant": "default"}), token=token)

    async def seed():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id="default",
                model_alias="mock",
                harness="mock",
                system_prompt="",
                config={"tools": ["ticket.get"], "quality_tools": {"policy": tools.POLICY}, "data_class": "public"},
                status="published",
            )
            session.add(agent)
            await session.commit()
            return agent

    agent = asyncio.run(seed())
    yield agent, principal, allowed
    gateway_client.set_transport_for_tests(None)
    auth.set_transport_for_tests(None)


def events(agent, call_id="call-1"):
    args = {"id": "T-SYNTHETIC-1"}
    payloads = [
        ("context.assembled", {"quality_tools": tools.current_binding(agent)}),
        ("tool.requested", {"call_id": call_id, "tool": "ticket.get", "input": args, "risk_level": "read"}),
        (
            "tool.decision",
            {
                "call_id": call_id,
                "decision": "allow",
                "policy_decision_id": "synthetic@1:read",
                "sandbox_level": "read-only",
                "params_hash": gate.params_hash(args),
            },
        ),
        ("tool.executing", {"call_id": call_id, "tool": "ticket.get", "operation_id": None, "params_hash": gate.params_hash(args)}),
        ("tool.executed", {"call_id": call_id, "tool": "ticket.get"}),
        (
            "tool.result",
            {
                "call_id": call_id,
                "status": "ok",
                "output": {"id": "T-SYNTHETIC-1", "status": "closed"},
                "data_class": "public",
                "output_ref": None,
            },
        ),
    ]
    return [SimpleNamespace(type=kind, payload=payload, seq=i) for i, (kind, payload) in enumerate(payloads, 1)]


def test_actual_signed_current_policy_and_call_id_independent_metadata(setup):
    agent, principal, _ = setup

    async def run():
        async with db.SessionLocal() as session:
            one = await tools.validate_run(session, agent, principal, events(agent))
            two = await tools.validate_run(session, agent, principal, events(agent, "random-child-call"))
            assert tools.stable_evidence(one) == tools.stable_evidence(two)
            assert one["call_count"] == 1 and one["schema"] == tools.SCHEMA
            assert "T-SYNTHETIC" not in str(one) and "call-1" not in str(one)
            assert "passed" not in one

    asyncio.run(run())


@pytest.mark.parametrize(
    "mutation",
    [
        "hash",
        "deny",
        "write",
        "offload",
        "order",
        "incomplete",
        "taint",
        "hooks",
        "effective",
        "unknown",
        "schema",
        "nan",
        "wrong-call",
    ],
)
def test_unknown_failed_tainted_incomplete_or_changed_calls_never_capture(setup, mutation):
    agent, _, _ = setup
    rows = events(agent)
    if mutation == "hash":
        rows[2].payload["params_hash"] = "0" * 16
    elif mutation == "deny":
        rows[2].payload["decision"] = "deny"
    elif mutation == "write":
        rows[1].payload["risk_level"] = "write_high"
    elif mutation == "offload":
        rows[-1].payload["output_ref"] = "artifact://not-replayed"
    elif mutation == "order":
        rows[2], rows[3] = rows[3], rows[2]
    elif mutation == "incomplete":
        rows.pop()
    elif mutation == "taint":
        rows[-1].payload["taint"] = ["internal"]
    elif mutation == "hooks":
        rows[-1].payload["hooks"] = []
    elif mutation == "effective":
        rows[1].payload["effective_input"] = {"id": "changed"}
    elif mutation == "unknown":
        rows[-1].type = "tool.unknown"
    elif mutation == "schema":
        rows[1].payload["input"] = {"id": 42}
    elif mutation == "nan":
        rows[-1].payload["output"] = float("nan")
    else:
        rows[-1].payload["call_id"] = "other"
    with pytest.raises(HTTPException) as error:
        tools._trace(agent, rows)
    assert error.value.status_code == 409


def test_current_catalog_schema_or_classification_drift_rejected(setup, monkeypatch):
    agent, _, _ = setup
    rows = events(agent)
    current = tools.LOCAL_TOOLS["ticket.get"]
    monkeypatch.setitem(tools.LOCAL_TOOLS, "ticket.get", current.model_copy(update={"input_schema": {"type": "object"}}))
    with pytest.raises(HTTPException):
        tools._trace(agent, rows)
    monkeypatch.setitem(tools.LOCAL_TOOLS, "ticket.get", current.model_copy(update={"data_class": "internal"}))
    with pytest.raises(HTTPException):
        tools.current_binding(agent)


def test_current_policy_revocation_blocks_existing_good_evidence(setup):
    agent, principal, allowed = setup
    evidence = tools._trace(agent, events(agent))
    allowed["value"] = False
    with pytest.raises(HTTPException) as error:
        asyncio.run(tools.recheck(agent, principal, evidence))
    assert error.value.status_code == 409


def test_missing_identity_and_cross_subject_refused(setup):
    agent, principal, _ = setup
    evidence = tools._trace(agent, events(agent))
    for value in [dataclasses.replace(principal, token=None), dataclasses.replace(principal, subject="human:bob")]:
        with pytest.raises(HTTPException) as error:
            asyncio.run(tools.recheck(agent, value, evidence))
        assert error.value.status_code in {401, 403, 404}


def test_duplicate_call_ids_and_too_many_calls_refused(setup):
    agent, _, _ = setup
    rows = events(agent)
    rows.extend(deepcopy(rows[1:]))
    for seq, row in enumerate(rows, 1):
        row.seq = seq
    with pytest.raises(HTTPException):
        tools._trace(agent, rows)
    rows = events(agent)
    for i in range(tools.MAX_CALLS):
        rows.extend(events(agent, str(i))[1:])
    for seq, row in enumerate(rows, 1):
        row.seq = seq
    with pytest.raises(HTTPException):
        tools._trace(agent, rows)


@pytest.mark.parametrize("change", ["profile", "write", "environment", "dispatch"])
def test_profile_is_explicit_local_read_only(setup, monkeypatch, change):
    agent, _, _ = setup
    if change == "profile":
        agent.config = {**agent.config, "quality_tools": {"policy": "unknown"}}
    elif change == "write":
        agent.config = {**agent.config, "tools": ["ticket.close_batch"]}
    elif change == "environment":
        monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "0")
    else:
        monkeypatch.setattr(tools, "settings", dataclasses.replace(tools.settings, tool_dispatch="gateway"))
    with pytest.raises(HTTPException):
        tools.bounded(agent)


def test_unknown_harness_and_malformed_events_refused(setup):
    agent, _, _ = setup
    rows = events(agent)
    rows[-1].payload = None
    with pytest.raises(HTTPException):
        tools._trace(agent, rows)
    agent.harness = "unknown-native-adapter"
    with pytest.raises(HTTPException):
        tools.bounded(agent)


def test_declared_redline_rechecks_existing_evidence(setup):
    agent, principal, _ = setup
    evidence = tools._trace(agent, events(agent))
    agent.config = {**agent.config, "redlines": {"deny_tools": ["ticket.get"]}}

    async def run():
        async with db.SessionLocal() as session:
            stored = await session.get(db.AgentVersion, agent.id)
            stored.config = agent.config
            await session.commit()
        with pytest.raises(HTTPException):
            await tools.recheck(agent, principal, evidence)

    asyncio.run(run())


async def set_access(agent, *, groups=None, roles=None, allowlist=None):
    from runtime.api.agent_access import AgentAccess

    async with db.SessionLocal() as session:
        session.add(
            AgentAccess(
                tenant_id=agent.tenant_id, agent_id=agent.agent_id, groups=groups or [], roles=roles or [], allowlist=allowlist or []
            )
        )
        await session.commit()


def test_service_report_uses_authoritative_owner_without_jwt_or_role_inference(setup, monkeypatch):
    agent, _, _ = setup
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    evidence = tools._trace(agent, events(agent))
    captured = []

    async def resource_policy(ctx, spec, args, call_id):
        captured.append((ctx.subject, ctx.principal_tenant, ctx.roles, ctx.approved_call_ids))
        return gate.GateResult("allow", "synthetic")

    async def forbidden_jwt(*args, **kwargs):
        raise AssertionError("service report must not manufacture or verify a user token")

    monkeypatch.setattr(gate, "evaluate", resource_policy)
    monkeypatch.setattr(auth, "verify_jwt", forbidden_jwt)
    asyncio.run(tools.recheck(agent, None, evidence, tenant_id=agent.tenant_id, subject="human:alice"))
    assert captured == [("human:alice", agent.tenant_id, (), {})]


@pytest.mark.parametrize(
    "access,ready",
    [
        ({"allowlist": ["human:alice"]}, True),
        ({"allowlist": ["alice"], "groups": ["admins"]}, True),
        ({"allowlist": ["human:bob"]}, False),
        ({"groups": ["admins"]}, False),
        ({"roles": ["TENANT_ADMIN"]}, False),
    ],
)
def test_service_report_current_acl_requires_identity_or_unrestricted(setup, monkeypatch, access, ready):
    agent, _, _ = setup
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    evidence = tools._trace(agent, events(agent))

    async def run():
        await set_access(agent, **access)
        if ready:
            await tools.recheck(agent, None, evidence, tenant_id=agent.tenant_id, subject="human:alice")
        else:
            with pytest.raises(HTTPException) as error:
                await tools.recheck(agent, None, evidence, tenant_id=agent.tenant_id, subject="human:alice")
            assert error.value.status_code == 409

    asyncio.run(run())


@pytest.mark.parametrize("tenant,subject", [(None, None), ("foreign", "human:alice"), ("default", "service:runtime")])
def test_service_report_refuses_missing_or_cross_tenant_owner(setup, tenant, subject):
    agent, _, _ = setup
    with pytest.raises(HTTPException):
        asyncio.run(tools.recheck(agent, None, tools._trace(agent, events(agent)), tenant_id=tenant, subject=subject))


def test_service_validation_current_policy_still_denies_existing_trace(setup):
    agent, _, allowed = setup
    allowed["value"] = False

    async def run():
        async with db.SessionLocal() as session:
            with pytest.raises(HTTPException):
                await tools.validate_run(session, agent, None, events(agent), tenant_id=agent.tenant_id, subject="human:alice")

    asyncio.run(run())
