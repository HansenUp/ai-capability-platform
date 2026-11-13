"""Real governed source, frozen consent, fresh child execution and release gate."""
from __future__ import annotations

import time
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_auth import bearer
from test_r2_isolated_quality_chain import freeze
from test_r2_quality_integration import quality_chain  # noqa: F401

from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.harness import registry
from runtime.harness.mock import MockHarness
from runtime.loop import toolbroker
from runtime.quality import governed_replay, regression
from runtime.quality import report as reports
from runtime.state import db


@pytest.fixture
def governed(quality_chain, monkeypatch):  # noqa: F811
    client, idp, owner, admin, tenant, agent, body = quality_chain
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_INTERACTIVE", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_WRITE", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    monkeypatch.setenv("RUNTIME_QUALITY_GATE", "1")
    monkeypatch.setattr(registry, "get", lambda *_: MockHarness())
    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=8000))
    monkeypatch.setitem(LOCAL_TOOLS, "ticket.close_batch", LOCAL_TOOLS["ticket.close_batch"].model_copy(update={"data_class": "public"}))
    executions = []
    original = toolbroker._dev_execute

    async def track(tool, value, dry_run=False):
        if not dry_run:
            executions.append((tool.name, value))
        return await original(tool, value, dry_run)
    monkeypatch.setattr(toolbroker, "_dev_execute", track)
    return client, idp, owner, admin, tenant, agent, executions


def configure(context, kind):
    client, _, _, _, _, agent, _ = context
    config = {"tools": [], "quality_governed": {"policy": "local-governed-replay-v1"}, "data_class": "public"}
    if kind == "interactive":
        config.update(user_input=True, draft_lifecycle={"policy": "local-interactive-draft-v1"})
    else:
        config.update(tools=["ticket.close_batch"], draft_tools={"policy": "local-synthetic-write-v1"})

    async def apply():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent))
            row.config = config
            await session.commit()
    client.portal.call(apply)


def source(context, text):
    client, _, owner, _, _, agent, _ = context
    result = client.post("/v1/messages", headers=owner, json={"agent_id": agent, "agent_version": "1", "stream": False,
                         "messages": [{"role": "user", "content": text}]})
    assert result.status_code == 200, result.text
    return result.json()["run_id"]


def approve(context, run_id, ttl=60):
    client, idp, owner, _, tenant, _, _ = context
    events = client.get(f"/v1/runs/{run_id}/events", headers=owner)
    assert events.status_code == 200, events.text
    request = next(e["payload"] for e in reversed(events.json()) if e["type"] == "tool.decision")
    bob = bearer(idp.token({"sub": "bob", "tenant": tenant}))
    result = client.post(f"/v1/runs/{run_id}/approve", headers=bob,
                        json={"call_id": request["call_id"], "params_hash": request["params_hash"], "ttl_seconds": ttl})
    assert result.status_code == 200, result.text


def start(context, dataset):
    client, _, owner, _, _, agent, _ = context
    current = client.get(f"/v1/quality/agents/{agent}/versions/1/context", headers=owner)
    assert current.status_code == 200, current.text
    result = client.post("/v1/quality/regressions", headers=owner, json={"request_id": str(uuid4()),
        "dataset_id": dataset["dataset_id"], "agent_id": agent, "agent_version": "1",
        "expected_config_digest": current.json()["config_digest"], "consent": True})
    assert result.status_code == 200, result.text
    return result.json()


def report_and_release(context, result):
    client, _, owner, admin, _, agent, _ = context
    report = client.get(f'/v1/quality/regressions/{result["regression_id"]}/report', headers=owner)
    assert report.status_code == 200, report.text
    value = report.json()
    assert value["publish_eligible"] is True, value
    assert value["evaluation_scope"] == governed_replay.SCOPE
    assert value["governed_evaluation"]["passed_count"] == 1
    promoted = client.post(f"/admin/agents/{agent}/versions/1/publish", headers=admin,
                           json={"rollout_percent": 100, "eval_run_ref": value["report_id"]})
    assert promoted.status_code == 200, promoted.text

    async def summary():
        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, result["regression_id"])
            summary_value = reports.management_summary(await reports.build(session, row))
            assert summary_value["publish_eligible"] and "cases" not in summary_value["governed_evaluation"], summary_value
    client.portal.call(summary)
    return value


def test_actual_interactive_freeze_replays_real_input_then_report_and_release(governed):
    configure(governed, "interactive")
    client, _, owner, _, _, agent, _ = governed
    run_id = source(governed, '!tool request_user_input {"prompt":"请选择合成颜色","schema":{"type":"string"}}')
    records = client.get(f"/v1/runs/{run_id}/events", headers=owner).json()
    asked = next(event["payload"] for event in records if event["type"] == "input.requested")
    answered = client.post(f"/v1/runs/{run_id}/input", headers=owner,
                          json={"kind": "answer", "call_id": asked["call_id"], "value": "蓝色"})
    assert answered.status_code == 200, answered.text
    # Answer submission queues this durable source automatically. Observe the
    # actual same-Run completion instead of racing it with another /resume.
    deadline = time.monotonic() + 10
    while True:
        current = client.get(f"/v1/runs/{run_id}", headers=owner)
        assert current.status_code == 200, current.text
        state = current.json()["state"]
        if state != "working" or time.monotonic() >= deadline:
            break
    assert state == "completed", current.text
    completed_events = client.get(f"/v1/runs/{run_id}/events", headers=owner)
    assert completed_events.status_code == 200, completed_events.text
    completed_records = completed_events.json()
    assert sum(event["type"] == "input.provided" for event in completed_records) == 1
    assert sum(event["type"] == "tool.result" for event in completed_records) == 1
    assert any(event["type"] == "run.state_changed" and event["payload"].get("to") == "completed"
               for event in completed_records)
    preview, dataset = freeze(client, owner, run_id, agent)
    assert preview["interactive_evidence"]["answer"] == "蓝色"
    result = start(governed, dataset)
    assert result["status"] == "COMPLETED", result
    child = result["children"][0]["run_id"]
    assert child != run_id
    child_events = client.get(f"/v1/runs/{child}/events", headers=owner)
    assert child_events.status_code == 200, child_events.text
    assert len([e for e in child_events.json() if e["type"] == "input.provided"]) == 1
    report_and_release(governed, result)
    async def altered_answer_blocks():
        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, result["regression_id"])
            supplied = await session.scalar(select(db.RunEventRow).where(
                db.RunEventRow.run_id == child, db.RunEventRow.type == "tool.result"))
            before = deepcopy(supplied.payload)
            supplied.payload = before | {"output": "红色"}
            await session.commit()
            value = await reports.build(session, row)
            assert value["publish_eligible"] is False and value["verified_count"] == 0, value
            supplied.payload = before
            await session.commit()
            assert (await reports.build(session, row))["publish_eligible"] is True
    client.portal.call(altered_answer_blocks)


def test_actual_write_fresh_approval_required_before_report_and_release(governed, monkeypatch):
    configure(governed, "write")
    client, _, owner, admin, _, agent, executions = governed
    run_id = source(governed, '!tool ticket.close_batch {"ids":["T-SYNTHETIC-QUALITY"]}')
    assert executions == []
    approve(governed, run_id)
    # Approval auto-dispatch is disabled by the fixture, unlike /input's queue.
    # This ordinary source therefore still requires the real explicit resume.
    resumed = client.post(f"/v1/runs/{run_id}/resume", headers=owner)
    assert resumed.status_code == 200, resumed.text
    assert len(executions) == 1
    preview, dataset = freeze(client, owner, run_id, agent)
    assert preview["write_evidence"]["fresh_approval_verified"]
    result = start(governed, dataset)
    assert result["status"] == "EXECUTING", result
    assert result["evaluation_scope"] == governed_replay.SCOPE
    receipt = result["children"][0]
    assert receipt["execution_kind"] == "write" and receipt["dispatch_state"] == "auth-required"
    assert receipt["continuation_available"] is False and "write_evidence" not in receipt
    child = result["children"][0]["run_id"]
    assert child != run_id and len(executions) == 1
    report = client.get(f'/v1/quality/regressions/{result["regression_id"]}/report', headers=owner)
    assert report.status_code == 200 and report.json()["publish_eligible"] is False, report.text
    blocked = client.post(f"/admin/agents/{agent}/versions/1/publish", headers=admin,
                          json={"rollout_percent": 100, "eval_run_ref": report.json()["report_id"]})
    assert blocked.status_code == 409, blocked.text
    approve(governed, child, ttl=3)
    authorized_receipt = client.get(f'/v1/quality/regressions/{result["regression_id"]}', headers=owner)
    assert authorized_receipt.status_code == 200, authorized_receipt.text
    assert authorized_receipt.json()["children"][0]["continuation_available"] is True

    async def lost_dispatch_receipt():
        async with db.SessionLocal() as session:
            parent = await session.get(regression.QualityRegression, result["regression_id"])
            child_row = await session.scalar(select(regression.QualityRegressionChild).where(
                regression.QualityRegressionChild.run_id == child))
            child_row.state = "RESUMING"
            await session.commit()
            current = await regression.view(session, parent)
            receipt = current["children"][0]
            assert receipt["state"] == "working" and receipt["dispatch_state"] == "RESUMING"
            assert receipt["execution_kind"] == "write" and receipt["continuation_available"] is False
            assert current["summary"]["verified_count"] == 0
            child_row.state = "auth-required"
            await session.commit()
    client.portal.call(lost_dispatch_receipt)
    # Ordinary resume must not bypass quality child continuation and its receipt.
    assert client.post(f"/v1/runs/{child}/resume", headers=owner).status_code == 409
    state = client.get(f"/v1/runs/{child}", headers=owner)
    assert state.status_code == 200, state.text
    command = {"child_run_id": child, "expected_last_seq": state.json()["last_seq"], "consent": True}
    continued = client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command)
    assert continued.status_code == 200, continued.text
    assert continued.json()["status"] == "COMPLETED", continued.text
    assert len(executions) == 2
    value = report_and_release(governed, continued.json())
    async def completed_run_survives_lost_final_receipt():
        async with db.SessionLocal() as session:
            parent = await session.get(regression.QualityRegression, result["regression_id"])
            child_row = await session.scalar(select(regression.QualityRegressionChild).where(
                regression.QualityRegressionChild.run_id == child))
            child_row.state = "RESUMING"
            await session.commit()
            current = await regression.view(session, parent)
            receipt = current["children"][0]
            assert receipt["state"] == "completed" and receipt["dispatch_state"] == "RESUMING"
            assert receipt["continuation_available"] is False
            assert current["summary"]["verified_count"] == current["summary"]["passed_count"] == 1
            assert (await reports.build(session, parent))["publish_eligible"] is True
            child_row.state = "completed"
            await session.commit()
    client.portal.call(completed_run_survives_lost_final_receipt)
    # Historical approval is checked at execution; natural expiry is not revocation.
    time.sleep(3.05)
    historic = client.get(f'/v1/quality/regressions/{result["regression_id"]}/report', headers=owner)
    assert historic.status_code == 200 and historic.json()["publish_eligible"] is True, historic.text
    assert value["governed_evaluation"]["source_types"] == ["write"]
    fresh = value["governed_evaluation"]["cases"][0]["write_evidence"]
    assert fresh["source_run_id"] == child and fresh["operation_id"] != preview["write_evidence"]["operation_id"]
    assert client.post(f'/v1/quality/regressions/{result["regression_id"]}/continue', headers=owner, json=command).status_code == 409
    assert len(executions) == 2
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")

    async def revoked_or_reused_approval_blocks():
        from runtime.api.agent_access import AgentAccess

        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, result["regression_id"])
            approved = await session.scalar(select(db.RunEventRow).where(
                db.RunEventRow.run_id == child, db.RunEventRow.type == "tool.approved"))
            before = deepcopy(approved.payload)
            approved.payload = before | {"approver": "human:alice"}
            await session.commit()
            assert (await reports.build(session, row))["publish_eligible"] is False
            approved.payload = before
            access = AgentAccess(tenant_id=row.tenant_id, agent_id=agent, groups=[], roles=[], allowlist=["human:alice"])
            session.add(access)
            await session.commit()
            # Owner still allowed, but the recorded approver has lost current access.
            assert (await reports.build(session, row))["publish_eligible"] is False
            access.allowlist = ["human:alice", "human:bob"]
            await session.commit()
            assert (await reports.build(session, row))["publish_eligible"] is True
            access.allowlist = ["human:bob"]
            await session.commit()
            assert (await reports.build(session, row))["publish_eligible"] is False
            await session.delete(access)
            await session.commit()
    client.portal.call(revoked_or_reused_approval_blocks)
