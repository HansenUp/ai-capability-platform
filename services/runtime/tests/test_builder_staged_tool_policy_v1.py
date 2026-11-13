"""Versioned staged native adapter software tests, no native engine/tokenizer."""

import json

import pytest
from jsonschema import Draft202012Validator
from test_builder_staged_intent import case, native_requirements

from runtime.execution import builder_staged_intent as staged
from runtime.execution import builder_staged_tool_policy_v1 as policy
from runtime.execution import builder_staged_tool_protocol_v1 as protocol


def body(original, observations=None, trajectory=None):
    return policy.build_input(
        original,
        observations or [],
        step=len(observations or []),
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=8 - len(observations or []),
        trajectory=trajectory or [],
    )


def pair(name, args, result, index):
    return {
        "call_id": f"{index:032x}",
        "tool_name": name,
        "arguments": args,
        "result": result,
        "request_seq": index * 4 + 1,
        "result_seq": index * 4 + 3,
    }


def test_actual_function_stage_sequence_to_compiled_candidate_and_finish():
    original, req, read, persona, _ = case()
    initial = body(original)
    Draft202012Validator(protocol.call_schema(initial)).validate({"name": "read_current_draft", "arguments": {}})
    native = native_requirements(req, original)
    record = staged.record_requirements(native, original)
    obs = [*read, {"tool_name": "record_requirements", "result": record}]
    trajectory = [pair("read_current_draft", {}, read[0]["result"], 1), pair("record_requirements", {"requirements": native}, record, 2)]
    current = body(original, obs, trajectory)
    catalog = staged.reference_catalog(req, original, read)
    selection = {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": catalog["requirements_digest"],
        "catalog_digest": catalog["catalog_digest"],
        "reference": catalog["items"][0]["reference"],
    }
    call = {"name": "propose_selection", "arguments": {"selection": selection}}
    raw = "<tool_call>" + json.dumps(call, ensure_ascii=False) + "</tool_call>"
    decision, proof = protocol.evidence_for(raw, current, trajectory, "actual-placeholder-grammar-not-native-proof")
    assert decision["call"] == call and proof["native_function_call"] == call
    plan, evidence = policy.compile_observed_intent(call["arguments"], original, obs)
    assert plan.draft.system_prompt == persona and evidence["full_observations_digest"] == staged.digest(obs)
    result = {
        "candidate": plan.draft.model_dump(mode="json"),
        "candidate_digest": evidence["candidate_digest"],
        "confirmable": False,
        "executes_actions": False,
    }
    obs.append({"tool_name": "propose_selection", "result": result})
    trajectory.append(pair("propose_selection", call["arguments"], result, 3))
    final = body(original, obs, trajectory)
    finish = {"name": "finish_proposal", "arguments": {"candidate_digest": result["candidate_digest"]}}
    assert protocol.parse_native("<tool_call>" + json.dumps(finish) + "</tool_call>", final)[0]["decision"] == "finish"
    with pytest.raises(ValueError):
        protocol.parse_native(raw, final)


def test_native_requirements_use_only_server_literal_refs_not_model_computed_hashes():
    original, req, _, _, _ = case()
    native = native_requirements(req, original)
    assert "start" not in json.dumps(native) and "sha256" not in json.dumps(native)
    Draft202012Validator(staged.requirements_schema(original)).validate(native)
    with pytest.raises(ValueError):
        staged.record_requirements({**native, "persona_ref": "0" * 64}, original)


@pytest.mark.parametrize("bad", ["unknown_tool", "propose_intent"])
def test_unknown_actual_tool_results_never_silently_filter(bad):
    original, req, read, _, _ = case()
    with pytest.raises(ValueError):
        staged.resource_observations([*read, {"tool_name": bad, "result": {}}])


def test_record_before_read_and_forged_argument_result_pair_rejected():
    original, req, read, _, _ = case()
    native = native_requirements(req, original)
    record = staged.record_requirements(native, original)
    with pytest.raises(ValueError):
        body(
            original,
            [{"tool_name": "record_requirements", "result": record}],
            [pair("record_requirements", {"requirements": native}, record, 1)],
        )
    trajectory = [pair("read_current_draft", {}, read[0]["result"], 1), pair("record_requirements", {"requirements": native}, record, 2)]
    trajectory[1]["arguments"]["requirements"] = {**native, "persona_ref": None}
    with pytest.raises(ValueError):
        body(original, [*read, {"tool_name": "record_requirements", "result": record}], trajectory)


def test_native_sampling_schema_is_superset_but_full_validation_still_strict():
    original, _, _, _, _ = case()
    for schema in [policy.validation_schema(body(original)), policy.sampling_schema(body(original))]:
        Draft202012Validator.check_schema(schema)
    with pytest.raises(ValueError):
        protocol.parse_native('<tool_call>{"name":"read_current_draft","arguments":{}}</tool_call> extra', body(original))
    with pytest.raises(ValueError):
        protocol.parse_native(
            '<tool_call>{"name":"read_current_draft","name":"read_current_draft","arguments":{}}</tool_call>', body(original)
        )


def test_broker_raw_definitions_match_real_wrapped_arguments():
    original, req, _, _, _ = case()
    native = native_requirements(req, original)
    sample = {
        "read_current_draft": {},
        "discover_models": {},
        "discover_rag": {"query": original["message"], "generation": "structured_14b_v4"},
        "record_requirements": {"requirements": native},
        "propose_selection": {
            "selection": {
                "protocol": "builder-staged-selection-v1",
                "requirements_digest": "a" * 64,
                "catalog_digest": "b" * 64,
                "reference": "c" * 64,
            }
        },
    }
    defs = policy.raw_tool_definitions()
    assert {v["name"] for v in defs} == set(sample)
    for tool in defs:
        assert set(tool) == {"name", "description", "input_schema"}
        assert tool["description"]
        Draft202012Validator(tool["input_schema"]).validate(sample[tool["name"]])
        assert policy.check_call({"name": tool["name"], "arguments": sample[tool["name"]]})["arguments"] == sample[tool["name"]]


def test_generate_adapter_records_separate_raw_mapping_proof_without_model(monkeypatch):
    original, _, _, _, _ = case()
    current = body(original)
    raw = '<tool_call>{"name":"read_current_draft","arguments":{}}</tool_call>'

    def fake_infer(*_):
        return raw, {"input_tokens": 100, "output_tokens": 20}, "test grammar not actual native sampling", "scripted-no-model"

    monkeypatch.setattr(policy, "_infer_once", fake_infer)
    result = policy.generate_decision(current)
    assert result["call"] == {"name": "read_current_draft", "arguments": {}}
    evidence = result["evidence"]
    assert evidence["native_function_call"] == result["call"]
    assert evidence["mapped_decision"]["decision"] == "tool_call"
    assert evidence["native_protocol"] == protocol.PROTOCOL
    assert evidence["staged_contract_digest"] == staged.contract_digest()
    assert evidence["postprocessing_repair"] is False
    assert evidence["executes_actions"] is False
    _, direct = protocol.evidence_for(raw, current, current.trajectory, "test grammar not actual native sampling")
    assert direct["postprocessing_repair"] is False
    assert direct["executes_actions"] is False
    assert result["model"] == "scripted-no-model"  # Fixture proof is not a real model qualification.


def test_escaped_invalid_json_is_not_slash_repaired():
    original, _, _, _, _ = case()
    original["message"] = r"Use literal {\"x\":1} as config"
    assert not any(v["kind"] == "json_object" for v in staged.literal_catalog(original))


def test_staged_choice_contract_is_distinct_and_actual_input_sensitive():
    original, *_ = case()
    initial = body(original)
    assert policy.CHOICE_CONTRACT_VERSION == "builder-staged-reference-choices-v1"
    assert policy.choice_contract_digest() != policy.old.choice_contract_digest()
    before = policy.execution_choice_digest(initial)
    changed = dict(original, message=original["message"] + " extra")
    assert policy.execution_choice_digest(body(changed)) != before
