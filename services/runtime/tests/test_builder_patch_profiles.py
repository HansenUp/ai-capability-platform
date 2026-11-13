import hashlib
import json
from copy import deepcopy

import pytest

from runtime.execution import builder_planner as planner


def model_context():
    spec = planner.model.public_manifest()
    profile = {"profile_id": "local-standalone-generation-v1", "model_alias": "local-qwen", "harness": "mock",
               "config": {"data_class": "public", "tools": [], "local_generation": {
                   "policy": "locked-local-chat-v1", "model_digest": spec["manifest_digest"]}},
               **{key: spec[key] for key in ("model_id", "revision", "manifest_digest")}}
    context = {"protocol": "builder-planning-context-v1", "query": "model", "complete": False,
               "selection_is_authorization": False, "models": {"status": "verified_matches", "items": [profile]},
               **{key: {"status": "unsupported", "items": []} for key in ("tools", "skills", "resources")}}
    context["context_digest"] = hashlib.sha256(planner.canonical(context).encode()).hexdigest()
    return context


def test_real_locked_target_profile_projection_and_resolution():
    body = planner.PlanInput(message="choose model", capabilities=model_context())
    raw = {"decision": "propose", "operations": [{"op": "apply_model_profile", "profile_id": "local-standalone-generation-v1"},
           {"op": "set", "path": ["system_prompt"], "value": "你好。"}], "question": None}
    resolved, selection = planner.resolve_patch(json.dumps(raw), body, policy=planner.PATCH_POLICY_V4)
    assert resolved.draft.config["local_generation"]["model_digest"] == planner.model.public_manifest()["manifest_digest"]
    assert selection == raw
    raw["operations"] = [{"op": "set", "path": ["config", "local_generation"], "value": resolved.draft.config["local_generation"]}]
    with pytest.raises(ValueError, match="apply_model_profile"):
        planner.resolve_patch(json.dumps(raw), body, policy=planner.PATCH_POLICY_V4)


@pytest.mark.parametrize("mutation", ["digest", "revision", "model_id", "status"])
def test_fake_target_metadata_rejected_with_recomputed_context_digest(mutation):
    context = model_context()
    profile = context["models"]["items"][0]
    if mutation == "digest":
        profile["manifest_digest"] = profile["config"]["local_generation"]["model_digest"] = "a" * 64
    elif mutation == "status":
        context["models"]["status"] = "unavailable"
    else:
        profile[mutation] = "a" * 40 if mutation == "revision" else "planner-7b"
    context.pop("context_digest")
    context["context_digest"] = hashlib.sha256(planner.canonical(context).encode()).hexdigest()
    with pytest.raises(ValueError):
        planner.PlanInput(message="x", capabilities=context)


def test_existing_standalone_cannot_add_observed_tool_but_can_clear_conflict():
    context = model_context()
    context["tools"] = {"status": "verified_matches", "items": [{"id": "record", "name": "safe.echo"}]}
    context.pop("context_digest")
    context["context_digest"] = hashlib.sha256(planner.canonical(context).encode()).hexdigest()
    profile = context["models"]["items"][0]
    baseline = {"system_prompt": "x", "model_alias": "local-qwen", "harness": "mock", "config": deepcopy(profile["config"])}
    body = planner.PlanInput(message="add tool", baseline=baseline, capabilities=context)
    raw = {"decision": "propose", "operations": [{"op": "set", "path": ["config", "tools"], "value": ["safe.echo"]}], "question": None}
    with pytest.raises(planner.PlannerError, match="cannot mix"):
        planner.resolve_patch(json.dumps(raw), body, policy=planner.PATCH_POLICY_V4)
    baseline["config"]["tools"] = ["safe.echo"]
    raw["operations"][0]["value"] = []
    body = planner.PlanInput(message="remove conflicting tools", baseline=baseline, capabilities=context)
    resolved, _ = planner.resolve_patch(json.dumps(raw), body, policy=planner.PATCH_POLICY_V4)
    assert resolved.draft.config["tools"] == []


def test_actual_engine_schema_serialization_has_uniform_op_first_for_all_branches():
    serialized = planner.sampling_schema_text(planner.patch_schema(planner.PATCH_POLICY_V3))
    actual = json.loads(serialized)
    assert len(actual["$defs"]) == 4
    assert {definition["properties"]["op"]["const"] for definition in actual["$defs"].values()} == {
        "set", "remove", "replace", "apply_model_profile"}
    assert all(next(iter(definition["properties"])) == "op" for definition in actual["$defs"].values())
    assert serialized != json.dumps(planner.patch_schema(planner.PATCH_POLICY_V3), ensure_ascii=False, sort_keys=True)


@pytest.mark.parametrize("mutation", ["add", "change", "remove", "null"])
def test_unobserved_gateway_model_pin_cannot_be_added_changed_or_removed(mutation):
    pin = {"schema_version": 1, "alias": "default-chat", "provider_model": "synthetic-model-v1",
           "provider_version": "2026-11-07-v1", "deployment_id": "deployment-1", "route_sha256": "a" * 64}
    baseline = {"system_prompt": "old", "model_alias": "default-chat", "harness": "litellm",
                "config": {"tools": [], "model_versions": {"default-chat": pin}, "opaque": {"keep": True}}}
    current = deepcopy(baseline)
    current["system_prompt"] = "new"
    body = planner.PlanInput(message="change persona", baseline=baseline)
    unchanged = planner.Plan(decision="propose", draft=current, question=None)
    planner.validate_proposal_context(unchanged, body)
    if mutation == "add":
        body = planner.PlanInput(message="invent gateway pin")
    elif mutation == "change":
        current["config"]["model_versions"]["default-chat"]["provider_version"] = "2026-11-07-v2"
    elif mutation == "remove":
        del current["config"]["model_versions"]
    else:
        current["config"]["model_versions"] = None
    raw_plan = planner.parse_plan(json.dumps({"decision": "propose", "draft": current, "question": None}))
    assert raw_plan.decision == "propose"  # A guard rejection is not a model refusal.
    with pytest.raises(planner.PlannerError, match="verified profile"):
        planner.validate_proposal_context(raw_plan, body)
