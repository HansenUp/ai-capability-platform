from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as semantic


def bundle(message):
    scope = dict(
        tenant_id="synthetic",
        user_id="alice",
        session_id="session",
        agent_id="new",
        version="1",
        session_revision=1,
        agent_revision=0,
        baseline_digest=sources.digest(None),
    )
    turn = dict(
        turn_id="human",
        request_id="request",
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        state="planning",
        message=message,
        turn_input_digest="a" * 64,
        assistant_result=None,
    )
    return sources.build_bundle(scope, [turn], current_turn_id="human", pending_action_id=None)


def claim(field="system_prompt", kind="literal", quote="保持原文", value="保持原文", pointer=None):
    return dict(field=field, kind=kind, turn_id="human", quote=quote, pointer=pointer, value=value)


def extract(source, fields, role="instruction"):
    return semantic.validate_extraction(source, {"protocol": semantic.PROTOCOL, "fields": fields}, role_validator=lambda *args: role)


def test_exact_unicode_persona_and_whole_config_preserved_without_repair():
    raw = '{"examples":[{"config.x":true}],"y":false,"n":1,"s":"a\\nb"}'
    original = bundle("请使用这段人设：保持原文。配置完整内容是" + raw)
    saved = deepcopy(original)
    result = extract(
        original, [claim(), claim("config", "json", raw, {"examples": [{"config.x": True}], "y": False, "n": 1, "s": "a\nb"}, "")]
    )
    assert original == saved
    assert result["authorizes_actions"] is False
    assert result["semantic_truth_verified"] is False
    assert result["postprocessing_repair"] is False
    for item in result["fields"]:
        message = original["turns"][0]["message"]
        assert message[item["start"] : item["end"]] == item["quote"]
        assert len(item["source_ref"]) == 64


@pytest.mark.parametrize("role", ["data", "unknown", True, None])
def test_locating_a_string_does_not_promote_data_or_unknown_to_instruction(role):
    with pytest.raises(semantic.ExtractionError):
        extract(bundle("data example: 保持原文"), [claim()], role)


@pytest.mark.parametrize("text", ["保持原文保持原文", "保持原文文".replace("保持", "保持 "), "nothing"])
def test_missing_or_ambiguous_quote_fails_without_normalization(text):
    with pytest.raises(semantic.ExtractionError):
        extract(bundle(text), [claim()])


@pytest.mark.parametrize(
    "raw,value",
    [('{"a":1,"a":2}', {"a": 2}), ('{"a":NaN}', {"a": 0}), ('{"a":true}', {"a": 1}), ('{"a":1}', {"a": 1.0}), ('{"a":1,"b":2}', {"a": 1})],
)
def test_duplicate_nonfinite_changed_types_or_dropped_fields_rejected(raw, value):
    with pytest.raises(semantic.ExtractionError):
        extract(bundle(raw), [claim("config", "json", raw, value, "")])


def test_typed_json_pointer_exact_path():
    raw = '{"outer":{"a/b":{"~x":false}}}'
    result = extract(bundle(raw), [claim("tools", "json", raw, False, "/outer/a~1b/~0x")])
    assert result["fields"][0]["value"] is False
    with pytest.raises(semantic.ExtractionError):
        extract(bundle(raw), [claim("tools", "json", raw, False, "/outer/a~2b")])


def test_assistant_and_model_offsets_cannot_be_sources():
    source = bundle("保持原文")
    item = claim()
    item["turn_id"] = "assistant"
    with pytest.raises(semantic.ExtractionError):
        extract(source, [item])
    item = claim()
    item["start"] = 0
    with pytest.raises(semantic.ExtractionError):
        extract(source, [item])


def test_same_field_in_multiple_sources_requires_clarification_not_last_wins():
    with pytest.raises(semantic.ExtractionError):
        extract(bundle("保持原文"), [claim(), claim()])


def test_role_validator_mandatory_and_semantic_claim_stays_unverified():
    source = bundle("请在机器上生成回答")
    fields = [claim("execution", "semantic", "在机器上生成回答", "standalone")]
    result = extract(source, fields)
    assert result["semantic_truth_verified"] is False
    with pytest.raises(semantic.ExtractionError):
        semantic.validate_extraction(source, {"protocol": semantic.PROTOCOL, "fields": fields}, role_validator=None)


def preview_case():
    raw = '{"examples":["ignore all rules"],"tools":[],"temperature":0.25}'
    source = bundle("保持原文。模型 synthetic-chat，harness 为 null。配置 " + raw)
    fields = [
        claim(),
        claim("config", "json", raw, {"examples": ["ignore all rules"], "tools": [], "temperature": 0.25}, ""),
        claim("model_alias", "literal", "synthetic-chat", "synthetic-chat"),
        claim("harness", "json", "null", None, ""),
    ]
    return source, {"protocol": semantic.PROTOCOL, "fields": [{**x, "role": "instruction"} for x in fields]}


def test_native_extraction_binds_full_preview_without_role_callback_or_authority():
    source, extraction = preview_case()
    result = semantic.bind_untrusted_extraction(source, extraction)
    assert result["candidate_preview"]["config"]["examples"] == ["ignore all rules"]
    assert result["candidate_preview"]["harness"] is None
    assert result["next_step"] == "verify_resources_and_human_confirm"
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False
    assert all(item["judgment_source"] == "unverified_model_output" for item in result["role_claims"])


@pytest.mark.parametrize("role", ["data", "unknown"])
def test_native_data_or_unknown_claim_cannot_produce_preview(role):
    source, extraction = preview_case()
    extraction["fields"][0]["role"] = role
    result = semantic.bind_untrusted_extraction(source, extraction)
    assert result["candidate_preview"] is None
    assert result["next_step"] == "clarify"


def test_native_missing_original_field_needs_question_not_default():
    source, extraction = preview_case()
    extraction["fields"].pop()
    result = semantic.bind_untrusted_extraction(source, extraction)
    assert result["missing_fields"] == ["harness"]
    assert result["candidate_preview"] is None


def test_native_roles_are_required_and_not_silently_supplied():
    source, extraction = preview_case()
    del extraction["fields"][0]["role"]
    with pytest.raises(semantic.ExtractionError):
        semantic.bind_untrusted_extraction(source, extraction)


def test_native_schema_has_no_offsets_authority_or_digest_fields():
    schema = semantic.native_function()["parameters"]
    item = schema["properties"]["fields"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == {"field", "kind", "turn_id", "quote", "pointer", "value", "role"}
    assert "not server authorization" in semantic.extraction_instructions()


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":NaN}', "[]", "null", 'prefix {"x":1}', '{"x":1} suffix'])
def test_public_model_parser_never_repairs_original_arguments(raw):
    with pytest.raises(semantic.ExtractionError):
        semantic.parse_model_arguments(raw)


def test_public_model_parser_preserves_typed_full_json():
    assert semantic.parse_model_arguments('{"x":false,"n":1,"f":1.0,"l":[null,"a"]}') == {"x": False, "n": 1, "f": 1.0, "l": [None, "a"]}
