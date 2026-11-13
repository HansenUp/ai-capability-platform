"""Independent offline-model integrity and signed content-read security checks.

Agent rows are fixtures; actual Runs use production HTTP. SQL/model-file edits
are fault injection in private data only, never evidence of UI business completion.
"""

from __future__ import annotations

import json
import os
import shutil
from copy import deepcopy

import httpx
import pytest
from test_r2_rag_retrieval import source  # noqa: F401 -- real RSA/JWKS fixture
from test_r2_rag_search_security import agent_fixture

from ai_contract import RunEventType
from runtime.api import messages
from runtime.main import app
from runtime.quality.common import digest
from runtime.rag import neural_models
from runtime.rag.models import RagDocument
from runtime.state import db


@pytest.fixture
def required_models():
    if not neural_models.model_catalog()["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_MODELS") == "1":
            pytest.fail("required actual pretrained models unavailable")
        pytest.skip("explicit local pretrained models required")
    return neural_models._root()


def headers(principal):
    return {"Authorization": "Bearer " + principal.token}


async def indexed(source, monkeypatch):  # noqa: F811 -- fixture passed from test
    document, principal, config, provider = source
    monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        result = await http.post(f"/v1/rag/documents/{document.document_id}/neural-index", headers=headers(principal))
    assert result.status_code == 200, result.text
    body = result.json()
    config = deepcopy(config)
    config["synthetic_rag"]["search"] = {
        "mode": "hybrid",
        "rerank": True,
        "vector_index_digest": body["neural_index_digest"],
        "neural": {"embedding_digest": body["embedding_manifest_digest"], "reranker_digest": body["reranker_manifest_digest"]},
    }
    return document, principal, config, provider


async def actual_run(principal, config):
    agent_id = await agent_fixture(principal, config)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        result = await http.post(
            "/v1/messages",
            headers=headers(principal),
            json={
                "agent_id": agent_id,
                "agent_version": "1",
                "messages": [{"role": "user", "content": "发票报销审批期限"}],
                "stream": False,
            },
        )
        assert result.status_code == 200, result.text
        run_id = result.json()["run_id"]
        events = await http.get(f"/v1/runs/{run_id}/events", headers=headers(principal))
        assert events.status_code == 200
        retrieved = [row for row in events.json() if row["type"] == "rag.retrieved"]
        assert len(retrieved) == 1 and retrieved[0]["payload"]["schema"] == "local-pretrained-rag-v3"
        assert retrieved[0]["payload"]["stages"]["rerank"]
    return run_id


def test_hot_embedding_and_reranker_caches_still_reject_missing_installation(required_models, monkeypatch, tmp_path):
    assert len(neural_models.embed_texts(["设备保修期限为三十个月。"])[0]) == 384
    scores = neural_models.rerank_pairs("保修多久", ["今天阳光明媚。"])
    assert scores[0] < 0  # A raw cross-encoder logit is valid, not a probability.
    monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path / "missing"))
    for call in [
        lambda: neural_models.embed_texts(["设备保修期限为三十个月。"]),
        lambda: neural_models.rerank_pairs("保修多久", ["今天阳光明媚。"]),
    ]:
        with pytest.raises(neural_models.NeuralModelError):
            call()
    assert neural_models.model_catalog()["available"] is False


@pytest.mark.parametrize("filename", ["tokenizer.json", "config.json", "onnx/model_qint8_arm64.onnx"])
def test_same_size_local_metadata_tamper_is_rejected_after_cache_warm(required_models, monkeypatch, tmp_path, filename):
    # Independent copies only: retained original model weights are never modified/hardlinked.
    copied = tmp_path / "models"
    shutil.copytree(required_models, copied)
    try:
        monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(copied))
        assert neural_models.embed_texts(["合成保修文档"])
        file = copied / "embedding" / filename
        raw = file.read_bytes()
        file.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
        with pytest.raises(neural_models.NeuralModelError) as error:
            neural_models.embed_texts(["合成保修文档"])
        assert error.value.code == "RAG_NEURAL_MODELS_INVALID"
        assert neural_models.model_catalog()["available"] is False
    finally:
        shutil.rmtree(copied)


def test_dependency_version_drift_rejected_even_after_cache_warm(required_models, monkeypatch):
    neural_models.embed_texts(["合成保修文档"])
    original = neural_models.importlib.metadata.version
    monkeypatch.setattr(
        neural_models.importlib.metadata, "version", lambda name: "forged-runtime" if name == "onnxruntime" else original(name)
    )
    with pytest.raises(neural_models.NeuralModelError) as error:
        neural_models.embed_texts(["合成保修文档"])
    assert error.value.code == "RAG_NEURAL_MODELS_INVALID"


@pytest.mark.parametrize(
    "lock",
    [
        {"protocol": "local-pretrained-onnx-lock-v1"},
        {"protocol": "local-pretrained-onnx-lock-v1", "embedding": {}, "reranker": {}},
    ],
)
async def test_malformed_source_lock_returns_controlled_unavailable(source, monkeypatch, tmp_path, lock):  # noqa: F811
    root = tmp_path / "source"
    (root / "docs/models").mkdir(parents=True)
    (root / "docs/models/rag-neural-models.json").write_text(json.dumps(lock))
    monkeypatch.setattr(neural_models, "_source_root", lambda: root)
    _, principal, _, _ = source
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.get("/v1/rag/models", headers=headers(principal))
    assert response.status_code == 503, response.text
    assert str(root) not in response.text and "Traceback" not in response.text


async def test_catalog_never_exposes_model_root_or_credential(source, required_models):  # noqa: F811
    _, principal, _, _ = source
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.get("/v1/rag/models", headers=headers(principal))
    assert response.status_code == 200 and response.json()["available"]
    assert str(required_models) not in response.text and principal.token not in response.text
    assert response.json()["embedding"]["revision"] and response.json()["reranker"]["revision"]


async def test_acl_precedes_model_inference_and_old_keyword_needs_no_models(source, required_models, monkeypatch, tmp_path):  # noqa: F811
    document, principal, config, _ = await indexed(source, monkeypatch)
    calls = []

    def unexpected(*_args):
        calls.append(True)
        raise AssertionError("unauthorized pretrained inference")

    monkeypatch.setattr(neural_models, "embed_texts", unexpected)
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, document.document_id)
        row.subjects = []
        await session.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.post("/v1/rag/search", headers=headers(principal), json={"config": config, "query": "报销"})
        assert response.status_code == 404 and calls == []
        async with db.SessionLocal() as session:
            row = await session.get(RagDocument, document.document_id)
            row.subjects = [principal.subject]
            await session.commit()
        monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path / "missing"))
        legacy = deepcopy(config)
        legacy["synthetic_rag"].pop("search")
        response = await http.post("/v1/rag/search", headers=headers(principal), json={"config": legacy, "query": "报销"})
        assert response.status_code == 200 and response.json()["schema"] == "local-synthetic-rag-v1"
        assert calls == []


async def test_actual_run_sources_and_loaded_stream_recheck_model_installation(source, required_models, monkeypatch, tmp_path):  # noqa: F811
    _, principal, config, _ = await indexed(source, monkeypatch)
    run_id = await actual_run(principal, config)
    stream = messages.tail_run(run_id, principal=principal)
    assert (await anext(stream)).type == RunEventType.RUN_CREATED
    monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path / "missing"))
    remaining = [row async for row in stream]
    assert not any(getattr(row, "type", None) in {RunEventType.RAG_RETRIEVED, RunEventType.MODEL_RESPONSE} for row in remaining)
    await stream.aclose()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        for suffix in ["events", "stream", "inspector"]:
            response = await http.get(f"/v1/runs/{run_id}/{suffix}", headers=headers(principal))
            assert response.status_code == 404 and "rag.retrieved" not in response.text


async def test_corrupt_pretrained_index_cannot_be_published_with_matching_forged_digest(source, required_models, monkeypatch):  # noqa: F811
    document, principal, config, provider = await indexed(source, monkeypatch)
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, document.document_id)
        bad = deepcopy(row.neural_index)
        bad["chunks"][0]["vector"][0] += 0.2
        row.neural_index, row.neural_digest = bad, digest(bad)
        config["synthetic_rag"]["search"]["vector_index_digest"] = row.neural_digest
        await session.commit()
    agent_id = await agent_fixture(principal, config, "draft")
    token = provider.token({"sub": "alice", "tenant": principal.tenant_id, "realm_access": {"roles": ["platform-admin"]}})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.post(
            f"/admin/agents/{agent_id}/versions/1/publish?tenant_id={principal.tenant_id}",
            headers={"Authorization": "Bearer " + token},
            json={"rollout_percent": 0, "rollout_allowlist": [principal.subject]},
        )
    assert response.status_code == 409 and "RAG_NEURAL_INDEX_INVALID" in response.text
