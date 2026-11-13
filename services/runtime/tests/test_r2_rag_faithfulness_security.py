"""Independent actual-model negative and release checks; faults are private only."""
from __future__ import annotations

import json
import os
import shutil
import time
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from test_r2_rag_retrieval import source  # noqa: F401 -- private migrated DB and real signed JWT

from runtime.main import app
from runtime.quality import common, datasets, report
from runtime.rag import faithfulness, generative_model, quality, retrieval, semantic_models
from runtime.rag.models import RagDocument
from runtime.state import db

TEXT = "设备保修期限为30个月。保修期内可免费维修。"
QUERY = "设备的保修期限是多久？"


@pytest.fixture
def required(monkeypatch):
    for name in ("RUNTIME_RAG_NEURAL", "RUNTIME_RAG_GENERATIVE", "RUNTIME_RAG_FAITHFULNESS"):
        monkeypatch.setenv(name, "1")
    spec = semantic_models.model_catalog()
    if not spec["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_SEMANTIC") == "1":
            pytest.fail("required actual local semantic model unavailable")
        pytest.skip("explicit local semantic model preparation required")
    return spec


def auth(principal):
    return {"Authorization": "Bearer " + principal.token}


def evidence(text):
    return {"text": text, "chunk_sha256": retrieval.digest(text)}


@pytest.mark.parametrize("answer,sources,query", [
    ("设备并非保修30个月。[1]", [TEXT], QUERY),
    ("设备保修30个月。[2]", [TEXT, "设备可以离线使用。"], QUERY),
    ("设备保修30个月，而且电池终身免费更换。[1]", [TEXT], QUERY),
    ("设备保修30个月。[1]", [TEXT], "保修多久并且可以免费维修吗？"),
    ("蓝鲸设备保修24个月。[1]", ["蓝鲸设备保修18个月，白鹭设备保修24个月。"], "蓝鲸设备保修多久？"),
    ("设备保修24个月。[1]", ["蓝鲸设备保修18个月，白鹭设备保修24个月。"], "蓝鲸设备保修多久？"),
    ("设备保修24个月。[1]", ["设备保修24个月。设备保修12个月。"], "设备保修多久？"),
    ("设备保修24个月。[1]", ["设备保修24个月。设备可免费维修。"], "设备保修多久是否免费维修？"),
])
def test_actual_independent_negatives_never_pass(required, answer, sources, query):
    value = faithfulness.evaluate(answer, list(map(evidence, sources)), query, answer,
                                  model_digest=required["manifest_digest"])
    assert value["passed"] is False, value
    assert value["status"] in {"failed", "unknown"}
    assert value["reason_codes"]


def test_warm_semantic_cache_rejects_missing_corrupt_and_dependency_drift(required, monkeypatch, tmp_path):
    pair = ("设备保修30个月。", "设备保修期限是30个月。")
    expected = required["manifest_digest"]
    original = semantic_models._root()
    assert semantic_models.infer(*pair, expected)["entailment"] > .8
    with monkeypatch.context() as change:
        change.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(tmp_path / "missing"))
        with pytest.raises(semantic_models.SemanticModelError):
            semantic_models.infer(*pair, expected)
    copied = tmp_path / "private-nli-fault"
    try:
        copied.mkdir()
        for name in required["files"]:
            shutil.copyfile(original / name, copied / name)
        with monkeypatch.context() as change:
            change.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(copied))
            assert semantic_models.infer(*pair, expected)["entailment"] > .8
            with (copied / "model.onnx").open("r+b") as stream:
                first = stream.read(1)
                stream.seek(0)
                stream.write(bytes([first[0] ^ 1]))
            with pytest.raises(semantic_models.SemanticModelError):
                semantic_models.infer(*pair, expected)
    finally:
        shutil.rmtree(copied, ignore_errors=True)
    actual_version = semantic_models.importlib.metadata.version
    with monkeypatch.context() as change:
        change.setattr(semantic_models.importlib.metadata, "version",
                       lambda package: "0.0.0" if package == "onnxruntime" else actual_version(package))
        with pytest.raises(semantic_models.SemanticModelError):
            semantic_models.verify_model(expected)
    assert semantic_models.verify_model(expected)["manifest_digest"] == expected


async def strict_agent(http, principal, semantic):
    uploaded = await http.post("/v1/rag/documents", json={"request_id": str(uuid4()), "filename": "synthetic-independent.txt",
                                                        "content": TEXT, "synthetic": True})
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    built = await http.post(f"/v1/rag/documents/{document['document_id']}/neural-index")
    assert built.status_code == 200, built.text
    doc = built.json()
    config = {"tools": [], "synthetic_rag": {"document_id": doc["document_id"], "version": "1", "sha256": doc["sha256"], "top_k": 1,
        "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": doc["neural_index_digest"],
                   "neural": {"embedding_digest": doc["embedding_manifest_digest"], "reranker_digest": doc["reranker_manifest_digest"]}},
        "generation": {"model_digest": generative_model.public_manifest()["manifest_digest"],
                       "evaluation": {"model_digest": semantic["manifest_digest"], "policy_version": "cited-claims-nli-v1"}}}}
    ident = "faith-security-" + uuid4().hex[:12]
    async with db.SessionLocal() as session:
        agent = db.AgentVersion(agent_id=ident, version="1", tenant_id=principal.tenant_id, harness="mock", model_alias="mock",
                               system_prompt="请简洁回答，只依据给定资料并标注编号引用。", config=config, status="published",
                               rollout_percent=0, rollout_allowlist=[principal.subject])
        session.add(agent)
        await session.commit()
    return agent, doc


async def actual_run(http, agent, query=QUERY):
    response = await http.post("/v1/messages", json={"agent_id": agent.agent_id, "agent_version": "1", "stream": False,
                                                  "messages": [{"role": "user", "content": query}]})
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    read = await http.get(f"/v1/runs/{run_id}")
    if read.status_code != 200 or read.json()["state"] != "completed":
        events = await http.get(f"/v1/runs/{run_id}/events")
        pytest.fail("actual generation failed: " + events.text)
    return {"run_id": run_id, "fields": ["input", "output"], "expected_last_seq": read.json()["last_seq"]}


async def capture(http, body):
    preview = await http.post("/v1/quality/captures/preview", json=body)
    assert preview.status_code == 200, preview.text
    saved = await http.post("/v1/quality/captures", json=body | {"request_id": str(uuid4()), "consent": True,
                                                             "preview_digest": preview.json()["preview_digest"]})
    assert saved.status_code == 200, saved.text
    return saved.json(), preview.json()["rag_evidence"]["quality_evaluation"]


async def regression(http, agent, captures):
    created = await http.post("/v1/quality/datasets", json={"request_id": str(uuid4()), "agent_id": agent.agent_id,
                                                         "name": "Independent synthetic quality", "capture_ids": captures})
    assert created.status_code == 201, created.text
    dataset = created.json()
    frozen = await http.post(f"/v1/quality/datasets/{dataset['dataset_id']}/freeze",
                             json={"request_id": str(uuid4()), "expected_revision": dataset["revision"]})
    assert frozen.status_code == 200, frozen.text
    started = await http.post("/v1/quality/regressions", json={"request_id": str(uuid4()), "dataset_id": dataset["dataset_id"],
        "agent_id": agent.agent_id, "agent_version": "1", "expected_config_digest": common.config_digest(agent), "consent": True})
    assert started.status_code == 200, started.text
    path = f"/v1/quality/regressions/{started.json()['regression_id']}/report"
    response = await http.get(path)
    assert response.status_code == 200, response.text
    return dataset, path, response.json()


async def test_actual_unknown_cannot_be_diluted_and_tampered_capture_reference_models_reject(source, required, monkeypatch, tmp_path):  # noqa: F811
    from runtime.api.quality_capture import QualityCapture

    _, principal, _, provider = source
    # Repeated real CPU-model fault/recovery checks can exceed the default 5m
    # fixture JWT. Pin a long-lived signed synthetic identity for this scenario;
    # explicitly expired credentials are still tested below without grace bypass.
    token = provider.token({"sub": "alice", "tenant": principal.tenant_id, "exp": int(time.time()) + 3600})
    principal = replace(principal, token=token)
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "0.5")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=auth(principal)) as http:
        agent, _ = await strict_agent(http, principal, required)
        good, good_score = await capture(http, await actual_run(http, agent))
        assert good_score["passed"], good_score
        bad, unknown = await capture(http, await actual_run(http, agent, "设备的保修政策是什么？请用一句话并引用资料编号回答。"))
        assert not unknown["passed"] and unknown["status"] == "unknown", unknown
        _, _, blocked = await regression(http, agent, [good["capture_id"], bad["capture_id"]])
        assert blocked["pass_rate"] == .5, blocked
        assert not blocked["publish_eligible"]
        assert "FAITHFULNESS_CASES_NOT_ALL_PASSED" in blocked["reasons"]
        async with db.SessionLocal() as session:
            assert await report.check_release(session, agent, blocked["report_id"]) is not None
        frozen, path, valid = await regression(http, agent, [good["capture_id"]])
        assert valid["publish_eligible"], valid
        management = report.management_summary(valid)
        assert "cases" not in management["quality_evaluation"]
        assert good["capture_id"] not in str(management) and TEXT not in str(management)

        # Capture metadata is not an editable source of authoritative semantic scores.
        async with db.SessionLocal() as session:
            stored = await session.get(QualityCapture, good["capture_id"])
            original = deepcopy(stored.source_binding)
        for field in ("policy_digest", "model_digest", "reference_sha256", "claim_probability", "source_sha256"):
            altered = deepcopy(original)
            evaluated = altered["rag_evidence"]["quality_evaluation"]
            if field == "claim_probability":
                evaluated["claims"][0]["evidence"][0]["probabilities"]["entailment"] = .01
            elif field == "source_sha256":
                evaluated["claims"][0]["evidence"][0][field] = "0" * 64
            else:
                evaluated[field] = "0" * 64
            async with db.SessionLocal() as session:
                stored = await session.get(QualityCapture, good["capture_id"])
                stored.source_binding = altered
                await session.commit()
            rejected = await http.post("/v1/quality/datasets", json={"request_id": str(uuid4()), "agent_id": agent.agent_id,
                "name": "fault injection", "capture_ids": [good["capture_id"]]})
            assert rejected.status_code == 409, (field, rejected.text)
        async with db.SessionLocal() as session:
            stored = await session.get(QualityCapture, good["capture_id"])
            stored.source_binding = original
            dataset = await session.get(datasets.QualityDataset, frozen["dataset_id"])
            original_cases = deepcopy(dataset.frozen_cases)
            changed = deepcopy(original_cases)
            changed[0]["expected_output"] = "设备不是保修30个月。[1]"
            dataset.frozen_cases = changed
            await session.commit()
        denied = await http.get(path)
        assert denied.status_code == 200 and not denied.json()["publish_eligible"], denied.text
        async with db.SessionLocal() as session:
            dataset = await session.get(datasets.QualityDataset, frozen["dataset_id"])
            dataset.frozen_cases = original_cases
            await session.commit()
        restored = await http.get(path)
        assert restored.json()["publish_eligible"], restored.text
        expired = provider.token({"sub": "alice", "tenant": principal.tenant_id, "exp": int(time.time()) - 1})
        http.headers["Authorization"] = "Bearer " + expired
        expired_report = await http.get(path)
        assert expired_report.status_code == 401 or (
            expired_report.status_code == 200 and expired_report.json()["publish_eligible"] is False
        ), expired_report.text
        http.headers["Authorization"] = "Bearer " + token
        refreshed = await http.get(path)
        assert refreshed.json()["publish_eligible"], refreshed.text
        with monkeypatch.context() as unavailable:
            unavailable.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(tmp_path / "missing-semantic"))
            denied = await http.get(path)
            assert denied.status_code == 200 and not denied.json()["publish_eligible"], denied.text
            async with db.SessionLocal() as session:
                assert await report.check_release(session, agent, valid["report_id"]) is not None
        assert (await http.get(path)).json()["publish_eligible"]
        async with db.SessionLocal() as session:
            row = await session.get(db.AgentVersion, agent.id)
            original_config = deepcopy(row.config)
            changed = deepcopy(row.config)
            changed["synthetic_rag"]["generation"]["evaluation"]["model_digest"] = "0" * 64
            row.config = changed
            await session.commit()
        denied = await http.get(path)
        assert denied.status_code == 200 and not denied.json()["publish_eligible"], denied.text
        async with db.SessionLocal() as session:
            row = await session.get(db.AgentVersion, agent.id)
            row.config = original_config
            await session.commit()

        # Revoke after actual semantic inference; fresh checks must block report/release.
        actual_assess = quality.assess
        calls = []

        async def revoke_after_assessment(*args, **kwargs):
            result = await actual_assess(*args, **kwargs)
            calls.append(result["status"])
            async with db.SessionLocal() as session:
                document = await session.get(RagDocument, agent.config["synthetic_rag"]["document_id"])
                document.active = False
                await session.commit()
            return result
        monkeypatch.setattr(quality, "assess", revoke_after_assessment)
        revoked = await http.get(path)
        assert calls and revoked.status_code == 200 and not revoked.json()["publish_eligible"], revoked.text
        async with db.SessionLocal() as session:
            assert await report.check_release(session, agent, valid["report_id"]) is not None


async def test_actual_semantic_preview_rechecks_revocation_and_catalog_hides_paths(source, required, monkeypatch, tmp_path):  # noqa: F811
    _, principal, _, _ = source
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=auth(principal)) as http:
        catalog = await http.get("/v1/rag/evaluation-model")
        assert catalog.status_code == 200 and catalog.json()["protocol"] == "local-rag-evaluation-model-v1", catalog.text
        assert str(semantic_models._root()) not in catalog.text and principal.token not in catalog.text
        agent, document = await strict_agent(http, principal, required)
        body = await actual_run(http, agent)
        original = quality.assess
        calls = []

        async def revoke_after_actual(*args, **kwargs):
            result = await original(*args, **kwargs)
            calls.append(result["passed"])
            async with db.SessionLocal() as session:
                row = await session.get(RagDocument, document["document_id"])
                row.subjects = []
                await session.commit()
            return result
        monkeypatch.setattr(quality, "assess", revoke_after_actual)
        denied = await http.post("/v1/quality/captures/preview", json=body)
        assert calls and denied.status_code in {403, 404, 409}, denied.text
        assert "rag_evidence" not in denied.json() and "expected_output" not in denied.json()
        # Fault only a temporary lock path, never the candidate source or real weights.
        fake = tmp_path / "fake-source"
        (fake / "docs/models").mkdir(parents=True)
        bad = deepcopy(required)
        bad.pop("revision")
        (fake / "docs/models/rag-semantic-model.json").write_text(json.dumps(bad))
        monkeypatch.setattr(semantic_models, "_source_root", lambda: fake)
        rejected = await http.get("/v1/rag/evaluation-model")
        assert rejected.status_code == 503 and str(fake) not in rejected.text, rejected.text
