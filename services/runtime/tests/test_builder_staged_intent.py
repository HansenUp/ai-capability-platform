"""Staged semantic compiler, actual old compiler/guard; no model or tokenizer."""

import hashlib
import json
from copy import deepcopy

import pytest
from test_builder_tool_decision_v16 import request
from test_builder_tool_decision_v18 import target14

from runtime.execution import builder_staged_intent as stage


def span(message, literal):
    start = message.index(literal)
    return {"start": start, "end": start + len(literal), "sha256": hashlib.sha256(literal.encode()).hexdigest()}


def case(family="chat", generation=None, baseline=None):
    persona = "你是公开活动助手，完整保留这句话。"
    extension = '{"x_extra":{"on":true,"count":2,"weight":1.5,"empty":null,"items":[false,3,"原文"]}}'
    body = request()
    body["message"] = "人设：" + persona + " 配置：" + extension
    body["baseline"] = baseline
    req = {
        "protocol": "builder-staged-requirements-v1",
        "input_digest": stage.digest(stage.original(body)),
        "execution": family,
        "rag_generation": generation,
        "persona_span": span(body["message"], persona),
        "config_merge_span": span(body["message"], extension),
    }
    obs = [{"tool_name": "read_current_draft", "result": {"baseline": deepcopy(baseline)}}]
    return body, req, obs, persona, json.loads(extension)


def native_requirements(req, body):
    catalog = stage.literal_catalog(body)

    def ref(span):
        return (
            next(v["literal_ref"] for v in catalog if span and all(v[k] == span[k] for k in ["start", "end", "sha256"])) if span else None
        )

    return {
        "protocol": "builder-staged-native-requirements-v1",
        "execution": req["execution"],
        "rag_generation": req["rag_generation"],
        "persona_ref": ref(req["persona_span"]),
        "config_merge_ref": ref(req["config_merge_span"]),
    }


def select(req, body, obs):
    catalog = stage.reference_catalog(req, body, obs)
    return {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": catalog["requirements_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "reference": catalog["items"][0]["reference"],
    }


def test_chat_literal_persona_typed_json_and_no_model_execution_fields():
    body, req, obs, persona, cfg = case()
    frozen = deepcopy((body, req, obs))
    plan, evidence = stage.compile_selection(req, select(req, body, obs), body, obs)
    assert plan.draft.system_prompt == persona
    assert plan.draft.config == {"tools": [], **cfg}
    assert plan.draft.model_alias == "default-chat"
    assert evidence["literal_values_origin"] == "original-message-codepoint-ranges-v1"
    assert evidence["postprocessing_repair"] is False and evidence["executes_actions"] is False
    assert (body, req, obs) == frozen


def test_real_rag_reference_compiles_platform_full_template_not_model_pins():
    body, req, obs, persona, cfg = case("rag", "structured_14b_v4")
    obs.append(target14())
    selection = select(req, body, obs)
    plan, _ = stage.compile_selection(req, selection, body, obs)
    actual = obs[-1]["result"]["context"]["items"][1]["profile"]
    assert plan.draft.model_alias == actual["model_alias"]
    assert plan.draft.harness == actual["harness"]
    assert plan.draft.config == {**actual["config"], **cfg}
    assert plan.draft.system_prompt == persona
    assert not (set(selection) & {"harness", "model_alias", "config", "profile_ref", "pins"})


def test_opaque_baseline_preserved_without_model_reconstruction():
    baseline = {
        "system_prompt": "old",
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {"x_opaque": {"constructor": "historical", "array": [True, None, 2.5]}},
    }
    body, req, obs, _, cfg = case("keep", baseline=baseline)
    plan, _ = stage.compile_selection(req, select(req, body, obs), body, obs)
    assert plan.draft.config == {**baseline["config"], **cfg}
    assert plan.draft.harness == baseline["harness"]


def test_phase_requires_actual_read_then_relevant_discovery():
    body, req, obs, _, _ = case("rag", "structured_14b_v4")
    assert stage.discovery_plan(req, body, []) == {"phase": "read_required", "tool": "read_current_draft", "arguments": {}}
    todo = stage.discovery_plan(req, body, obs)
    assert todo["tool"] == "discover_rag" and todo["arguments"] == {"query": body["message"], "generation": "structured_14b_v4"}
    with pytest.raises(ValueError):
        stage.reference_catalog(req, body, obs)
    with pytest.raises(ValueError):
        stage.discovery_plan(req, body, [target14()])


@pytest.mark.parametrize("mutation", ["body", "span", "persona_hash", "extra_alias", "wrong_family"])
def test_requirements_never_authorize_fabricated_literal_or_execution(mutation):
    body, req, obs, _, _ = case()
    if mutation == "body":
        body["message"] += " changed"
    elif mutation == "span":
        req["config_merge_span"]["end"] = 2000
    elif mutation == "persona_hash":
        req["persona_span"]["sha256"] = "0" * 64
    elif mutation == "extra_alias":
        req["model_alias"] = "admin-model"
    else:
        req["rag_generation"] = "structured_14b_v4"
    with pytest.raises(ValueError):
        stage.reference_catalog(req, body, obs)


@pytest.mark.parametrize("mutation", ["ref", "catalog", "requirements", "later_observation", "baseline"])
def test_stale_or_cross_bound_selection_rejected(mutation):
    body, req, obs, _, _ = case()
    selection = select(req, body, obs)
    if mutation == "ref":
        selection["reference"] = "0" * 64
    elif mutation == "catalog":
        selection["catalog_digest"] = "0" * 64
    elif mutation == "requirements":
        selection["requirements_digest"] = "0" * 64
    elif mutation == "later_observation":
        obs.append({"tool_name": "discover_models", "result": {"status": "verified_no_matches", "items": []}})
    else:
        obs[0]["result"]["baseline"] = {"system_prompt": "moved", "model_alias": "default-chat", "harness": "mock", "config": {}}
    with pytest.raises(ValueError):
        stage.compile_selection(req, selection, body, obs)


@pytest.mark.parametrize("literal", ['{"x":1,"x":2}', '{"x":NaN}', "[1,2]", '{"constructor":{"polluted":true}}'])
def test_original_json_is_not_repaired_or_sanitized(literal):
    body, req, obs, _, _ = case()
    body["message"] = literal
    req.update(input_digest=stage.digest(stage.original(body)), persona_span=None, config_merge_span=span(literal, literal))
    with pytest.raises(ValueError):
        stage.reference_catalog(req, body, obs)


def test_observed_wrong_generation_cannot_silently_fallback_to_chat_or_legacy():
    body, req, obs, _, _ = case("rag", "structured_v3")
    obs.append(target14())
    catalog = stage.reference_catalog(req, body, obs)
    assert catalog["status"] == "clarification_required" and catalog["items"] == []
    assert catalog["reason_code"] == "OBSERVED_EXECUTION_UNAVAILABLE"


def test_actual_requirements_tool_result_and_selection_tool_branch_compile():
    body, req, obs, persona, _ = case()
    actual = [*obs, {"tool_name": "record_requirements", "result": stage.record_requirements(native_requirements(req, body), body)}]
    selection = select(req, body, obs)
    plan, evidence = stage.compile_proposal_tool({"selection": selection}, body, actual)
    assert plan.draft.system_prompt == persona and evidence["confirmable"] is False
    with pytest.raises(ValueError):
        stage.compile_proposal_tool({"selection": selection, "harness": "invented"}, body, actual)
    with pytest.raises(ValueError):
        stage.compile_proposal_tool({"selection": selection}, body, obs)


def test_native_stage_schemas_bind_original_input_and_actual_reference_enums():
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import ValidationError

    body, req, obs, _, _ = case()
    Draft202012Validator(stage.requirements_schema(body)).validate(native_requirements(req, body))
    selection = select(req, body, obs)
    schema = stage.selection_schema(req, body, obs)
    Draft202012Validator(schema).validate(selection)
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate({**selection, "reference": "0" * 64})
    assert stage.contract_digest() == stage.contract_digest()


def test_explicit_config_assignment_preserves_path_and_typed_values():
    body, _, obs, _, _ = case()
    body["message"] = '明确 config.x_alpha.deep = {"flag":true,"count":2,"ratio":1.5,"empty":null}'
    item = next(v for v in stage.literal_catalog(body) if v["kind"] == "config_assignment")
    native = {
        "protocol": "builder-staged-native-requirements-v1",
        "execution": "chat",
        "rag_generation": None,
        "persona_ref": None,
        "config_merge_ref": item["literal_ref"],
    }
    record = stage.record_requirements(native, body)
    req = record["requirements"]
    plan, _ = stage.compile_selection(req, select(req, body, obs), body, obs)
    assert plan.draft.config == {"tools": [], "x_alpha": {"deep": {"flag": True, "count": 2, "ratio": 1.5, "empty": None}}}
    changed = deepcopy(req)
    changed["config_merge_span"]["path"] = ["flatten"]
    with pytest.raises(ValueError):
        stage.validate_requirements(changed, body)
    assert not any(v["kind"] == "json_object" and v["start"] == item["start"] for v in stage.literal_catalog(body))


@pytest.mark.parametrize("path", ['config["x_alpha"]', "config.__proto__", "config..x_alpha"])
def test_ambiguous_or_unsafe_assignment_never_exposes_flattened_object(path):
    body, *_ = case()
    body["message"] = path + ' = {"flag":true}'
    assert not any(v["kind"] in {"json_object", "config_assignment"} for v in stage.literal_catalog(body))


def test_nested_assignment_does_not_expose_inner_object_as_flat_merge():
    body, *_ = case()
    body["message"] = 'config.x_alpha = {"child":{"flag":true}}'
    catalog = stage.literal_catalog(body)
    assert len([v for v in catalog if v["kind"] == "config_assignment"]) == 1
    assert not any(v["kind"] == "json_object" for v in catalog)


@pytest.mark.parametrize("path", ['config["x_alpha"]', "config.__proto__"])
def test_rejected_assignment_outer_also_hides_inner_objects(path):
    body, *_ = case()
    body["message"] = path + ' = {"outer":{"safe":true}}'
    assert not any(v["kind"] in {"json_object", "config_assignment"} for v in stage.literal_catalog(body))


@pytest.mark.parametrize("prefix", ["保留", "中文。", " ", ""])
def test_ascii_config_root_boundary_allows_adjacent_chinese(prefix):
    body, _, obs, *_ = case()
    body["message"] = prefix + 'config.x_flags={"enabled":false,"count":1,"ratio":1.0,"empty":null,"nested":{"ok":true}}'
    item = next(v for v in stage.literal_catalog(body) if v["kind"] == "config_assignment")
    native = {
        "protocol": "builder-staged-native-requirements-v1",
        "execution": "chat",
        "rag_generation": None,
        "persona_ref": None,
        "config_merge_ref": item["literal_ref"],
    }
    req = stage.record_requirements(native, body)["requirements"]
    plan, _ = stage.compile_selection(req, select(req, body, obs), body, obs)
    assert stage.canonical(plan.draft.config) == stage.canonical(
        {"tools": [], "x_flags": {"enabled": False, "count": 1, "ratio": 1.0, "empty": None, "nested": {"ok": True}}}
    )


@pytest.mark.parametrize("prefix", ["foo", "x", "prefix_", "foo.", "root."])
def test_ascii_identifier_context_cannot_be_misread_as_config_root(prefix):
    body, *_ = case()
    body["message"] = prefix + 'config.x_flags={"outer":{"safe":true}}'
    assert not any(v["kind"] in {"config_assignment", "json_object"} for v in stage.literal_catalog(body))
