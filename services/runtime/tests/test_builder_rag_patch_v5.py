"""Independent v5 compiler: no model, HTTP, DB or catalog IO."""
import hashlib
from copy import deepcopy

import pytest

from runtime.execution import builder_planner as old
from runtime.execution import builder_rag_candidates as rag
from runtime.execution import builder_rag_patch_v5 as v5


def profile():
    pin = {"document_id": "0a940185-8627-41d0-8ad5-e5736f9c2064", "version": "1", "sha256": "a" * 64}
    return {"profile_id": "local-synthetic-keyword-v1", "mode": "keyword", "document": {**pin, "filename": "public.txt"},
            "model_alias": "default-chat", "harness": "mock", "config": {"tools": [], "data_class": "public",
            "synthetic_rag": {**pin, "top_k": 3}}}


def context(profile_value=None, status="verified_matches"):
    value = profile_value or profile()
    result = {"protocol": "builder-rag-planning-context-v1", "status": status,
              "items": [{"profile_ref": rag.profile_ref(value), "profile": value}] if status == "verified_matches" else [],
              "complete": False, "selection_is_authorization": False}
    result["context_digest"] = hashlib.sha256(rag.canonical(result).encode()).hexdigest()
    return v5.RagObservationContext.model_validate(result)


def plan(*others, selected=None):
    return v5.PatchPlanV5.model_validate({"decision": "propose", "operations": [
        {"op": "apply_rag_profile", "profile_ref": selected or rag.profile_ref(profile())}, *others], "question": None})


def base():
    return {"system_prompt": "old", "model_alias": "default-chat", "harness": None,
            "config": {"opaque": {"constructor": "existing"}}}


def test_apply_rag_and_persona_preserves_opaque_baseline_atomically():
    original = base()
    before = deepcopy(original)
    result = v5.resolve(plan({"op": "set", "path": ["system_prompt"], "value": "new"}), original, context())
    assert original == before and result["system_prompt"] == "new"
    assert result["config"]["opaque"] == original["config"]["opaque"]
    assert result["config"]["synthetic_rag"] == profile()["config"]["synthetic_rag"]
    assert len(v5.write_set(plan().operations[0])) == 5


@pytest.mark.parametrize("operation", [
    {"op": "set", "path": ["model_alias"], "value": "default-chat"},
    {"op": "set", "path": ["harness"], "value": "mock"},
    {"op": "set", "path": ["config", "data_class"], "value": "public"},
    {"op": "set", "path": ["config", "tools"], "value": []},
    {"op": "set", "path": ["config", "synthetic_rag", "top_k"], "value": 3},
    {"op": "replace_config", "value": {}},
    {"op": "apply_model_profile", "profile_id": "observed"},
    {"op": "apply_rag_profile", "profile_ref": rag.profile_ref(profile())},
])
def test_atomic_write_conflicts_even_same_values(operation):
    original = base()
    before = deepcopy(original)
    with pytest.raises(ValueError, match="overlapping"):
        v5.resolve(plan(operation), original, context())
    assert original == before


@pytest.mark.parametrize("key,value", [("data_class", "private"), ("data_class", "internal"),
    ("tools", ["known"]), ("skills", [{"name": "known"}]), ("local_generation", {}),
    ("synthetic_rag", {"sha256": "b" * 64})])
def test_original_baseline_incompatibility_never_cleans_up(key, value):
    original = base()
    original["config"][key] = value
    before = deepcopy(original)
    with pytest.raises(ValueError):
        v5.resolve(plan(), original, context())
    assert original == before


def test_disjoint_auxiliary_write_cannot_make_final_pipeline_incompatible():
    with pytest.raises(ValueError):
        v5.resolve(plan({"op": "set", "path": ["config", "skills"], "value": [{"name": "known"}]}), base(), context())


@pytest.mark.parametrize("status", ["unsupported", "unavailable", "no_verified_matches"])
def test_only_current_verified_profile_can_be_selected(status):
    with pytest.raises(ValueError):
        v5.resolve(plan(), base(), context(status=status))
    with pytest.raises(ValueError):
        v5.resolve(plan(selected="f" * 64), base(), context())


def test_tampered_source_and_observation_digest_rejected():
    value = context().model_dump()
    value["items"][0]["profile"]["document"]["sha256"] = "b" * 64
    with pytest.raises(ValueError):
        v5.RagObservationContext.model_validate(value)
    value = context().model_dump()
    value["context_digest"] = "b" * 64
    with pytest.raises(ValueError):
        v5.RagObservationContext.model_validate(value)


def test_old_request_canonical_has_no_new_rag_default():
    value = old.PlanInput(message="old request").model_dump(mode="json")
    assert value == {"message": "old request", "history": [], "baseline": None, "capabilities": None}
    assert "rag_profiles" not in old.PlanInput.model_json_schema().get("properties", {})


@pytest.mark.parametrize("key", ["complete", "selection_is_authorization"])
def test_false_flags_reject_numeric_zero(key):
    value = context().model_dump()
    value[key] = 0
    with pytest.raises(ValueError):
        v5.RagObservationContext.model_validate(value)
