"""The explicitly approved second candidate cannot mutate or replace prior locks."""
from copy import deepcopy
import hashlib
import json

import pytest

from runtime.execution import builder_model14 as model


def test_independent_official_14b_manifest_is_bounded():
    spec = model.manifest()
    assert spec["model_id"] == "Qwen/Qwen2.5-14B-Instruct-GGUF"
    assert spec["license"] == "apache-2.0"
    assert spec["parameters"]["timeout_seconds"] == 180
    assert sum(item["size"] for name, item in spec["files"].items() if name.endswith(".gguf")) == 8988110496
    assert spec["manifest_digest"] != spec["engine_origin_manifest_digest"]


@pytest.mark.parametrize("change", ["weight", "revision", "parameters", "engine", "extra"])
def test_rehashed_lock_cannot_change_official_14b_identity(tmp_path, monkeypatch, change):
    spec = deepcopy(model.manifest())
    if change == "weight":
        spec["files"][spec["weight"]]["sha256"] = "a" * 64
    elif change == "revision":
        spec["revision"] = "0" * 40
    elif change == "parameters":
        spec["parameters"]["threads"] = 8
    elif change == "engine":
        spec["files"]["engine/llama-completion"]["sha256"] = "a" * 64
    else:
        spec["files"]["outside"] = {"size": 1, "sha256": "a" * 64}
    spec.pop("manifest_digest")
    spec["manifest_digest"] = hashlib.sha256(json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    path = tmp_path / "docs/models/builder-planner-qwen14b.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(spec))
    monkeypatch.setattr(model, "source_root", lambda: tmp_path)
    with pytest.raises(ValueError):
        model.manifest()


def test_14b_missing_artifacts_never_fall_back(tmp_path, monkeypatch):
    monkeypatch.setattr(model, "root", lambda: tmp_path)
    with pytest.raises(ValueError, match="artifact unavailable"):
        model.verify()


def test_explicit_14b_selector_never_invokes_7b_fallback(monkeypatch):
    from runtime.execution import builder_planner as planner
    monkeypatch.setenv("RUNTIME_BUILDER_MODEL", model.MODEL)
    def missing():
        raise ValueError("selected14-artifact-unavailable")
    def wrong():
        raise AssertionError("must not invoke7b")
    monkeypatch.setattr(model, "verify", missing)
    monkeypatch.setattr(planner.builder_model, "verify", wrong)
    with pytest.raises(ValueError, match="selected14-artifact-unavailable"):
        planner.infer(planner.PlanInput(message="hello"))
