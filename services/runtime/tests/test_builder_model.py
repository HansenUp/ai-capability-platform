"""New planner lock is independent of old RAG; unknown/mutated policy fails closed."""
import copy
import hashlib
import json

import pytest

from runtime.execution import builder_model as model


def write_lock(root, spec):
    path = root / "docs/models/builder-planner-qwen7b.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    spec = copy.deepcopy(spec)
    spec.pop("manifest_digest", None)
    encoded = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    spec["manifest_digest"] = hashlib.sha256(encoded).hexdigest()
    path.write_text(json.dumps(spec), encoding="utf8")


def test_fixed_public_candidate_is_independent_and_bounded():
    spec = model.manifest()
    assert spec["model_id"] == "Qwen/Qwen2.5-7B-Instruct-GGUF"
    assert spec["license"] == "apache-2.0"
    assert spec["parameters"]["context_tokens"] == 4096
    assert spec["parameters"]["max_output_tokens"] == 512
    assert sum(v['size'] for k,v in spec['files'].items() if k.endswith('.gguf')) == 4683073632
    assert spec["manifest_digest"] != spec["engine_origin_manifest_digest"]


@pytest.mark.parametrize("change", ["parameters", "revision", "engine", "extra_file"])
def test_rehashed_but_unsupported_lock_cannot_change_inference_identity(tmp_path, monkeypatch, change):
    spec = model.manifest()
    if change == "parameters":
        spec["parameters"]["offline"] = False
    elif change == "revision":
        spec["revision"] = "0" * 40
    elif change == "engine":
        spec["files"]["engine/llama-completion"]["sha256"] = "0" * 64
    else:
        spec["files"]["../../outside"] = {"size": 1, "sha256": "0" * 64}
    write_lock(tmp_path, spec)
    monkeypatch.setattr(model, "source_root", lambda: tmp_path)
    with pytest.raises(ValueError):
        model.manifest()


def test_missing_new_model_never_falls_back_to_old_weight(tmp_path, monkeypatch):
    monkeypatch.setattr(model, "root", lambda: tmp_path)
    with pytest.raises(ValueError, match="artifact unavailable"):
        model.verify()
