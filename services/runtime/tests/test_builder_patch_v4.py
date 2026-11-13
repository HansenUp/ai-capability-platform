"""v4 whole-config editing and historical isolation; no native inference."""
import hashlib
import json
from copy import deepcopy

import pytest

from runtime.execution import builder_patch as patcher
from runtime.execution import builder_planner as planner


def raw(*operations):
    return json.dumps({"decision": "propose", "operations": list(operations), "question": None})


def body(config):
    return planner.PlanInput(message="explicit edit", baseline={"system_prompt": "keep", "model_alias": "default-chat", "harness": None, "config": config})


def test_clear_whole_config_and_set_persona_atomically():
    original = body({"tools": [], "opaque": {"constructor": "old"}, "x": 1})
    before = deepcopy(original.model_dump())
    plan, _ = planner.resolve_patch(raw({"op": "replace_config", "value": {}}, {"op": "set", "path": ["system_prompt"], "value": "new"}), original, policy=planner.PATCH_POLICY_V4)
    assert plan.draft.config == {} and plan.draft.system_prompt == "new"
    assert original.model_dump() == before


@pytest.mark.parametrize("operation", [
    {"op": "set", "path": ["config", "x"], "value": 1},
    {"op": "remove", "path": ["config", "x"]},
    {"op": "replace_config", "value": {}},
])
def test_config_root_write_conflicts_even_if_same_value(operation):
    patch = planner.parse_patch(raw({"op": "replace_config", "value": {"x": 1}}, operation), policy=planner.PATCH_POLICY_V4)
    with pytest.raises(ValueError, match="overlapping"):
        patcher.apply(patch, body({"x": 1}).baseline.model_dump())


@pytest.mark.parametrize("config", [
    {"synthetic_rag": {"pin": "old"}}, {"local_generation": {"pin": "old"}},
    {"model_versions": {"pin": "old"}}, {"draft_tools": {"pin": "old"}},
    {"draft_lifecycle": {"pin": "old"}}, {"quality_governed": {"pin": "old"}},
    {"data_class": "internal"}, {"data_class": "private"},
])
def test_replace_config_cannot_erase_protected_bindings_or_downgrade(config):
    with pytest.raises(ValueError):
        planner.resolve_patch(raw({"op": "replace_config", "value": {}}), body(config), policy=planner.PATCH_POLICY_V4)


@pytest.mark.parametrize("value", [None, [], "x", {"constructor": 1}, {"x": float("inf")}, {"x": "x" * 11000}])
def test_invalid_root_values_rejected(value):
    with pytest.raises(ValueError):
        planner.parse_patch(raw({"op": "replace_config", "value": value}), policy=planner.PATCH_POLICY_V4)


def test_new_capability_is_not_authorized_by_whole_config():
    with pytest.raises(ValueError):
        planner.resolve_patch(raw({"op": "replace_config", "value": {"tools": ["invented"]}}), body({}), policy=planner.PATCH_POLICY_V4)


def test_historical_v3_schema_prompt_and_operator_are_unchanged():
    assert hashlib.sha256(planner.PATCH_SYSTEM_PROMPT_V3.encode()).hexdigest() == "6f823fb9c38394a9d57463e4c0019c3cb3503a393f8537d502479199587b02d3"
    assert hashlib.sha256(planner.sampling_schema_text(planner.patch_schema(planner.PATCH_POLICY_V3)).encode()).hexdigest() == "aaa715f33da34465cdb69edeff714544714cf716d7658d750cc16eb5d9f808db"
    for policy in (planner.PATCH_POLICY_V1, planner.PATCH_POLICY_V2, planner.PATCH_POLICY_V3):
        with pytest.raises(ValueError):
            planner.parse_patch(raw({"op": "replace_config", "value": {}}), policy=policy)
    for definition in planner.patch_schema(planner.PATCH_POLICY_V4)["$defs"].values():
        if "op" in definition.get("properties", {}):
            assert next(iter(definition["properties"])) == "op"


def test_generate_failure_receipt_is_hash_only(monkeypatch):
    output = raw({"op": "replace_config", "value": {"tools": ["unobserved-secret"]}})
    monkeypatch.setattr(planner, "infer", lambda *a, **kw: {"raw_output": output, "evidence": {"planning_policy": planner.PATCH_POLICY_V4}})
    with pytest.raises(planner.PlannerError) as caught:
        planner.generate(body({}))
    receipt = caught.value.failure_evidence
    assert receipt["confirmable"] is False and receipt["state"] == "failed"
    assert receipt["raw_output_sha256"] == hashlib.sha256(output.encode()).hexdigest()
    assert "unobserved-secret" not in json.dumps(receipt)
    assert receipt["planning_policy"] == planner.PATCH_POLICY_V4


def test_whole_config_conflicts_with_atomic_profile_and_late_failure_is_atomic():
    profile = {"profile_id": "observed", "model_alias": "local-qwen", "harness": "mock",
               "config": {"data_class": "public", "tools": [], "local_generation": {"pin": "old"}}}
    original = body({"tools": [], "opaque": 1}).baseline.model_dump()
    before = deepcopy(original)
    patch = planner.parse_patch(raw({"op": "replace_config", "value": {}},
                                    {"op": "apply_model_profile", "profile_id": "observed"}), policy=planner.PATCH_POLICY_V4)
    with pytest.raises(ValueError, match="overlapping"):
        patcher.apply(patch, original, [profile])
    patch = planner.parse_patch(raw({"op": "replace_config", "value": {}},
                                    {"op": "set", "path": ["model_alias"], "value": "invented"}), policy=planner.PATCH_POLICY_V4)
    with pytest.raises(ValueError):
        planner.resolve_patch(json.dumps(patch.model_dump()), body(original["config"]), policy=planner.PATCH_POLICY_V4)
    assert original == before
