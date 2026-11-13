"""Real signed HTTP retrieval/quality chain rejects altered numeric stage evidence."""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_r2_rag_retrieval import source  # noqa: F401 -- signed JWT/JWKS and isolated migrated DB

from runtime.main import app
from runtime.quality import common, datasets, report
from runtime.rag import quality
from runtime.rag.models import RagDocument
from runtime.state import db


@pytest.mark.parametrize("mode,rerank", [("vector", False), ("hybrid", False), ("hybrid", True)])
async def test_signed_search_capture_actual_child_report_and_tamper(source, monkeypatch, mode, rerank):  # noqa: F811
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
                "content": "合成设备保修期限为三十个月。" + "合成资料无真实业务数据。" * 42 + "\n运输配送每周三出发。",
                "synthetic": True,
            },
        )
        assert uploaded.status_code == 201, uploaded.text
        doc = uploaded.json()
        assert len(doc["vector_index_digest"]) == 64
        config = {
            "tools": [],
            "synthetic_rag": {
                "document_id": doc["document_id"],
                "version": "1",
                "sha256": doc["sha256"],
                "top_k": 2,
                "search": {"mode": mode, "vector_index_digest": doc["vector_index_digest"], "rerank": rerank},
            },
        }
        agent_id = "rag-search-quality-" + uuid4().hex[:12]
        # Candidate creation is a fixture; all source and regression execution uses real production HTTP/runner.
        async with db.SessionLocal() as session:
            agent = db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=principal.tenant_id,
                harness="mock",
                model_alias="mock",
                system_prompt="本地合成资料摘录。",
                config=config,
                status="published",
                rollout_percent=0,
                rollout_allowlist=[principal.subject],
            )
            session.add(agent)
            await session.commit()
        answer = await http.post(
            "/v1/messages",
            json={"agent_id": agent_id, "agent_version": "1", "messages": [{"role": "user", "content": "保修期限配送"}], "stream": False},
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
        assert evidence["schema"] == "local-synthetic-rag-search-v2"
        assert evidence["search"] == config["synthetic_rag"]["search"]
        assert set(evidence["stages"]) == {"bm25", "vector", "fusion", "rerank"}
        assert evidence["stages"]["vector"]
        assert "text" not in str(evidence) and "filename" not in str(evidence)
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
        assert actual["evaluation_scope"] == "local-synthetic-extractive-vector-hybrid-rule-rerank-source-hash-and-exact-answer-v2"
        async with db.SessionLocal() as session:
            dataset_row = await session.get(datasets.QualityDataset, dataset["dataset_id"])
            assert dataset_row.frozen_cases[0]["rag_evidence"] == evidence
            assert await report.check_release(session, agent, actual["report_id"]) is None
            event = await session.scalar(
                select(db.RunEventRow).where(db.RunEventRow.run_id == child_id, db.RunEventRow.type == "rag.retrieved")
            )
            original = deepcopy(event.payload)
            assert original["schema"] == "local-synthetic-rag-search-v2"
            event_seq = event.seq

        mutations = []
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

        # Persisted numeric-index corruption is rejected even if the answer/ledger is untouched.
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            original_index = deepcopy(document.vector_index)
            document.vector_index = original_index | {"embedding_model": "forged-model-version"}
            await session.commit()
        corrupted = await http.get(report_path)
        assert corrupted.status_code == 200, corrupted.text
        assert not corrupted.json()["publish_eligible"]
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            document.vector_index = original_index
            document.subjects = []
            await session.commit()
        revoked = await http.get(report_path)
        assert revoked.status_code == 200, revoked.text
        assert not revoked.json()["publish_eligible"]
        async with db.SessionLocal() as session:
            assert await report.check_release(session, agent, actual["report_id"]) is not None


def test_scope_is_additive_and_does_not_change_existing_policy():
    base = db.AgentVersion(config={"tools": []})
    assert quality.evaluation_scope(base) == "model-free-public-exact-text"
    base.config = {"synthetic_rag": {"document_id": "legacy"}}
    assert quality.evaluation_scope(base) == "local-synthetic-extractive-keyword-source-hash-and-exact-answer-v1"
    base.config = {"synthetic_rag": {"search": {"mode": "hybrid", "rerank": True}}}
    assert quality.evaluation_scope(base).endswith("source-hash-and-exact-answer-v2")
    assert report.policy()["scope"] == "model-free-public-exact-text"
