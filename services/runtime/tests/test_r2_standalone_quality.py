"""Actual standalone inference capture/replay and conservative release provenance."""
from __future__ import annotations

import copy
import os
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_r2_isolated_quality_chain import freeze, replay
from test_r2_quality_integration import quality_chain  # noqa: F401

from runtime.execution import local_generation as execution
from runtime.quality import common, local_generation, regression
from runtime.quality import report as reports
from runtime.rag import generative_model
from runtime.state import db


@pytest.fixture
def standalone(quality_chain, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_LOCAL_GENERATION", "1")
    if not generative_model.model_catalog()["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_GENERATIVE") == "1":
            pytest.fail("required locked local generation model unavailable")
        pytest.skip("locked local model unavailable")
    client, _, owner, admin, tenant, agent, body = quality_chain
    body["config"] = {"tools": [], "data_class": "public", "local_generation": {
        "policy": execution.POLICY, "model_digest": generative_model.public_manifest()["manifest_digest"]}}
    body["system_prompt"] = "你是中文助手。请按用户要求简短回答。"

    async def change():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent))
            row.config = body["config"]
            row.system_prompt = body["system_prompt"]
            await session.commit()
    client.portal.call(change)
    return client, owner, admin, tenant, agent


def test_actual_standalone_capture_fresh_replay_report_and_release(standalone, monkeypatch):
    client, owner, admin, tenant, agent = standalone
    calls = []
    original = generative_model._run

    def observe(command, environment):
        calls.append(command)
        return original(command, environment)
    monkeypatch.setattr(generative_model, "_run", observe)
    source = client.post("/v1/messages", headers=owner, json={"agent_id": agent, "agent_version": "1",
        "stream": False, "messages": [{"role": "user", "content": "请原样输出：春天。"}]})
    assert source.status_code == 200, source.text
    preview, dataset = freeze(client, owner, source.json()["run_id"], agent)
    assert "春天" in preview["expected_output"], preview
    assert preview["local_generation_evidence"]["fresh_inference"] is True
    before = len(calls)
    actual, report = replay(client, owner, agent, "1", dataset)
    assert len(calls) >= before + 2  # actual tokenize + new inference, not source output cache
    assert actual["children"][0]["run_id"] != source.json()["run_id"]
    assert report["evaluation_scope"] == local_generation.SCOPE
    assert report["policy"]["local_generation"]["semantic_claim"] == "reference-consistency-only-not-factual-correctness"
    assert report["local_generation_evaluation"]["passed_count"] == 1
    response = client.post(f"/admin/agents/{agent}/versions/1/publish", headers=admin,
        json={"rollout_percent": 100, "eval_run_ref": report["report_id"]})
    assert response.status_code == 200, response.text

    async def check():
        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, actual["regression_id"])
            summary = reports.management_summary(await reports.build(session, row))
            assert summary["publish_eligible"] is True, summary
            assert "cases" not in summary["local_generation_evaluation"]
            child = await session.get(db.RunEventRow, (actual["children"][0]["run_id"], 1))
            assert child.payload["rollout"].startswith("quality:")
            model_request = await session.scalar(select(db.RunEventRow).where(
                db.RunEventRow.run_id == actual["children"][0]["run_id"], db.RunEventRow.type == "model.request"))
            payload = copy.deepcopy(model_request.payload)
            payload["local_generation"]["fresh_inference"] = False
            model_request.payload = payload
            await session.commit()
            bad = await reports.build(session, row)
            assert bad["publish_eligible"] is False, bad
            assert bad["verified_count"] == 0
    client.portal.call(check)


def test_model_or_prompt_substitution_rejected(standalone):
    client, _, _, tenant, agent_id = standalone

    async def check():
        async with db.SessionLocal() as session:
            agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent_id))
            evidence = execution.evidence(agent, [{"role": "user", "content": "合成测试"}])
            request = SimpleNamespace(seq=2, type="model.request", payload={"local_generation": evidence})
            answer = SimpleNamespace(seq=3, type="model.response", payload={"text": "合成回答", "usage": {
                "input_tokens": 20, "output_tokens": 4, "model": generative_model.public_manifest()["model_id"]}})
            assert local_generation.validate_run(agent, "合成测试", [request, answer])["answer_sha256"] == common.digest("合成回答")
            for field, value in (("model_digest", "f" * 64), ("prompt_sha256", "f" * 64), ("fresh_inference", False)):
                original = evidence[field]
                evidence[field] = value
                with pytest.raises(HTTPException):
                    local_generation.validate_run(agent, "合成测试", [request, answer])
                evidence[field] = original
            for event_type in ("input.provided", "tool.approved", "rag.retrieved"):
                extra = SimpleNamespace(seq=4, type=event_type, payload={})
                with pytest.raises(HTTPException):
                    local_generation.validate_run(agent, "合成测试", [request, answer, extra])
    client.portal.call(check)
