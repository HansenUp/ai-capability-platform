"""Actual draft/tool/upload sources join capture, replay, report and release."""

from __future__ import annotations

import time
from dataclasses import replace
from uuid import uuid4

import pytest
import test_r2_attachment_quality as attachment_tests
import test_r2_quality_integration as original_chain
import test_r2_tool_quality_evidence as tool_tests
from fastapi import HTTPException
from sqlalchemy import select

from runtime.api import draft_debug
from runtime.api.auth import Principal
from runtime.quality import common
from runtime.state import db

tool_setup = tool_tests.setup
uploaded = attachment_tests.uploaded
idp = attachment_tests.idp
isolated = attachment_tests.isolated
quality_chain = original_chain.quality_chain


@pytest.fixture(autouse=True)
def one_case(monkeypatch):
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")


def freeze(client, headers, run_id, agent_id):
    run = client.get("/v1/runs/" + run_id, headers=headers)
    assert run.status_code == 200, run.text
    command = {"run_id": run_id, "fields": ["input", "output"], "expected_last_seq": run.json()["last_seq"]}
    preview = client.post("/v1/quality/captures/preview", headers=headers, json=command)
    assert preview.status_code == 200, preview.text
    captured = client.post(
        "/v1/quality/captures",
        headers=headers,
        json=command | {"request_id": str(uuid4()), "consent": True, "preview_digest": preview.json()["preview_digest"]},
    )
    assert captured.status_code == 200, captured.text
    dataset = client.post(
        "/v1/quality/datasets",
        headers=headers,
        json={
            "agent_id": agent_id,
            "request_id": str(uuid4()),
            "name": "Synthetic bounded baseline",
            "capture_ids": [captured.json()["capture_id"]],
        },
    )
    assert dataset.status_code == 201, dataset.text
    frozen = client.post(
        "/v1/quality/datasets/" + dataset.json()["dataset_id"] + "/freeze",
        headers=headers,
        json={"request_id": str(uuid4()), "expected_revision": 1},
    )
    assert frozen.status_code == 200, frozen.text
    return preview.json(), frozen.json()


def replay(client, headers, agent_id, version, dataset):
    context = client.get(f"/v1/quality/agents/{agent_id}/versions/{version}/context", headers=headers)
    assert context.status_code == 200, context.text
    result = client.post(
        "/v1/quality/regressions",
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "dataset_id": dataset["dataset_id"],
            "agent_id": agent_id,
            "agent_version": version,
            "expected_config_digest": context.json()["config_digest"],
            "consent": True,
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "COMPLETED", result.text
    report = client.get("/v1/quality/regressions/" + result.json()["regression_id"] + "/report", headers=headers)
    assert report.status_code == 200 and report.json()["publish_eligible"] is True, report.text
    return result.json(), report.json()


@pytest.mark.parametrize("offload_tokens", [20, 8000])
def test_actual_tool_trace_freezes_reexecutes_and_has_private_safe_summary(client, tool_setup, monkeypatch, offload_tokens):
    from runtime.loop import toolbroker

    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=offload_tokens))
    agent, principal, allowed = tool_setup
    headers = {"Authorization": "Bearer " + principal.token}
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
    if offload_tokens == 20:
        run = client.get("/v1/runs/" + result.json()["run_id"], headers=headers).json()
        rejected = client.post(
            "/v1/quality/captures/preview",
            headers=headers,
            json={"run_id": result.json()["run_id"], "fields": ["input", "output"], "expected_last_seq": run["last_seq"]},
        )
        assert rejected.status_code == 409, rejected.text
        return
    preview, dataset = freeze(client, headers, result.json()["run_id"], agent.agent_id)
    assert preview["tool_evidence"]["call_count"] == 1
    actual, report = replay(client, headers, agent.agent_id, "1", dataset)
    assert actual["children"][0]["run_id"] != result.json()["run_id"]
    assert report["source_evaluation"]["source_types"] == ["tools"]
    assert report["policy"]["require_all_source_cases_passed"] is True

    async def management():
        from runtime.quality import regression
        from runtime.quality import report as reports

        async with db.SessionLocal() as session:
            parent = await session.get(regression.QualityRegression, actual["regression_id"])
            checked = await reports.build(session, parent)
            summary = reports.management_summary(checked)
            assert checked["publish_eligible"] is True, checked
            assert "cases" not in summary["source_evaluation"]
            allowed["value"] = False
            denied = await reports.build(session, parent)
            assert denied["publish_eligible"] is False

    client.portal.call(management)


def test_actual_attachment_text_replayed_and_management_revalidates_original_upload(client, uploaded):
    principal, source = uploaded
    headers = {"Authorization": "Bearer " + principal.token}
    view = client.get("/v1/runs/" + source["run_id"], headers=headers).json()
    preview, dataset = freeze(client, headers, source["run_id"], view["agent_id"])
    assert preview["attachment_evidence"]["items"][0]["name"] == "manual.txt"
    assert "合成设备保修三十个月。" in preview["input"]
    actual, report = replay(client, headers, view["agent_id"], view["agent_version"], dataset)
    assert report["source_evaluation"]["source_types"] == ["attachments"]

    async def check():
        from runtime.quality import regression
        from runtime.quality import report as reports

        async with db.SessionLocal() as session:
            original = await session.get(db.RunInput, source["run_id"])
            child = await session.get(db.RunInput, actual["children"][0]["run_id"])
            assert original.messages == child.messages
            parent = await session.get(regression.QualityRegression, actual["regression_id"])
            assert (await reports.build(session, parent))["publish_eligible"] is True
            saved = await session.scalar(select(db.ContinuationInput).where(db.ContinuationInput.run_id == source["run_id"]))
            saved.composed += "changed"
            await session.commit()
            assert (await reports.build(session, parent))["publish_eligible"] is False

    client.portal.call(check)


def test_tool_final_answer_failure_cannot_pass_zero_global_threshold(client, tool_setup, monkeypatch):
    from ai_contract import TextEvent
    from runtime.harness import registry
    from runtime.harness.mock import MockHarness
    from runtime.loop import toolbroker

    monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=8000))
    agent, principal, _ = tool_setup
    headers = {"Authorization": "Bearer " + principal.token}
    source = client.post(
        "/v1/messages",
        headers=headers,
        json={
            "agent_id": agent.agent_id,
            "agent_version": "1",
            "stream": False,
            "messages": [{"role": "user", "content": '!tool ticket.get {"id":"SYNTHETIC-1"}'}],
        },
    )
    assert source.status_code == 200, source.text
    _, dataset = freeze(client, headers, source.json()["run_id"], agent.agent_id)

    class ChangedAnswer(MockHarness):
        async def run_turn(self, session, turn, tools, skills, hooks):
            async for item in super().run_turn(session, turn, tools, skills, hooks):
                yield TextEvent(delta="Different synthetic final answer") if isinstance(item, TextEvent) else item

    monkeypatch.setitem(registry._REGISTRY, "mock", ChangedAnswer())
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "0")
    context = client.get(f"/v1/quality/agents/{agent.agent_id}/versions/1/context", headers=headers).json()
    result = client.post(
        "/v1/quality/regressions",
        headers=headers,
        json={
            "request_id": str(uuid4()),
            "dataset_id": dataset["dataset_id"],
            "agent_id": agent.agent_id,
            "agent_version": "1",
            "expected_config_digest": context["config_digest"],
            "consent": True,
        },
    )
    assert result.status_code == 200 and result.json()["status"] == "COMPLETED", result.text
    report = client.get("/v1/quality/regressions/" + result.json()["regression_id"] + "/report", headers=headers)
    assert report.status_code == 200, report.text
    row = report.json()
    assert row["pass_rate"] == 0 and row["verified_count"] == 1 and row["passed_count"] == 0
    assert row["publish_eligible"] is False and "SOURCE_CASES_NOT_ALL_PASSED" in row["reasons"]


@pytest.mark.parametrize(
    "metadata", [{"tool_evidence": None}, {"attachment_evidence": None}, {"tool_evidence": None, "attachment_evidence": None}]
)
def test_null_source_metadata_never_becomes_plain_text(client, tool_setup, metadata):
    from runtime.quality import source_contracts

    agent, principal, _ = tool_setup

    async def check():
        async with db.SessionLocal() as session:
            with pytest.raises(HTTPException) as error:
                await source_contracts.recheck_case(
                    session, agent, principal, metadata | {"input": "synthetic"}, tenant_id=principal.tenant_id, subject=principal.subject
                )
            assert error.value.status_code == 409

    client.portal.call(check)


@pytest.mark.parametrize("with_tools", [False, True])
def test_unpublished_real_draft_capture_then_formal_candidate_replay(quality_chain, monkeypatch, with_tools):
    client, _, owner, admin, tenant, _, _ = quality_chain
    monkeypatch.setenv("RUNTIME_DRAFT_DEBUG", "1")
    monkeypatch.setenv("RUNTIME_DRAFT_REAL", "1")
    secret = "local-draft-receipt-" + "x" * 40
    monkeypatch.setenv("DRAFT_DEBUG_CONSOLE_SECRET", secret)
    principal = Principal(subject="human:alice", tenant_id=tenant, auth_method="user", token=owner["Authorization"][7:])
    if with_tools:
        import runtime_policy_stub

        from runtime.guard import gate
        from runtime.loop import toolbroker
        from runtime.quality import tool_evidence

        monkeypatch.setattr(gate, "_policy_transport", runtime_policy_stub.transport())
        monkeypatch.setenv("RUNTIME_SYNTHETIC_TOOL_QUALITY", "1")
        monkeypatch.setattr(tool_evidence, "settings", replace(tool_evidence.settings, runtime_env="dev", tool_dispatch="local"))
        monkeypatch.setitem(
            tool_evidence.LOCAL_TOOLS, "ticket.get", tool_evidence.LOCAL_TOOLS["ticket.get"].model_copy(update={"data_class": "public"})
        )
        monkeypatch.setattr(toolbroker, "settings", replace(toolbroker.settings, tool_result_offload_tokens=8000))
    snapshot = {
        "agent_id": "draft-quality-" + uuid4().hex[:12],
        "version": "1",
        "model_alias": "mock",
        "harness": "mock",
        "system_prompt": "Synthetic isolated draft",
        "config": {
            "tools": ["ticket.get"] if with_tools else [],
            "data_class": "public",
            **({"quality_tools": {"policy": "local-readonly-tools-v1"}} if with_tools else {}),
        },
    }
    typed = draft_debug.PrepareBody(
        attempt_id=str(uuid4()),
        snapshot=snapshot,
        text='!tool ticket.get {"id":"SYNTHETIC-1"}' if with_tools else "Synthetic draft baseline",
        execution_mode="local_real",
        source_digest=common.digest({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}),
        console_receipt={"issued_at": int(time.time()), "signature": "0" * 64},
    )
    body = typed.model_dump()
    body["console_receipt"]["signature"] = draft_debug.console_signature(typed, principal, secret)
    registered = client.post("/v1/draft-debug/attempts", headers=owner, json=body)
    assert registered.status_code == 200, registered.text
    row = registered.json()
    issued = int(time.time())
    evidence = {
        "fingerprint": row["fingerprint"],
        "revision": row["revision"],
        "console_receipt": {
            "issued_at": issued,
            "signature": draft_debug.execution_signature(
                row["attempt_id"], row["fingerprint"], row["revision"], row["snapshot_digest"], issued, principal, secret
            ),
        },
    }
    executed = client.post("/v1/draft-debug/attempts/" + row["attempt_id"] + "/execute", headers=owner, json=evidence)
    assert executed.status_code == 200 and executed.json()["result"]["run_state"] == "completed", executed.text
    run_id = executed.json()["result"]["run_id"]
    _, dataset = freeze(client, owner, run_id, snapshot["agent_id"])
    saved = client.post("/admin/agents", headers=admin, json=snapshot | {"tenant_id": tenant})
    assert saved.status_code == 201, saved.text
    published = client.post(
        f"/admin/agents/{snapshot['agent_id']}/versions/1/publish",
        headers=admin,
        json={"rollout_percent": 0, "rollout_allowlist": ["human:alice"]},
    )
    assert published.status_code == 200, published.text
    # A formal publish adds harness/skills frozen fields. The private source must
    # still resolve its original snapshot, rather than accidentally using that row.
    actual_run = client.get("/v1/runs/" + run_id, headers=owner).json()
    reread = client.post(
        "/v1/quality/captures/preview",
        headers=owner,
        json={"run_id": run_id, "fields": ["input", "output"], "expected_last_seq": actual_run["last_seq"]},
    )
    assert reread.status_code == 200, reread.text
    _, report = replay(client, owner, snapshot["agent_id"], "1", dataset)
    assert report["publish_eligible"] is True
