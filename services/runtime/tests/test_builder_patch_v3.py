"""Versioned any-value replacement; no native inference in these contract tests."""
from copy import deepcopy
import hashlib
import json

import pytest

from runtime.execution import builder_patch as patcher
from runtime.execution import builder_planner as planner


def patch(*operations):
    return patcher.PatchPlanV3.model_validate({"decision": "propose", "operations": list(operations), "question": None})


def base(value):
    return {"system_prompt": "old", "model_alias": "default-chat", "harness": None,
            "config": {"tools": [], "field": value, "opaque": {"constructor": "existing data"}}}


@pytest.mark.parametrize("old,value", [("old", None), ({"old": 1}, "text"), ([1, 2], [0, False, None]),
                                        (None, False), (1.0, 0), ([1], {}), ({"old": True}, {"new": {"x": None}})])
def test_replace_existing_field_accepts_exact_finite_json_types(old, value):
    original = base(old)
    before = deepcopy(original)
    result = patcher.apply(patch({"op": "replace", "path": ["config", "field"], "value": value}), original)
    assert planner.canonical(result["config"]["field"]) == planner.canonical(value)
    assert "field" in result["config"]
    assert result["config"]["opaque"] == original["config"]["opaque"]
    assert original == before


def test_merge_whole_replace_null_and_remove_remain_distinct():
    original = base({"left": 1, "right": 2})
    merged = patcher.apply(patch({"op": "set", "path": ["config", "field"], "value": {"left": None}}), original)
    replaced = patcher.apply(patch({"op": "replace", "path": ["config", "field"], "value": {}}), original)
    nulled = patcher.apply(patch({"op": "replace", "path": ["config", "field"], "value": None}), original)
    removed = patcher.apply(patch({"op": "remove", "path": ["config", "field"]}), original)
    assert merged["config"]["field"] == {"left": None, "right": 2}
    assert replaced["config"]["field"] == {}
    assert nulled["config"]["field"] is None and "field" in nulled["config"]
    assert "field" not in removed["config"]


@pytest.mark.parametrize("operation", [
    {"op": "replace", "path": ["config", "missing"], "value": None},
    {"op": "replace", "path": ["config"], "value": {}},
    {"op": "replace", "path": ["system_prompt"], "value": "x"},
    {"op": "replace", "path": ["tenant_id"], "value": "other"},
    {"op": "replace", "path": ["config", "tools", "0"], "value": "x"},
    {"op": "replace", "path": ["config", "field", "child"], "value": None},
    {"op": "replace", "path": ["config", "__proto__"], "value": None},
    {"op": "replace", "path": ["config", "field"], "value": {"nested": [{"prototype": "x"}]}},
])
def test_path_scope_array_traversal_and_pollution_fail_without_mutating_baseline(operation):
    original = base("scalar")
    before = deepcopy(original)
    with pytest.raises(ValueError):
        patcher.apply(patch(operation), original)
    assert original == before


@pytest.mark.parametrize("number", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_nested_values_are_never_json(number):
    for op in ("set", "replace"):
        with pytest.raises(ValueError, match="finite"):
            patch({"op": op, "path": ["config", "field"], "value": {"deep": [number]}})


def test_value_depth_size_and_all_or_nothing_batch():
    deep = None
    for _ in range(20):
        deep = {"nested": deep}
    for value in (deep, "蓝" * 4000):
        with pytest.raises(ValueError, match="budget|nesting"):
            patch({"op": "replace", "path": ["config", "field"], "value": value})
    original = base({"old": 1})
    before = deepcopy(original)
    with pytest.raises(ValueError):
        patcher.apply(patch({"op": "replace", "path": ["config", "field"], "value": None},
                            {"op": "remove", "path": ["config", "missing"]}), original)
    assert original == before
    with pytest.raises(ValueError, match="overlapping"):
        patcher.apply(patch({"op": "replace", "path": ["config", "field"], "value": {}},
                            {"op": "set", "path": ["config", "field", "child"], "value": 1}), original)


def test_old_v2_prompt_schema_and_dict_only_replace_are_not_reinterpreted():
    assert hashlib.sha256(planner.PATCH_SYSTEM_PROMPT_V2.encode()).hexdigest() == "117cfa4c125bbdb3816f099aa7aa909a7af5e9f56629cdfda41ea894c38b8fa2"
    old_schema = planner.sampling_schema_text(planner.patch_schema(planner.PATCH_POLICY_V2))
    assert hashlib.sha256(old_schema.encode()).hexdigest() == "56d0e9198e16f90ead7eaae47c202676a025842b2a90e2deb46b4b320c11c90c"
    raw = json.dumps({"decision": "propose", "operations": [{"op": "replace", "path": ["config", "field"], "value": None}], "question": None})
    with pytest.raises(ValueError):
        planner.parse_patch(raw, policy=planner.PATCH_POLICY_V2)
    current = planner.parse_patch(raw, policy=planner.PATCH_POLICY_V3)
    assert isinstance(current.operations[0], patcher.ReplaceValueOperation)
    assert patcher.apply(current, base("scalar"))["config"]["field"] is None
    old_object = patcher.PatchPlan.model_validate({"decision": "propose", "operations": [
        {"op": "replace", "path": ["config", "field"], "value": {}}], "question": None})
    with pytest.raises(ValueError, match="existing object"):
        patcher.apply(old_object, base("scalar"))


def test_generate_dispatches_by_actual_policy_and_preserves_full_draft_wire(monkeypatch):
    raw = json.dumps({"decision": "propose", "operations": [{"op": "replace", "path": ["config", "field"], "value": None}], "question": None})
    body = planner.PlanInput(message="replace field with null", baseline=base("scalar"))
    monkeypatch.setattr(planner, "infer", lambda *args, **kwargs: {"raw_output": raw, "evidence": {"planning_policy": planner.PATCH_POLICY_V2}})
    with pytest.raises(ValueError):
        planner.generate(body)
    monkeypatch.setattr(planner, "infer", lambda *args, **kwargs: {"raw_output": raw, "evidence": {"planning_policy": planner.PATCH_POLICY_V3}})
    result = planner.generate(body)
    assert set(result["plan"]) == {"decision", "draft", "question"}
    assert result["plan"]["draft"]["config"]["field"] is None
    assert result["evidence"]["model_operations"]["operations"][0]["value"] is None
    assert result["evidence"]["draft_assembly"] == "atomic-typed-patch-v3"


@pytest.mark.parametrize("key,value", [("tools", ["unobserved"]), ("local_generation", {"policy": "invented"}),
                                      ("model_versions", {"made-up": {"route_sha256": "a" * 64}})])
def test_any_value_replace_does_not_create_capability_or_execution_authority(key, value):
    original = base("keep")
    original["config"][key] = [] if key == "tools" else None
    body = planner.PlanInput(message="edit", baseline=original)
    raw = json.dumps({"decision": "propose", "operations": [{"op": "replace", "path": ["config", key], "value": value}], "question": None})
    assert planner.parse_patch(raw, policy=planner.PATCH_POLICY_V3).decision == "propose"
    with pytest.raises(ValueError):
        planner.resolve_patch(raw, body, policy=planner.PATCH_POLICY_V3)
