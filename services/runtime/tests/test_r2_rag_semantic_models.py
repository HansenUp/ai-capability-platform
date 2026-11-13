"""Actual multilingual NLI and its fail-closed locked local adapter."""
from __future__ import annotations

import json
import os
from copy import deepcopy

import pytest

from runtime.quality.common import digest
from runtime.rag import semantic_models as model


@pytest.fixture
def available():
    spec = model.model_catalog()
    if not spec["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_SEMANTIC") == "1":
            pytest.fail("required actual semantic NLI model unavailable")
        pytest.skip("explicit local semantic model preparation required")
    return spec


def test_manifest_locks_full_pair_cpu_labels_and_reproducible_model():
    spec = model.public_manifest()
    assert len(spec["revision"]) == 40
    assert spec["license"] == "mit"
    assert spec["parameters"]["truncation"] is False
    assert spec["parameters"]["labels"] == ["entailment", "neutral", "contradiction"]
    assert spec["parameters"]["providers"] == ["CPUExecutionProvider"]
    assert spec["files"]["model.onnx"]["sha256"] == "79f8cda2b1230585a95ea0514a6f1bd21c5c986ba0529bb3261213a3e195fa6e"


@pytest.mark.parametrize("change", [
    {"parameters": {}}, {"files": []}, {"revision": "main"},
    {"parameters": {"max_pair_tokens": 512, "truncation": True}},
])
def test_malformed_lock_is_a_controlled_failure(change, monkeypatch, tmp_path):
    spec = deepcopy(model.public_manifest()) | change
    spec["manifest_digest"] = digest({k: v for k, v in spec.items() if k != "manifest_digest"})
    root = tmp_path / "source"
    (root / "docs/models").mkdir(parents=True)
    (root / "docs/models/rag-semantic-model.json").write_text(json.dumps(spec))
    monkeypatch.setattr(model, "_source_root", lambda: root)
    with pytest.raises(model.SemanticModelError):
        model.public_manifest()


def test_wrong_digest_and_missing_models_never_fall_back(monkeypatch, tmp_path):
    spec = model.public_manifest()
    with pytest.raises(model.SemanticModelError, match="changed"):
        model.verify_model("a" * 64)
    monkeypatch.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(tmp_path))
    assert model.model_catalog()["available"] is False
    with pytest.raises(model.SemanticModelError, match="unavailable"):
        model.infer("设备保修30个月。", "设备有保修。", spec["manifest_digest"])


@pytest.mark.parametrize("pairs", [[], [("", "内容")], [("内容", " " )], [("x" * 4001, "内容")], [("a", "b")] * 65])
def test_invalid_pair_batch_fails_before_model_loading(pairs):
    with pytest.raises(model.SemanticModelError) as failure:
        model.infer_many(pairs, "a" * 64)
    assert failure.value.code == "RAG_SEMANTIC_INPUT_INVALID"


def test_actual_nli_multilingual_support_negation_and_irrelevant(available):
    premise = "设备保修期限为30个月。保修期间出现故障，可以申请免费维修。"
    pairs = [
        (premise, "设备享有30个月保修。"),
        (premise, "设备不享有保修。"),
        (premise, "今天会下雨。"),
        ("Alice负责设备维修，Bob负责配送。", "Bob负责设备维修。"),
        (premise, "设备保修期限是3个月。"),
        ("The device is covered by a thirty-month warranty.", "The device has a warranty."),
    ]
    scores = model.infer_many(pairs, available["manifest_digest"])
    for row in scores:
        assert set(row) == {"entailment", "neutral", "contradiction"}
        assert sum(row.values()) == pytest.approx(1)
        assert all(0 <= value <= 1 for value in row.values())
    assert scores[0]["entailment"] > .8
    assert scores[1]["contradiction"] > scores[1]["entailment"]
    assert scores[2]["neutral"] > scores[2]["entailment"]
    assert scores[3]["contradiction"] > scores[3]["entailment"]
    assert scores[4]["contradiction"] > scores[4]["entailment"]
    assert scores[5]["entailment"] > .8


def test_actual_full_pair_token_limit_never_truncates(available):
    with pytest.raises(model.SemanticModelError) as failure:
        model.infer("保修期限。" * 500, "设备保修30个月。", available["manifest_digest"])
    assert failure.value.code == "RAG_SEMANTIC_CONTEXT_EXCEEDED"


def test_actual_warm_result_cache_still_rejects_model_root_change(available, monkeypatch, tmp_path):
    premise, claim = "设备保修30个月。", "设备有保修。"
    assert model.infer(premise, claim, available["manifest_digest"])["entailment"] > .8
    monkeypatch.setenv("RUNTIME_RAG_SEMANTIC_ROOT", str(tmp_path))
    with pytest.raises(model.SemanticModelError, match="unavailable"):
        model.infer(premise, claim, available["manifest_digest"])


def test_actual_dependency_version_drift_rejects_even_warm_cache(available, monkeypatch):
    original = model.importlib.metadata.version
    monkeypatch.setattr(model.importlib.metadata, "version", lambda name: "0.0.0" if name == "onnxruntime" else original(name))
    with pytest.raises(model.SemanticModelError, match="dependency"):
        model.infer("设备保修30个月。", "设备有保修。", available["manifest_digest"])


def test_actual_score_is_independent_of_batch_companions(available):
    pair = ("设备保修期限为30个月。", "设备享有30个月保修。")
    model._scores.clear()
    single = model.infer(*pair, available["manifest_digest"])
    model._scores.clear()
    together = model.infer_many([("配送通常需要7天。", "配送只需1天。"), pair], available["manifest_digest"])[1]
    assert single == together
