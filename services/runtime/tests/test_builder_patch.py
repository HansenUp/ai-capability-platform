from copy import deepcopy

import pytest
from runtime.execution.builder_patch import PatchPlan, apply


def patch(*operations):
    return PatchPlan.model_validate({"decision": "propose", "operations": list(operations), "question": None})


def test_merge_null_delete_replace_and_preserve():
    base = {"system_prompt": "x", "config": {"ui": {"a": 1, "b": 2}, "note": "x", "extra": False}}
    result = apply(patch({"op": "set", "path": ["config", "ui"], "value": {"a": None}},
                         {"op": "remove", "path": ["config", "note"]}), base)
    assert result["config"] == {"ui": {"a": None, "b": 2}, "extra": False}
    assert apply(patch({"op": "replace", "path": ["config", "ui"], "value": {}}), base)["config"]["ui"] == {}
    assert base["config"]["ui"] == {"a": 1, "b": 2}


def test_existing_opaque_forbidden_named_keys_are_preserved_without_being_write_targets():
    base = {"system_prompt": "old", "config": {"extension": {"constructor": {"prototype": "opaque"}}}}
    resolved = apply(patch({"op": "set", "path": ["system_prompt"], "value": "new"}), base)
    assert resolved["config"] == base["config"]


@pytest.mark.parametrize("operations", [
    [{"op": "set", "path": ["config"], "value": {}}],
    [{"op": "remove", "path": ["system_prompt"]}],
    [{"op": "set", "path": ["tenant_id"], "value": "x"}],
    [{"op": "set", "path": ["config", "__proto__"], "value": {}}],
    [{"op": "set", "path": ["config", "x"], "value": {"constructor": {}}}],
    [{"op": "set", "path": ["config", "x"], "value": 1}, {"op": "set", "path": ["config", "x", "a"], "value": 2}],
    [{"op": "set", "path": ["config", "x"], "value": 1}, {"op": "set", "path": ["config", "x"], "value": 2}],
    [{"op": "replace", "path": ["config", "missing"], "value": {}}],
    [{"op": "replace", "path": ["config", "array"], "value": {}}],
    [{"op": "set", "path": ["config", "array", "0"], "value": 2}],
    [{"op": "remove", "path": ["config", "missing"]}],
])
def test_rejected_batch_never_mutates_baseline(operations):
    base = {"system_prompt": "x", "config": {"array": [1], "x": {}}}
    before = deepcopy(base)
    with pytest.raises(ValueError):
        apply(patch(*operations), base)
    assert base == before


def test_later_failure_is_atomic_and_arrays_replace():
    base = {"config": {"tools": ["a"], "x": {"y": 1}}}
    before = deepcopy(base)
    with pytest.raises(ValueError):
        apply(patch({"op": "set", "path": ["config", "tools"], "value": ["b"]},
                    {"op": "remove", "path": ["config", "missing"]}), base)
    assert base == before
    assert apply(patch({"op": "set", "path": ["config", "tools"], "value": ["b"]}), base)["config"]["tools"] == ["b"]


def profile():
    return {"profile_id": "p", "model_alias": "local-qwen", "harness": "mock",
            "config": {"data_class": "public", "tools": [], "local_generation": {"policy": "locked-local-chat-v1", "model_digest": "a" * 64}}}


def test_profile_selection_and_conflicts():
    p = profile()
    op = {"op": "apply_model_profile", "profile_id": "p"}
    base = {"system_prompt": "x", "model_alias": "default-chat", "harness": None, "config": {"tools": [], "x_extension": {"a": 1}}}
    resolved = apply(patch(op), base, [p])
    assert resolved["config"]["x_extension"] == {"a": 1}
    assert resolved["config"]["local_generation"] == p["config"]["local_generation"]
    for ops, profiles in [([op], []), ([op, op], [p]),
                          ([op, {"op": "set", "path": ["config", "tools"], "value": []}], [p])]:
        with pytest.raises(ValueError):
            apply(patch(*ops), base, profiles)


@pytest.mark.parametrize("config", [{"tools": ["x"]}, {"data_class": "internal"}, {"synthetic_rag": None},
                                    {"skills": [{"name": "x"}]}, {"retrieval_config": {}}, {"user_input": {"x": 1}}])
def test_profile_does_not_clean_incompatible_baseline(config):
    with pytest.raises(ValueError):
        apply(patch({"op": "apply_model_profile", "profile_id": "p"}), {"config": config}, [profile()])
