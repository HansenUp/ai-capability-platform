"""Actual locked ONNX inference plus fail-closed artifact/dependency tests."""

from __future__ import annotations

import math
import os

import pytest

from runtime.rag import neural_models as models


@pytest.fixture
def available():
    catalog = models.model_catalog()
    if not catalog["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_MODELS") == "1":
            pytest.fail("required actual local pretrained models unavailable")
        pytest.skip("explicit pretrained model download required")
    return catalog


def test_actual_pretrained_embeddings_retrieve_chinese_without_manual_concept_lexicon(available):
    # Clear inference cache: this assertion must execute the real ONNX graph.
    models._embed_cached.cache_clear()
    vectors = models.embed_texts(["这台机器坏了可以免费维修多久？", "设备保修期限为三十个月。", "今天天气晴朗适合郊游。"])
    assert len(vectors) == 3 and all(len(row) == 384 for row in vectors)
    assert all(all(math.isfinite(v) for v in row) for row in vectors)

    def similarity(row):
        return sum(a * b for a, b in zip(vectors[0], row, strict=True))

    assert similarity(vectors[1]) > similarity(vectors[2]) + 0.1
    assert abs(sum(v * v for v in vectors[0]) - 1) < 1e-6


def test_actual_neural_cross_encoder_scores_relevant_chinese_pair_higher(available):
    models._rerank_cached.cache_clear()
    scores = models.rerank_pairs("这台机器坏了可以免费维修多久？", ["今天天气晴朗适合郊游。", "设备保修期限为三十个月。"])
    assert scores[1] > scores[0] + 1
    assert all(math.isfinite(score) for score in scores)
    assert models.rerank_pairs("这台机器坏了可以免费维修多久？", ["今天天气晴朗适合郊游。", "设备保修期限为三十个月。"]) == scores


def test_manifest_is_content_bound_and_bound_model_digest_cannot_change(available):
    models.assert_model_digests(available["embedding"]["manifest_digest"], available["reranker"]["manifest_digest"])
    with pytest.raises(models.NeuralModelError, match="manifest changed"):
        models.assert_model_digests("0" * 64, available["reranker"]["manifest_digest"])
    for spec in [available["embedding"], available["reranker"]]:
        assert len(spec["revision"]) == 40 and spec["license"] == "apache-2.0"
        assert spec["truncation"] == "right-longest-first" and spec["threads"] == 1
        assert not any("path" in key for key in spec)


def test_missing_artifacts_never_fall_back_to_synthetic_embedding(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path))
    assert models.model_catalog()["available"] is False
    with pytest.raises(models.NeuralModelError) as failure:
        models.embed_texts(["hello"])
    assert failure.value.code == "RAG_NEURAL_MODELS_UNAVAILABLE"


def test_corrupt_artifact_is_rejected_before_onnx_session(tmp_path, monkeypatch):
    spec = models._lock()["embedding"]
    name = next(iter(spec["files"]))
    artifact = tmp_path / "embedding" / name
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"corrupted")
    monkeypatch.setenv("RUNTIME_RAG_MODEL_ROOT", str(tmp_path))
    with pytest.raises(models.NeuralModelError) as failure:
        models.embed_texts(["hello"])
    assert failure.value.code in {"RAG_NEURAL_MODELS_INVALID", "RAG_NEURAL_MODELS_UNAVAILABLE"}


def test_dependency_version_mismatch_rejected(monkeypatch):
    real = models.importlib.metadata.version
    monkeypatch.setattr(models.importlib.metadata, "version", lambda name: "changed" if name == "onnxruntime" else real(name))
    with pytest.raises(models.NeuralModelError) as failure:
        models.embed_texts(["hello"])
    assert failure.value.code == "RAG_NEURAL_MODELS_INVALID"


@pytest.mark.parametrize("texts", [[], [""], ["a" * 4001], ["a"] * 148])
def test_bounded_input_rejected_without_inference(texts):
    with pytest.raises(models.NeuralModelError) as failure:
        models.embed_texts(texts)
    assert failure.value.code == "RAG_NEURAL_INPUT_INVALID"
