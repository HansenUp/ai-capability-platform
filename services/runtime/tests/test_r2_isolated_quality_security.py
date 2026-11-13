"""Independent cross-entry checks for private one-shot draft Runs."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
import test_r2_tool_quality_evidence as tool_tests
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer
from test_r2_draft_real_execution import seed
from test_r2_isolated_quality_chain import freeze, replay

from ai_contract import DoneEvent
from runtime import draft_execution
from runtime.api import auth
from runtime.api.auth import Principal
from runtime.harness import registry
from runtime.harness.mock import MockHarness
from runtime.loop import runner
from runtime.state import db

tool_setup = tool_tests.setup


@pytest.fixture
def identity(client, monkeypatch):
    provider = IdP()
    tenant = "g-isolated-" + uuid4().hex[:12]
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        replace(
            auth.settings,
            runtime_env="dev",
            auth_required=True,
            jwks_url=JWKS_URL,
            jwt_issuer=ISSUER,
            jwt_audience=AUDIENCE,
        ),
    )
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    auth.set_transport_for_tests(provider.transport())
    token = provider.token({"sub": "alice", "tenant": tenant})
    yield provider, Principal(subject="human:alice", tenant_id=tenant, auth_method="user", token=token)
    auth.set_transport_for_tests(None)


async def interrupted(identity, tamper_marker=False):
    _, owner = identity
    attempt = await seed(owner)
    result = await draft_execution.execute(attempt, owner)
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, result["run_id"])
        run.state = "working"  # Simulate a queue delivery after process interruption.
        session.add(
            db.AgentVersion(
                tenant_id=owner.tenant_id,
                agent_id=run.agent_id,
                version=run.agent_version,
                status="published",
                model_alias="mock",
                harness="mock",
                system_prompt="DIFFERENT FORMAL SNAPSHOT",
                config={"tools": []},
            )
        )
        if tamper_marker:
            first = await session.get(db.RunEventRow, (run.run_id, 1))
            first.payload = {**first.payload, "rollout": "pinned"}
        await session.commit()
    return result["run_id"]


@pytest.mark.parametrize("tamper_marker", [False, True])
def test_worker_delivery_cannot_replay_private_run_against_same_named_published_version(identity, monkeypatch, tamper_marker):
    calls = []

    async def spy(run_id, agent, *_args, **_kwargs):
        calls.append({"run_id": run_id, "system_prompt": agent.system_prompt, "status": agent.status})
        yield DoneEvent(run_id=run_id, stop_reason="end_turn")

    async def run():
        run_id = await interrupted(identity, tamper_marker)
        monkeypatch.setattr(runner, "drive", spy)
        monkeypatch.setattr(runner, "settings", replace(runner.settings, auth_required=False))
        async for _ in runner.drive_durable(run_id):
            pass
        assert calls == [], f"one-shot private Run was replayed using a formal snapshot: {calls}"

    asyncio.run(run())


def test_signed_owner_resume_cannot_bypass_private_one_shot(identity, client, monkeypatch):
    _, owner = identity
    run_id = asyncio.run(interrupted(identity))
    calls = []

    async def spy(*_args, **_kwargs):
        calls.append(True)
        yield DoneEvent(run_id=run_id, stop_reason="end_turn")

    monkeypatch.setattr(runner, "drive", spy)
    response = client.post("/v1/runs/" + run_id + "/resume", headers=bearer(owner.token), json={})
    assert response.status_code == 409, response.text
    assert calls == []


@pytest.mark.parametrize("marker", ["quality:fixed-child-binding", "isolated-evaluation"])
def test_worker_does_not_dispatch_other_one_shot_quality_channels(identity, monkeypatch, marker):
    _, owner = identity
    calls = []

    async def spy(*_args, **_kwargs):
        calls.append(True)
        yield DoneEvent(run_id="unexpected", stop_reason="end_turn")

    async def run():
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                tenant_id=owner.tenant_id,
                agent_id="g-quality-" + uuid4().hex[:12],
                version="1",
                status="published",
                model_alias="mock",
                harness="mock",
                system_prompt="",
                config={"tools": []},
            )
            session.add(agent)
            await session.flush()
            run_id = await runner.persist_run(
                session,
                agent,
                owner.subject,
                None,
                rollout=marker,
                initial_messages=[{"role": "user", "content": "synthetic"}],
                durable=False,
            )
            session.add(db.RunInput(run_id=run_id, messages=[{"role": "user", "content": "synthetic"}], fingerprint="unused"))
            await session.commit()
        monkeypatch.setattr(runner, "drive", spy)
        monkeypatch.setattr(runner, "settings", replace(runner.settings, auth_required=False))
        async for _ in runner.drive_durable(run_id):
            pass
        assert calls == []

    asyncio.run(run())


def test_private_source_http_is_owner_only_even_for_same_tenant_admin(identity, client):
    provider, owner = identity

    async def run():
        attempt = await seed(owner)
        return await draft_execution.execute(attempt, owner)

    run_id = asyncio.run(run())["run_id"]
    assert client.get("/v1/runs/" + run_id, headers=bearer(owner.token)).status_code == 200
    for claims in [
        {"sub": "bob", "tenant": owner.tenant_id},
        {"sub": "admin", "tenant": owner.tenant_id, "realm_access": {"roles": ["platform-admin"]}},
        {"sub": "alice", "tenant": "different"},
    ]:
        response = client.get("/v1/runs/" + run_id, headers=bearer(provider.token(claims)))
        assert response.status_code in {403, 404}, response.text


def test_draft_receipt_and_event_reads_do_not_leak_real_output_after_revocation(identity, client, monkeypatch):
    from runtime.api import agent_access

    _, owner = identity
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", "g-local-receipt-" + "x" * 40)
    marker = "PRIVATE_SYNTHETIC_DRAFT_OUTPUT"

    async def run():
        attempt = await seed(owner)
        attempt.input_text = marker
        async with db.SessionLocal() as session:
            current = await session.get(db.DebugAttempt, attempt.attempt_id)
            current.input_text = marker
            await session.commit()
        result = await draft_execution.execute(attempt, owner)
        async with db.SessionLocal() as session:
            current = await session.get(db.DebugAttempt, attempt.attempt_id)
            current.result = result
            current.status = "COMMITTED"
            await session.commit()
        return attempt.attempt_id

    attempt_id = asyncio.run(run())
    path = "/v1/draft-debug/attempts/" + attempt_id
    initial = client.get(path, headers=bearer(owner.token)).json()
    assert marker in initial["result"]["text"]

    async def denied(*_args):
        return False

    monkeypatch.setattr(agent_access, "allowed", denied)
    for suffix in ["/" + attempt_id, "/" + attempt_id + "/events", ""]:
        response = client.get("/v1/draft-debug/attempts" + suffix, headers=bearer(owner.token))
        assert response.status_code in {200, 403, 404}, response.text
        if response.status_code == 200:
            value = response.json()
            values = [str(value.get("result", {}).get("text", ""))]
            values += [str(item.get("payload", {}).get("delta", "")) for item in value.get("items", [])]
            values.append(str((value.get("active") or {}).get("result", {}).get("text", "")))
            assert marker not in "".join(values), "revoked real draft text leaked through receipt/event reads"
    for action in ["reconcile", "acknowledge"]:
        response = client.post(
            path + "/" + action,
            headers=bearer(owner.token),
            json={
                "fingerprint": initial["fingerprint"],
                "revision": initial["revision"],
            },
        )
        assert response.status_code in {200, 403, 404}, response.text
        assert marker not in response.text, "revoked real output leaked through a recovery receipt"


def actual_tool_regression(client, tool_setup, monkeypatch):
    from runtime.loop import toolbroker

    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=8000))
    agent, principal, _ = tool_setup
    headers = bearer(principal.token)
    result = client.post(
        "/v1/messages",
        headers=headers,
        json={
            "agent_id": agent.agent_id,
            "agent_version": "1",
            "stream": False,
            "messages": [{"role": "user", "content": '!tool ticket.get {"id":"SYNTHETIC-1"}'}],
        },
    )
    assert result.status_code == 200, result.text
    _, dataset = freeze(client, headers, result.json()["run_id"], agent.agent_id)
    regression, _ = replay(client, headers, agent.agent_id, "1", dataset)
    return agent, principal, regression


@pytest.mark.parametrize(
    "payload",
    [
        {"taint": ["confidential"]},
        {"data_class": "confidential"},
        {"thinking": "hidden internal reasoning"},
        {"reasoning": "hidden internal reasoning"},
    ],
)
def test_actual_child_confidential_model_response_cannot_remain_publish_eligible(client, tool_setup, monkeypatch, payload):
    agent, principal, regression = actual_tool_regression(client, tool_setup, monkeypatch)

    async def run():
        from runtime.quality import regression as regressions
        from runtime.quality import report

        async with db.SessionLocal() as session:
            child = regression["children"][0]["run_id"]
            response = await session.scalar(
                select(db.RunEventRow)
                .where(db.RunEventRow.run_id == child, db.RunEventRow.type == "model.response")
                .order_by(db.RunEventRow.seq.desc())
            )
            response.payload = {**response.payload, **payload}
            await session.commit()
            parent = await session.get(regressions.QualityRegression, regression["regression_id"])
            checked = await report.build(session, parent)
            assert checked["publish_eligible"] is False, checked

    asyncio.run(run())


def test_management_report_cannot_infer_group_membership_from_owner(client, tool_setup, monkeypatch):
    from runtime.api import agent_access

    agent, principal, regression = actual_tool_regression(client, tool_setup, monkeypatch)
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")

    async def run():
        from runtime.quality import regression as regressions
        from runtime.quality import report

        async with db.SessionLocal() as session:
            parent = await session.get(regressions.QualityRegression, regression["regression_id"])
            assert (await report.build(session, parent))["publish_eligible"] is True
            access = agent_access.AgentAccess(
                tenant_id=agent.tenant_id, agent_id=agent.agent_id, groups=["past-membership"], roles=[], allowlist=[]
            )
            session.add(access)
            await session.commit()
            assert (await report.build(session, parent))["publish_eligible"] is False
            access.allowlist = [principal.subject]
            await session.commit()
            assert (await report.build(session, parent))["publish_eligible"] is True

    asyncio.run(run())
