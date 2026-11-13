"""Template provenance and explicit clarification basis; no model inference."""

import json
from copy import deepcopy

import pytest
from test_builder_declarative_intent import body as catalog_body
from test_builder_tool_decision_v14 import native
from test_builder_tool_decision_v16 import observed, read, request

from runtime.execution import builder_tool_decision_v18 as old
from runtime.execution import builder_tool_decision_v19 as v


def models():
    return {"tool_name": "discover_models", "result": catalog_body().capabilities.models.model_dump(mode="json")}


def built(obs, original=None):
    return v.build_input(original or request(), obs, step=len(obs), remaining_tokens=20000, remaining_seconds=900, remaining_native_calls=8)


def clarify(reason):
    return {
        "decision": "clarify",
        "call": None,
        "question": "Which execution capability do you need?",
        "reason_code": reason,
        "candidate_digest": None,
    }


def test_single_template_not_catalog_ambiguity_or_automatic_user_choice():
    obs = [read(), models()]
    body = built(obs)
    before = deepcopy(obs)
    reasons = v.clarification_reasons(body)
    assert "OBSERVED_MODELS_OPTIONS_NEED_INPUT" not in reasons
    assert "OBSERVED_MODELS_EXECUTION_REQUIREMENT_MISSING" in reasons
    facts = v.prompt_view(body)["model_execution_facts"]
    assert facts["verified_template_count"] == facts["applicable_template_count"] == 1
    assert facts["template_observation_is_user_choice"] is False
    assert facts["semantic_intent_checked_by_server"] is False
    choices = v.execution_choice_table(request(), obs)["items"]
    assert {i["selection"]: i["traits"]["execution_class"] for i in choices} == {
        "chat.default": "compatibility_alias",
        "standalone.local_generation": "verified_execution_template",
    }
    assert obs == before


def test_genuine_unspecified_execution_still_can_clarify_with_precise_basis():
    body = built([read(), models()])
    value = clarify("OBSERVED_MODELS_EXECUTION_REQUIREMENT_MISSING")
    assert v.parse_decision(json.dumps(value), body) == value
    with pytest.raises(ValueError):
        v.parse_decision(json.dumps(clarify("OBSERVED_MODELS_OPTIONS_NEED_INPUT")), body)
    with pytest.raises(ValueError):
        v.parse_decision(json.dumps(clarify("OBSERVED_MODELS_NO_MATCH")), body)


def test_incompatible_actual_baseline_can_clarify_without_silent_cleanup():
    baseline = {
        "system_prompt": "existing",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"data_class": "internal", "tools": []},
    }
    body = built([read(baseline), models()], request(baseline))
    assert "OBSERVED_MODELS_INCOMPATIBLE" in v.clarification_reasons(body)
    assert "OBSERVED_MODELS_EXECUTION_REQUIREMENT_MISSING" not in v.clarification_reasons(body)
    assert v.parse_decision(json.dumps(clarify("OBSERVED_MODELS_INCOMPATIBLE")), body)["decision"] == "clarify"


def test_explicit_choice_compiles_same_profile_without_defaults_or_repair():
    obs = [read(), models()]
    raw = native("standalone.local_generation")
    plan, proof = v.compile_observed_intent(raw, request(), obs)
    assert proof["native_intent"] == raw and proof["postprocessing_repair"] is False
    assert plan.draft.config == obs[1]["result"]["items"][0]["config"]
    # Plain compatibility chat remains an explicit valid choice, not forced away.
    plain, _ = v.compile_observed_intent(native("chat.default"), request(), obs)
    assert "local_generation" not in plain.draft.config


def test_rag_category_and_real_necessary_clarification_remain():
    obs = [read(), observed("structured_v3")]
    body = built(obs)
    view = v.prompt_view(body)
    assert {i["traits"]["execution_class"] for i in view["execution_choices"]["items"]} == {"compatibility_alias", "verified_rag_template"}
    assert "OBSERVED_RAG_OPTIONS_NEED_INPUT" in v.clarification_reasons(body)
    assert view["observed_rag_generation_facts"]["items"][1]["target_generation_policy"] == "bounded-cited-chat-json-v3"
    assert v.parse_decision(json.dumps(clarify("OBSERVED_RAG_OPTIONS_NEED_INPUT")), body)["decision"] == "clarify"


def test_old_contract_and_messages_budgets_unchanged():
    assert v.MAX_NATIVE_CALLS == old.MAX_NATIVE_CALLS == 8
    assert v.TOOL_CATALOG_VERSION == "builder-managed-tool-catalog-v7"
    assert v.CHOICE_CONTRACT_VERSION == "builder-observed-execution-choices-v5"
    assert v.PROJECTION_VERSION == "builder-managed-tool-prompt-v10"
    assert v.choice_contract_digest() != old.choice_contract_digest() and v.tool_catalog_digest() != old.tool_catalog_digest()
    assert v.raw_tool_definitions() == old.raw_tool_definitions()
    req = request()
    req["message"] = "Arbitrary exact user demand. No keyword routing."
    body = built([read(), models()], req)
    assert body.plan_input.message == req["message"]
    assert v.prompt_view(body)["request"]["message"] == req["message"]


def test_full_prompt_projection_is_bounded_without_clipping_or_claimed_token_budget():
    no_models = built([read(), observed("structured_v3")])
    assert v.prompt_view(no_models)["model_execution_facts"] == {
        "protocol": "builder-model-execution-facts-v1",
        "observation_state": "unobserved",
    }
    value = built([read(), models()])
    assert len(v.canonical(v.model_execution_facts(value)).encode()) <= 2048
    full = v.prompt(value)
    assert v.canonical(v.prompt_view(value)) in full
    assert value.plan_input.message in full
    assert v.builder_model14.manifest()["parameters"]["context_tokens"] == 4096
    assert v.builder_model14.manifest()["parameters"]["max_output_tokens"] == 512
    # Bytes are not tokenizer evidence. Actual full-request tokenize remains the runtime guard.
    assert len(full.encode()) > 0
