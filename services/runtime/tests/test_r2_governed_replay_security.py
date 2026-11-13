"""Independent real HTTP authority checks for newly approved quality children."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_auth import bearer
from test_r2_governed_replay_quality import approve, configure, governed, source, start  # noqa: F401
from test_r2_isolated_quality_chain import freeze
from test_r2_quality_integration import quality_chain  # noqa: F401

from runtime.execution import quality_replay
from runtime.loop import toolbroker
from runtime.quality import regression
from runtime.state import db


def waiting(context):
    configure(context, "write")
    client, _, owner, _, _, agent, effects = context
    original = source(context, '!tool ticket.close_batch {"ids":["T-SYNTHETIC-INDEPENDENT"]}')
    approve(context, original)
    assert client.post(f"/v1/runs/{original}/resume", headers=owner).status_code == 200
    assert len(effects) == 1
    _, dataset = freeze(client, owner, original, agent)
    result = start(context, dataset)
    assert result["status"] == "EXECUTING", result
    child = result["children"][0]["run_id"]
    assert len(effects) == 1 and child != original
    return original, result, child


def continuation(context, result, child):
    client, _, owner, *_ = context
    current = client.get(f"/v1/runs/{child}", headers=owner)
    assert current.status_code == 200, current.text
    return {"child_run_id": child, "expected_last_seq": current.json()["last_seq"], "consent": True}


def test_created_identity_corruption_blocks_reads_and_freshly_approved_execution(governed):  # noqa: F811
    client, _, owner, _, _, _, effects = governed
    _, result, child = waiting(governed)
    approve(governed, child)
    command = continuation(governed, result, child)

    async def corrupt():
        async with db.SessionLocal() as session:
            event = await session.get(db.RunEventRow, (child, 1))
            event.payload = dict(event.payload) | {"subject": "human:other"}
            await session.commit()
    client.portal.call(corrupt)
    assert client.get(f"/v1/runs/{child}/events", headers=owner).status_code in {404, 409}
    response = client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    assert response.status_code in {404, 409}, response.text
    assert len(effects) == 1


@pytest.mark.parametrize("change", ["allowlist", "retire", "config", "remove_optin", "marker", "input", "policy_digest",
                                    "case_digest", "source_taint", "approver_acl"])
def test_bound_child_current_grant_and_evidence_mutation_blocks_without_write(governed, change, monkeypatch):  # noqa: F811
    client, _, owner, _, _, agent, effects = governed
    original, result, child = waiting(governed)
    approve(governed, child)
    command = continuation(governed, result, child)

    async def mutate():
        async with db.SessionLocal() as session:
            version = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent))
            if change == "allowlist":
                version.rollout_allowlist = []
            elif change == "retire":
                version.status = "retired"
            elif change == "config":
                version.system_prompt += " changed"
            elif change == "remove_optin":
                value = dict(version.config)
                del value["quality_governed"]
                version.config = value
            elif change == "marker":
                created = await session.get(db.RunEventRow, (child, 1))
                created.payload = dict(created.payload) | {"rollout": "formal"}
            elif change == "input":
                stored = await session.get(db.RunInput, child)
                stored.messages = [{"role": "user", "content": "different"}]
            elif change == "policy_digest":
                parent = await session.get(regression.QualityRegression, result["regression_id"])
                binding = deepcopy(parent.binding)
                binding["policy_digest"] = "a" * 64
                parent.binding = binding
            elif change == "source_taint":
                event = await session.scalar(select(db.RunEventRow).where(
                    db.RunEventRow.run_id == original, db.RunEventRow.type == "model.response"))
                event.payload = dict(event.payload) | {"data_class": "internal"}
            elif change == "approver_acl":
                from runtime.api.agent_access import AgentAccess

                session.add(AgentAccess(tenant_id=version.tenant_id, agent_id=agent, groups=[], roles=[],
                                        allowlist=["human:alice"]))
            else:
                row = await session.scalar(select(regression.QualityRegressionChild).where(
                    regression.QualityRegressionChild.run_id == child))
                row.binding_digest = "a" * 64
            await session.commit()
    client.portal.call(mutate)
    if change == "approver_acl":
        # The ACL switch is explicit; tests must not silently enable it globally.
        monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    response = client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    assert response.status_code in {401, 403, 404, 409}, response.text
    assert len(effects) == 1


def test_approver_only_receives_restricted_view_and_cannot_drive_child(governed):  # noqa: F811
    client, idp, owner, _, tenant, _, effects = governed
    _, result, child = waiting(governed)
    bob = bearer(idp.token({"sub": "bob", "tenant": tenant}))
    view = client.get(f"/v1/runs/{child}/events", headers=bob)
    assert view.status_code == 200, view.text
    assert all(event["type"] in {"run.created", "run.state_changed", "tool.requested", "tool.decision"} for event in view.json())
    assert not any("text" in event["payload"] or "quality_source" in event["payload"] for event in view.json())
    assert client.post(f"/v1/runs/{child}/approve", headers=owner,
                       json={"call_id": "invalid", "params_hash": "0" * 64}).status_code == 403
    approve(governed, child)
    command = continuation(governed, result, child)
    assert client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=bob, json=command).status_code in {403, 404}
    assert len(effects) == 1


def test_ordinary_input_and_resume_cannot_bypass_bound_quality_workflow(governed):  # noqa: F811
    client, _, owner, _, _, _, effects = governed
    _, result, child = waiting(governed)
    approve(governed, child)
    assert client.post(f"/v1/runs/{child}/resume", headers=owner).status_code == 409
    assert client.post(f"/v1/runs/{child}/input", headers=owner,
                       json={"kind": "credential"}).status_code == 409
    response = client.post('/v1/workbench/attempts', headers=owner,
                           json={"attempt_id": str(uuid4()), "run_id": child, "action": "credential"})
    assert response.status_code == 409, response.text
    assert len(effects) == 1


def test_source_approval_call_cannot_authorize_the_new_child(governed):  # noqa: F811
    client, idp, owner, _, tenant, _, effects = governed
    original, _, child = waiting(governed)
    records = client.get(f"/v1/runs/{original}/events", headers=owner).json()
    old = next(event["payload"] for event in records if event["type"] == "tool.approved")
    bob = bearer(idp.token({"sub": "bob", "tenant": tenant}))
    copied = client.post(f"/v1/runs/{child}/approve", headers=bob,
                         json={"call_id": old["call_id"], "params_hash": old["params_hash"]})
    assert copied.status_code == 409, copied.text
    assert len(effects) == 1


def test_persisted_resume_claim_survives_lost_reply_without_second_dispatch(governed, monkeypatch):  # noqa: F811
    client, _, owner, _, _, _, effects = governed
    _, result, child = waiting(governed)
    approve(governed, child)
    command = continuation(governed, result, child)

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interruption after committed continuation claim")

    monkeypatch.setattr(quality_replay, "drive", interrupted)
    with pytest.raises(RuntimeError, match="committed continuation claim"):
        client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    repeated = client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    assert repeated.status_code == 409, repeated.text
    assert len(effects) == 1
    value = client.get(f'/v1/quality/regressions/{result["regression_id"]}/report', headers=owner)
    assert value.status_code == 200 and value.json()["publish_eligible"] is False, value.text


def test_two_concurrent_continuations_dispatch_exactly_one_new_write(governed, monkeypatch):  # noqa: F811
    import asyncio

    client, _, owner, _, _, _, effects = governed
    _, result, child = waiting(governed)
    approve(governed, child)
    command = continuation(governed, result, child)
    original = toolbroker._dev_execute

    async def delayed(tool, value, dry_run=False):
        if not dry_run:
            await asyncio.sleep(.2)
        return await original(tool, value, dry_run)

    monkeypatch.setattr(toolbroker, "_dev_execute", delayed)

    def send():
        return client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: send(), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409], [r.text for r in responses]
    assert len(effects) == 2


def test_expired_fresh_approval_does_not_execute_and_needs_new_human_decision(governed):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    client, _, owner, _, _, _, effects = governed
    _, result, child = waiting(governed)
    approve(governed, child)
    command = continuation(governed, result, child)

    async def expire():
        async with db.SessionLocal() as session:
            event = await session.scalar(select(db.RunEventRow).where(
                db.RunEventRow.run_id == child, db.RunEventRow.type == "tool.approved"))
            event.payload = dict(event.payload) | {"expires_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()}
            await session.commit()
    client.portal.call(expire)
    result = client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "EXECUTING", result.text
    assert result.json()["children"][0]["state"] == "auth-required", result.text
    assert len(effects) == 1
