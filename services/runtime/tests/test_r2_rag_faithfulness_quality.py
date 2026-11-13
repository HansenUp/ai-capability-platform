"""Actual local NLI quality integration plus isolated release-policy unit checks."""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_r2_rag_retrieval import source  # noqa: F401 -- signed JWT/JWKS and isolated migrated DB

from runtime.main import app
from runtime.quality import common, datasets, report
from runtime.rag import generative_model, quality, semantic_models
from runtime.rag.models import RagDocument
from runtime.state import db


async def test_actual_semantic_capture_child_report_and_tamper(source, monkeypatch, tmp_path):  # noqa: F811
    mode, rerank = "hybrid", True
    monkeypatch.setenv("RUNTIME_RAG_GENERATIVE", "1")
    monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
    monkeypatch.setenv("RUNTIME_RAG_FAITHFULNESS", "1")
    semantic = semantic_models.model_catalog()
    if not semantic.get("available"):
        import os
        if os.environ.get("RUNTIME_RAG_REQUIRE_SEMANTIC") == "1":
            pytest.fail("required actual semantic model unavailable")
        pytest.skip("explicit local semantic model preparation required")
    _, principal, _, _ = source
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    headers = {"Authorization": "Bearer " + principal.token}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rag.test", headers=headers) as http:
        # The production upload path creates and persists the actual numeric vector index.
        uploaded = await http.post(
            "/v1/rag/documents",
            json={
                "request_id": str(uuid4()),
                "filename": "synthetic-quality.txt",
                "content": "设备保修期限为30个月。保修期内可免费维修。",
                "synthetic": True,
            },
        )
        assert uploaded.status_code == 201, uploaded.text
        doc = uploaded.json()
        built = await http.post("/v1/rag/documents/" + doc["document_id"] + "/neural-index")
        assert built.status_code == 200, built.text
        doc = built.json()
        assert len(doc["neural_index_digest"]) == 64
        assert len(doc["embedding_manifest_digest"]) == 64
        assert len(doc["reranker_manifest_digest"]) == 64
        config = {
            "tools": [],
            "synthetic_rag": {
                "document_id": doc["document_id"],
                "version": "1",
                "sha256": doc["sha256"],
                "top_k": 2,
                "generation": {"model_digest": generative_model.public_manifest()["manifest_digest"],
                               "evaluation": {"model_digest": semantic["manifest_digest"], "policy_version": "cited-claims-nli-v1"}},
                "search": {
                    "mode": mode,
                    "vector_index_digest": doc["neural_index_digest"],
                    "rerank": rerank,
                    "neural": {"embedding_digest": doc["embedding_manifest_digest"], "reranker_digest": doc["reranker_manifest_digest"]},
                },
            },
        }
        agent_id = "rag-neural-quality-" + uuid4().hex[:12]
        # Candidate creation is a fixture; all source and regression execution uses real production HTTP/runner.
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=principal.tenant_id,
                harness="mock",
                model_alias="mock",
                system_prompt="请简洁回答，只依据给定资料并标注编号引用。",
                config=config,
                status="published",
                rollout_percent=0,
                rollout_allowlist=[principal.subject],
            )
            session.add(agent)
            await session.commit()
        answer = await http.post(
            "/v1/messages",
            json={
                "agent_id": agent_id,
                "agent_version": "1",
                "messages": [{"role": "user", "content": "设备的保修期限是多久？"}],
                "stream": False,
            },
        )
        assert answer.status_code == 200, answer.text
        run_id = answer.json()["run_id"]
        run = await http.get("/v1/runs/" + run_id)
        assert run.status_code == 200, run.text
        assert run.json()["state"] == "completed", answer.text
        body = {"run_id": run_id, "fields": ["input", "output"], "expected_last_seq": run.json()["last_seq"]}
        preview = await http.post("/v1/quality/captures/preview", json=body)
        assert preview.status_code == 200, preview.text
        evidence = preview.json()["rag_evidence"]
        assert evidence["schema"] == "local-generative-rag-v4"
        assert evidence["quality_evaluation"]["passed"], evidence["quality_evaluation"]
        assert evidence["quality_evaluation"]["scores"]["faithfulness"] == 1
        assert evidence["quality_evaluation"]["scores"]["citation_support"] == 1
        assert evidence["search"] == config["synthetic_rag"]["search"]
        assert set(evidence["stages"]) == {"bm25", "vector", "fusion", "rerank"}
        assert evidence["stages"]["vector"]
        assert evidence["algorithm"] == "pretrained-hybrid-neural-rerank-local-generation-v1"
        assert doc["embedding_manifest_digest"] in str(evidence["pipeline"])
        assert doc["reranker_manifest_digest"] in str(evidence["pipeline"])
        if rerank:
            assert evidence["stages"]["rerank"]
            assert all(isinstance(item["score"], (int, float)) for item in evidence["stages"]["rerank"])
        assert all("text" not in item and "filename" not in item for item in evidence["citations"])
        assert all(set(item) == {"chunk_id", "ordinal", "score", "rank"} for rows in evidence["stages"].values() for item in rows)
        confirmed = await http.post(
            "/v1/quality/captures",
            json=body | {"request_id": str(uuid4()), "consent": True, "preview_digest": preview.json()["preview_digest"]},
        )
        assert confirmed.status_code == 200, confirmed.text
        created = await http.post(
            "/v1/quality/datasets",
            json={
                "request_id": str(uuid4()),
                "agent_id": agent_id,
                "name": "synthetic search quality",
                "capture_ids": [confirmed.json()["capture_id"]],
            },
        )
        assert created.status_code == 201, created.text
        dataset = created.json()
        frozen = await http.post(
            "/v1/quality/datasets/" + dataset["dataset_id"] + "/freeze",
            json={"request_id": str(uuid4()), "expected_revision": dataset["revision"]},
        )
        assert frozen.status_code == 200, frozen.text
        started = await http.post(
            "/v1/quality/regressions",
            json={
                "request_id": str(uuid4()),
                "dataset_id": dataset["dataset_id"],
                "agent_id": agent_id,
                "agent_version": "1",
                "expected_config_digest": common.config_digest(agent),
                "consent": True,
            },
        )
        assert started.status_code == 200, started.text
        result = started.json()
        assert result["status"] == "COMPLETED", result
        assert result["summary"]["passed_count"] == 1, result
        child_id = result["children"][0]["run_id"]
        assert child_id != run_id
        report_path = "/v1/quality/regressions/" + result["regression_id"] + "/report"
        actual = (await http.get(report_path)).json()
        assert actual["publish_eligible"], actual
        assert actual["evaluation_scope"] == "local-generative-rag-claim-entailment-citation-and-semantic-v5"
        assert actual["quality_evaluation"]["evaluated_count"] == 1
        assert actual["quality_evaluation"]["passed_count"] == 1
        evaluated = actual["quality_evaluation"]["cases"][0]["quality_evaluation"]
        assert evaluated["semantic_reference"]["status"] == "passed", evaluated
        assert evaluated["reference_sha256"]
        async with db.SessionLocal() as session:
            dataset_row = await session.get(datasets.QualityDataset, dataset["dataset_id"])
            assert dataset_row.frozen_cases[0]["rag_evidence"] == evidence
            assert await report.check_release(session, agent, actual["report_id"]) is None
            event = await session.scalar(
                select(db.RunEventRow).where(db.RunEventRow.run_id == child_id, db.RunEventRow.type == "rag.retrieved")
            )
            original = deepcopy(event.payload)
            assert original["schema"] == "local-generative-rag-v4"
            event_seq = event.seq

        mutations = []
        for key in ("answer_sha256", "model_digest", "prompt_sha256"):
            bad = deepcopy(original)
            bad["generation"][key] = "0" * 64
            mutations.append(bad)
        bad = deepcopy(original)
        bad["generation"]["citation_refs"] = [99]
        mutations.append(bad)
        # Every nonempty stage is authoritative, including candidates not selected in the answer.
        for stage, candidates in original["stages"].items():
            if not candidates:
                continue
            for field in ("score", "rank", "ordinal"):
                bad = deepcopy(original)
                bad["stages"][stage][0][field] += 1
                mutations.append(bad)
            if len(candidates) > 1:
                bad = deepcopy(original)
                bad["stages"][stage].reverse()
                mutations.append(bad)
        bad = deepcopy(original)
        bad["pipeline_digest"] = "0" * 64
        mutations.append(bad)
        bad = deepcopy(original)
        bad["search"]["rerank"] = not rerank
        mutations.append(bad)
        for bad in mutations:
            async with db.SessionLocal() as session:
                event = await session.get(db.RunEventRow, (child_id, event_seq))
                event.payload = bad
                await session.commit()
            checked = await http.get(report_path)
            assert checked.status_code == 200, checked.text
            assert not checked.json()["publish_eligible"], bad
            async with db.SessionLocal() as session:
                assert await report.check_release(session, agent, actual["report_id"]) is not None
        async with db.SessionLocal() as session:
            event = await session.get(db.RunEventRow, (child_id, event_seq))
            event.payload = original
            await session.commit()
        assert (await http.get(report_path)).json()["publish_eligible"]

        # Warm inference caches cannot authorize a missing model installation.
        with monkeypatch.context() as unavailable:
            unavailable.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path / "missing-model-installation"))
            missing = await http.get(report_path)
            assert missing.status_code == 200, missing.text
            assert not missing.json()["publish_eligible"]
            async with db.SessionLocal() as session:
                assert await report.check_release(session, agent, actual["report_id"]) is not None
        assert (await http.get(report_path)).json()["publish_eligible"]
        with monkeypatch.context() as unavailable:
            unavailable.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(tmp_path / "missing-semantic"))
            missing = await http.get(report_path)
            assert missing.status_code == 200, missing.text
            assert not missing.json()["publish_eligible"]
            assert "SEMANTIC_POLICY_OR_MODEL_UNAVAILABLE" in missing.json()["reasons"]
        assert (await http.get(report_path)).json()["publish_eligible"]

        # Persisted numeric-index corruption is rejected even if the answer/ledger is untouched.
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            original_index = deepcopy(document.neural_index)
            document.neural_index = original_index | {"embedding_model": "forged-model-version"}
            await session.commit()
        corrupted = await http.get(report_path)
        assert corrupted.status_code == 200, corrupted.text
        assert not corrupted.json()["publish_eligible"]
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            document.neural_index = original_index
            document.subjects = []
            await session.commit()
        revoked = await http.get(report_path)
        assert revoked.status_code == 200, revoked.text
        assert not revoked.json()["publish_eligible"]
        async with db.SessionLocal() as session:
            assert await report.check_release(session, agent, actual["report_id"]) is not None


def test_semantic_scope_and_stable_evidence_bind_policy_not_generated_scores():
    agent = db.AgentVersion(config={"synthetic_rag": {"generation": {"evaluation": {}}}})
    assert quality.evaluation_scope(agent) == "local-generative-rag-claim-entailment-citation-and-semantic-v5"
    payload = {"schema": "local-generative-rag-v4", "answer_sha256": "answer-a", "generation": {
        "model_digest": "generator", "prompt_sha256": "prompt", "output_tokens": 8, "citation_refs": [1]},
        "quality_evaluation": {"schema": "local-rag-faithfulness-evaluation-v1", "model_digest": "nli-a",
                               "policy_digest": "policy-a", "passed": True, "scores": {"faithfulness": 1}}}
    other = deepcopy(payload)
    other["answer_sha256"] = "answer-b"
    other["quality_evaluation"].update(passed=False, scores={"faithfulness": 0})
    assert quality.stable_evidence(payload) == quality.stable_evidence(other)
    other["quality_evaluation"]["policy_digest"] = "policy-b"
    assert quality.stable_evidence(payload) != quality.stable_evidence(other)
    other["quality_evaluation"]["policy_digest"] = "policy-a"
    other["quality_evaluation"]["model_digest"] = "nli-b"
    assert quality.stable_evidence(payload) != quality.stable_evidence(other)


def test_policy_keeps_old_scope_and_explicitly_binds_semantic_model(monkeypatch):
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "0.8")
    monkeypatch.setattr(report, "assessment_policy", lambda agent: None)
    old = report.policy()
    assert set(old) == {"evaluator_version", "min_items", "min_pass_rate", "scope"}
    assert old["scope"] == "model-free-public-exact-text"
    monkeypatch.setattr(report, "assessment_policy", lambda agent: {"model_digest": "a" * 64, "policy_digest": "b" * 64})
    strict = report.policy(db.AgentVersion(config={}))
    assert strict["require_all_semantic_cases_passed"] is True
    assert strict["faithfulness"]["model_digest"] == "a" * 64
    assert common.digest(strict) != common.digest(old)


# Real baseline formal chain; only aggregation below is deliberately faulted.
from test_r2_quality_report import setup  # noqa: E402,F401


def test_semantic_failure_cannot_be_diluted_by_global_pass_rate(setup, monkeypatch):  # noqa: F811
    import asyncio

    from test_r2_quality_report import read

    from runtime.quality import regression

    _, _, _, _, _, started = setup
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "0.8")
    bound = {"model_digest": "a" * 64, "policy_digest": "b" * 64}
    monkeypatch.setattr(report, "evaluation_config", lambda agent: bound)
    monkeypatch.setattr(report, "assessment_policy", lambda agent: bound)

    async def contradictory_evidence(session, row, principal=None):
        return {"status": "COMPLETED", "summary": {"selected_count": 1, "verified_count": 1, "passed_count": 1},
                "reasons": [], "children": [{"case_id": "private-case", "run_id": "private-run", "verdict": "not_passed",
                   "quality_evaluation": {"status": "failed", "passed": False, "scores": {"faithfulness": 0,
                        "citation_support": 0, "semantic_equivalence": 1, "semantic_relevance": .9},
                        "claims": [{"verdict": "contradiction"}], "reason_codes": ["NLI_CONTRADICTION"]}}]}

    monkeypatch.setattr(regression, "evidence", contradictory_evidence)

    async def update_policy_binding():
        async with db.SessionLocal() as session:
            row = await session.get(regression.QualityRegression, started["regression_id"])
            row.binding = row.binding | {"policy_digest": common.digest(report.policy())}
            await session.commit()
    asyncio.run(update_policy_binding())
    result = read(setup)
    assert result.status_code == 200, result.text
    value = result.json()
    assert value["pass_rate"] == 1
    assert not value["publish_eligible"]
    assert "FAITHFULNESS_CASES_NOT_ALL_PASSED" in value["reasons"]
    assert value["quality_evaluation"]["passed_count"] == 0
    summary = report.management_summary(value)
    assert "private-case" not in str(summary) and "private-run" not in str(summary)
    assert "cases" not in summary["quality_evaluation"]


