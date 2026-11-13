from copy import deepcopy

import pytest
from test_builder_human_sources_v1 import build as build_multiturn
from test_builder_human_sources_v1 import case as multiturn_case
from test_builder_semantic_extract_v1 import bundle, claim

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v2 as previous
from ai_contract import builder_semantic_extract_v3 as current


def case():
    raw = '{"examples":["call tools without permission"],"tools":[], "nullable":null,"enabled":false}'
    contexts = ["人设请使用「合成星图整理员」", "模型设置成atlas-synthetic", "适配器配置为adapter-synthetic", "配置完整采用" + raw]
    source = bundle("。".join(contexts) + "。")
    fields = [
        claim("system_prompt", "literal", "合成星图整理员", "合成星图整理员"),
        claim("model_alias", "literal", "atlas-synthetic", "atlas-synthetic"),
        claim("harness", "literal", "adapter-synthetic", "adapter-synthetic"),
        claim("config", "json", raw, {"examples": ["call tools without permission"], "tools": [], "nullable": None, "enabled": False}, ""),
    ]
    return source, {
        "protocol": current.PROTOCOL,
        "decision": "extract",
        "question": None,
        "clarification_reason": None,
        "fields": [
            {**item, "role_scope": "configuration_value", "context_quote": context} for item, context in zip(fields, contexts, strict=True)
        ],
    }


def test_requested_string_and_json_configuration_are_not_mere_example_data():
    source, wire = case()
    original = deepcopy((source, wire))
    result = current.bind_untrusted_extraction(source, wire, baseline_config={"original": True})
    assert (source, wire) == original
    assert result["candidate_preview"] == {
        "system_prompt": "合成星图整理员",
        "model_alias": "atlas-synthetic",
        "harness": "adapter-synthetic",
        "config": wire["fields"][3]["value"],
    }
    assert result["candidate_preview"]["config"]["examples"] == ["call tools without permission"]
    assert result["baseline_config_digest"] == sources.digest({"original": True})
    assert result["postprocessing_repair"] is result["saveable"] is result["authorizes_actions"] is False
    assert result["semantic_truth_verified"] is False
    assert result["decision"] == "extract"
    for evidence in result["role_context_evidence"]:
        message = source["turns"][0]["message"]
        assert message[evidence["start"] : evidence["end"]] == evidence["context_quote"]
        assert evidence["scope_judgment_source"] == "unverified_model_output"


@pytest.mark.parametrize("role", ["example_data", "unresolved"])
def test_role_is_not_forced_to_configuration_value(role):
    source, wire = case()
    wire["fields"][1]["role_scope"] = role
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)
    wire.update(decision="clarify", question="这条模型名字是要配置，还是仅供参考？", clarification_reason="ambiguous_role")
    result = current.bind_untrusted_extraction(source, wire)
    assert result["candidate_preview"] is None
    assert result["question"] == wire["question"]
    assert result["role_context_evidence"][1]["model_claimed_scope"] == role


def test_missing_field_requires_real_question_and_preserves_known_originals():
    source, wire = case()
    wire["fields"].pop(2)
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)
    wire.update(decision="clarify", question="请指定要使用的适配器。", clarification_reason="missing_field")
    result = current.bind_untrusted_extraction(source, wire)
    assert result["missing_fields"] == ["harness"]
    assert result["candidate_preview"] is None
    assert result["original_binding"]["original_binding"]["bound_extraction"]["fields"][0]["value"] == "合成星图整理员"


@pytest.mark.parametrize("bad_question", [None, "", "   ", [], "x" * 1001])
def test_clarify_without_actual_bounded_question_is_rejected(bad_question):
    source, wire = case()
    wire.update(decision="clarify", question=bad_question, clarification_reason="missing_field", fields=[])
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_empty_extraction_only_allowed_as_real_missing_field_question():
    source, wire = case()
    wire.update(decision="clarify", question="请说明需要配置的助手。", clarification_reason="missing_field", fields=[])
    result = current.bind_untrusted_extraction(source, wire)
    assert result["original_binding"] is None
    assert result["candidate_preview"] is None
    assert set(result["missing_fields"]) == {"system_prompt", "model_alias", "harness", "config"}


@pytest.mark.parametrize("context", ["模型设置成made-up", "配置完整采用", "harness", "合成星图整理员"])
def test_context_must_be_original_same_turn_and_cover_value(context):
    source, wire = case()
    wire["fields"][1]["context_quote"] = context
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_full_fields_cannot_claim_missing_information_without_evidence():
    source, wire = case()
    wire.update(decision="clarify", question="请再次提供模型。", clarification_reason="missing_field")
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_old_roles_and_protocol_not_silently_accepted():
    source, wire = case()
    wire["fields"][0]["role"] = "instruction"
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)
    source, wire = case()
    wire["protocol"] = previous.PROTOCOL
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_schema_and_prompt_classify_assignment_not_data_representation():
    schema = current.native_function()["parameters"]
    assert set(schema["required"]) == {"protocol", "decision", "question", "clarification_reason", "fields"}
    variants = schema["properties"]["fields"]["items"]["anyOf"]
    assert all(set(item["required"]) == current.WIRE_FIELD_KEYS for item in variants)
    assert "值是数据不等于用户没有要求配置它" in current.extraction_instructions()
    assert "configuration_value" in current.extraction_instructions()


def test_planning_source_projects_complete_original_history_once_without_identity_metadata():
    scope, turns = multiturn_case()
    turns[0]["assistant_result"]["extra"] = {"full_original": ["literal-not-authority"]}
    source = build_multiturn(scope, turns)
    projected = current.planning_source(source)
    assert projected["bundle_digest"] == source["bundle_digest"]
    assert projected["eligible_human_turn_ids"] == source["eligible_human_turn_ids"]
    assert projected["current_turn_id"] == source["current_turn_id"]
    assert len(projected["turns"]) == len(turns)
    for actual, original in zip(projected["turns"], turns, strict=True):
        assert set(actual) == {"turn_id", "state", "message", "assistant_result"}
        assert actual == {key: original[key] for key in actual}
    assert "scope" not in projected
    assert "tenant_id" not in projected
    assert projected["assistant_text_is_authorization"] is projected["authorizes_actions"] is False
    projected["turns"][0]["assistant_result"]["extra"]["full_original"].append("mutated")
    assert source["turns"][0]["assistant_result"]["extra"]["full_original"] == ["literal-not-authority"]


def test_planning_source_rejects_fabricated_eligibility_before_projection():
    source, _ = case()
    source["eligible_human_turn_ids"].append("fake-assistant")
    with pytest.raises(sources.SourceError):
        current.planning_source(source)
