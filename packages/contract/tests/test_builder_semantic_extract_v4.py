import json
from copy import deepcopy

import pytest
from test_builder_semantic_extract_v1 import bundle
from test_builder_semantic_extract_v3 import case as previous_case

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v3 as previous
from ai_contract import builder_semantic_extract_v4 as current


def case():
    source, old = previous_case()
    fields = []
    for field in old["fields"]:
        selector = {"kind": field["kind"], "quote": field["quote"]}
        if field["kind"] == "json":
            selector["pointer"] = field["pointer"]
        prefix = field["context_quote"].split(field["quote"])[0]
        fields.append(
            {
                "field": field["field"],
                "turn_id": field["turn_id"],
                "selector": selector,
                "role_scope": field["role_scope"],
                "context_start_quote": prefix if prefix else None,
            }
        )
    return source, {
        "protocol": current.PROTOCOL,
        "decision": old["decision"],
        "question": old["question"],
        "clarification_reason": old["clarification_reason"],
        "fields": fields,
    }


def test_compact_wire_derives_values_and_context_without_model_output_repair():
    source, wire = case()
    original = deepcopy((source, wire))
    result = current.bind_untrusted_extraction(source, wire, baseline_config={"old": True})
    assert (source, wire) == original
    assert result["original_wire"] == wire
    expected = previous.bind_untrusted_extraction(source, previous_case()[1])["candidate_preview"]
    assert result["candidate_preview"] == expected
    assert result["derived_values_are_model_output"] is False
    assert result["postprocessing_repair"] is result["saveable"] is result["authorizes_actions"] is False
    assert result["baseline_config_digest"] == sources.digest({"old": True})
    assert result["lowering_contract_digest"] == current.lowering_contract_digest()
    for record in result["derived_records"]:
        message = source["turns"][0]["message"]
        span = record["context_span"]
        assert message[span["start"] : span["end"]] == record["derived_full_context"]
        assert record["authorizes_actions"] is record["semantic_truth_verified"] is False
    assert result["derived_records"][3]["derived_typed_value"]["enabled"] is False
    assert result["derived_records"][3]["derived_typed_value"]["nullable"] is None
    assert result["derived_records"][3]["value_origin"] == "strict_original_json_pointer"


def test_native_arguments_contain_config_json_only_once():
    _, wire = case()
    config = wire["fields"][3]
    raw = config["selector"]["quote"]
    encoded_quote = json.dumps(raw, ensure_ascii=False)[1:-1]
    assert json.dumps(wire, ensure_ascii=False).count(encoded_quote) == 1
    assert "value" not in config["selector"]
    assert "context_quote" not in config
    assert raw not in config["context_start_quote"]


@pytest.mark.parametrize("alter", ["invented_quote", "extra_value", "double_escape", "context_repeat", "wrong_pointer"])
def test_no_extra_native_value_double_unescape_or_context_json_duplication(alter):
    source, wire = case()
    field = wire["fields"][3]
    if alter == "invented_quote":
        field["selector"]["quote"] = '{"made_up":true}'
    elif alter == "extra_value":
        field["selector"]["value"] = {"answer_repair": True}
    elif alter == "double_escape":
        field["selector"]["quote"] = field["selector"]["quote"].replace('"', '\\"')
    elif alter == "context_repeat":
        field["context_start_quote"] = field["selector"]["quote"]
    else:
        field["selector"]["pointer"] = "/missing"
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


@pytest.mark.parametrize("role", ["example_data", "unresolved"])
def test_scope_is_not_forced_to_configuration_and_question_remains_real(role):
    source, wire = case()
    wire["fields"][1]["role_scope"] = role
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)
    wire.update(decision="clarify", question="模型名字应配置还是仅作为资料？", clarification_reason="ambiguous_role")
    result = current.bind_untrusted_extraction(source, wire)
    assert result["candidate_preview"] is None
    assert result["question"] == wire["question"]
    assert result["derived_records"][1]["model_claimed_scope"] == role


def test_missing_original_field_is_not_filled_from_baseline_or_template():
    source, wire = case()
    wire["fields"].pop(2)
    wire.update(decision="clarify", question="请指定适配器。", clarification_reason="missing_field")
    result = current.bind_untrusted_extraction(source, wire, baseline_config={"harness": "not-authority"})
    assert result["candidate_preview"] is None
    assert result["missing_fields"] == ["harness"]


def test_empty_fields_with_actual_question_is_retained():
    source, wire = case()
    wire.update(decision="clarify", question="需要怎样的助手？", clarification_reason="missing_field", fields=[])
    result = current.bind_untrusted_extraction(source, wire)
    assert result["derived_records"] == []
    assert result["candidate_preview"] is None
    assert result["question"] == wire["question"]


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}'])
def test_json_lowering_rejects_original_duplicate_keys_and_nonfinite_values(raw):
    source = bundle("配置明确采用" + raw)
    wire = {
        "protocol": current.PROTOCOL,
        "decision": "clarify",
        "question": "其他字段是什么？",
        "clarification_reason": "missing_field",
        "fields": [
            {
                "field": "config",
                "turn_id": "human",
                "selector": {"kind": "json", "quote": raw, "pointer": ""},
                "role_scope": "configuration_value",
                "context_start_quote": "配置明确采用",
            }
        ],
    }
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_json_pointer_is_prior_explicit_lowering_not_field_dropping_repair():
    raw = '{"outer":{"flag":false,"n":1,"v":1.0},"unselected":"kept in original quote"}'
    source = bundle("配置原JSON为" + raw)
    wire = {
        "protocol": current.PROTOCOL,
        "decision": "clarify",
        "question": "还需指定人设和执行设置。",
        "clarification_reason": "missing_field",
        "fields": [
            {
                "field": "config",
                "turn_id": "human",
                "selector": {"kind": "json", "quote": raw, "pointer": "/outer"},
                "role_scope": "configuration_value",
                "context_start_quote": "配置原JSON为",
            }
        ],
    }
    result = current.bind_untrusted_extraction(source, wire)
    record = result["derived_records"][0]
    assert record["derived_typed_value"] == {"flag": False, "n": 1, "v": 1.0}
    assert type(record["derived_typed_value"]["n"]) is int
    assert type(record["derived_typed_value"]["v"]) is float
    assert record["original_selector"]["quote"] == raw


def test_reply_without_introducing_words_can_use_null_context_start():
    source = bundle("adapter-synthetic")
    wire = {
        "protocol": current.PROTOCOL,
        "decision": "clarify",
        "question": "请继续明确其余配置。",
        "clarification_reason": "missing_field",
        "fields": [
            {
                "field": "harness",
                "turn_id": "human",
                "selector": {"kind": "literal", "quote": "adapter-synthetic"},
                "role_scope": "configuration_value",
                "context_start_quote": None,
            }
        ],
    }
    result = current.bind_untrusted_extraction(source, wire)
    assert result["derived_records"][0]["derived_full_context"] == "adapter-synthetic"
    assert result["semantic_truth_verified"] is False


def test_unsupported_field_and_foreign_human_fail_closed():
    source, wire = case()
    wire["fields"][0]["turn_id"] = "assistant"
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_v3_is_not_silently_selected_as_v4_and_projection_preserves_all_text():
    source, wire = case()
    assert current.planning_source(source) == previous.planning_source(source)
    wire["protocol"] = previous.PROTOCOL
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)


def test_fields_string_cannot_be_reparsed_into_an_array_to_fix_model_output():
    source, wire = case()
    wire["fields"] = json.dumps(wire["fields"], ensure_ascii=False)
    parsed = current.parse_model_arguments(json.dumps(wire, ensure_ascii=False))
    assert type(parsed["fields"]) is str
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, parsed)


def test_selector_string_cannot_be_unescaped_into_an_object():
    source, wire = case()
    wire["fields"][0]["selector"] = json.dumps(wire["fields"][0]["selector"])
    with pytest.raises(binding.ExtractionError):
        current.bind_untrusted_extraction(source, wire)
