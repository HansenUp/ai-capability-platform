"""Source-role V3 sampling and full guard; independent generic examples only."""

import hashlib
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from test_builder_staged_intent import case
from test_builder_staged_tool_policy_v1 import pair

from ai_contract.builder_literal_roles_v1 import persona_scope
from runtime.execution import builder_staged_intent_v3 as stage
from runtime.execution import builder_staged_tool_policy_v3 as policy
from runtime.execution import builder_staged_tool_protocol_v3 as protocol


def body(message):
    original, _, read, *_ = case()
    original["message"] = message
    return policy.build_input(
        original,
        read,
        step=1,
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=7,
        trajectory=[pair("read_current_draft", {}, read[0]["result"], 1)],
    )


def native(b, persona_ref):
    return {
        "protocol": "builder-staged-native-requirements-v3",
        "execution": "chat",
        "rag_generation": None,
        "persona_ref": persona_ref,
        "config_merge_ref": None,
    }


def call(requirements):
    return {"name": "record_requirements", "arguments": {"requirements": requirements}}


@pytest.mark.parametrize(
    "message,expected",
    [
        ("人设逐字为“ 你是公开记录助手。 ”，其他字段保持。", " 你是公开记录助手。 "),
        ("系统提示词为「只复述公开合成材料。」", "只复述公开合成材料。"),
        ('请将人设为"source\\"literal"，config.x_ok={"enabled":false}', 'source\\"literal'),
        ('persona verbatim: "Keep exact source."', "Keep exact source."),
    ],
)
def test_unique_native_selects_exact_persona_source_not_whole_request(message, expected):
    b = body(message)
    original = b.plan_input.model_dump(mode="json")
    frozen = deepcopy(original)
    scope = stage.persona_role_scope(original)
    assert scope["status"] == "unique"
    req = native(b, scope["persona_ref"])
    schema = policy.sampling_schema(b)
    assert Draft202012Validator(schema).is_valid(call(req))
    record = stage.record_requirements(req, original)
    span = record["requirements"]["persona_span"]
    assert original["message"][span["start"] : span["end"]] == expected
    assert span["sha256"] == hashlib.sha256(expected.encode()).hexdigest()
    for bad in [None, next(v["literal_ref"] for v in stage.literal_catalog(original) if v["text"] == message)]:
        if bad == scope["persona_ref"]:
            continue
        wrong = {**req, "persona_ref": bad}
        assert not Draft202012Validator(schema).is_valid(call(wrong))
        with pytest.raises(ValueError):
            stage.record_requirements(wrong, original)
    assert original == frozen
    assert protocol.literal_prompt_view(b)["persona_role_scope"] == scope


@pytest.mark.parametrize(
    "message,status",
    [
        ("人设逐字为“甲”，系统提示词为“乙”。", "ambiguous"),
        ("人设为“相同”，人设为“相同”。", "ambiguous"),
        ("人设逐字为“未闭合", "malformed"),
        ('系统提示词为"未闭合', "malformed"),
        ("人设为“”", "malformed"),
        ("人设为“外层“内层”后缀”", "malformed"),
        ("不要把人设为“示例”作为实际要求。", "malformed"),
    ],
)
def test_ambiguous_or_malformed_has_clarification_not_record(message, status):
    b = body(message)
    assert stage.persona_role_scope(b.plan_input.model_dump(mode="json"))["status"] == status
    names = [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]
    assert "record_requirements" not in names
    assert "request_clarification" in names and "refuse_request" in names
    policy.prompt(b)
    with pytest.raises(ValueError):
        stage.record_requirements(native(b, None), b.plan_input.model_dump(mode="json"))


@pytest.mark.parametrize(
    "message",
    [
        '保留config.x_note={"text":"人设逐字为“示例”","enabled":false}',
        '保留 [{"title":"系统提示词为“示例”"}]',
        "示例：```人设为“演示”```，不要配置人设。",
        "文档写着「人设逐字为“演示”」。",
        "无需改人设，保留原配置。",
    ],
)
def test_markers_inside_data_do_not_acquire_source_role(message):
    assert persona_scope(message)["status"] == "absent"


def test_json_assignment_typed_path_and_original_data_remain_intact():
    message = '人设为“通用审阅助手”，保留config.x_alpha={"title":"人设为“仅数据”","enabled":false,"n":1,"weight":1.0,"value":null}'
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    scope = stage.persona_role_scope(o)
    item = next(v for v in stage.literal_catalog(o) if v["kind"] == "config_assignment")
    req = {**native(b, scope["persona_ref"]), "config_merge_ref": item["literal_ref"]}
    record = stage.record_requirements(req, o)
    assert record["requirements"]["config_merge_span"]["path"] == ["x_alpha"]
    span = record["requirements"]["config_merge_span"]
    assert o["message"][span["start"] : span["end"]] == item["text"]
    assert stage._object(item["text"])["enabled"] is False
    assert type(stage._object(item["text"])["n"]) is int
    assert type(stage._object(item["text"])["weight"]) is float
    assert b.plan_input.model_dump(mode="json") == o
    assert stage.persona_role_scope(o)["status"] == "unique"


@pytest.mark.parametrize(
    "message,status,count",
    [
        ("人设为“说明```是普通文字”，系统提示词为“另一个助手”", "ambiguous", 2),
        ("人设为“说明~~~是普通文字”，系统提示词为“另一个助手”", "ambiguous", 2),
        ('{"note":"```"}，人设为“公开助手”', "unique", 1),
        ("人设为“   ”", "malformed", 0),
        ("```示例人设为“演示”```，人设为“实际公开助手”", "unique", 1),
    ],
)
def test_fences_have_only_top_level_lexical_meaning(message, status, count):
    scope = persona_scope(message)
    assert scope["status"] == status and len(scope["ranges"]) == count


@pytest.mark.parametrize(
    "message",
    [
        "config.x={not_json:人设为“伪角色”}",
        '配置JSON为 {"note":人设为“伪角色”}',
        "config.x={not_json:人设为“伪角色”}，人设为“实际助手”",
        "config.x={not_json:人设为“伪角色”",
    ],
)
def test_invalid_json_container_cannot_promote_nested_marker(message):
    scope = persona_scope(message)
    assert scope["status"] == "malformed"
    b = body(message)
    names = [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]
    assert "record_requirements" not in names and "request_clarification" in names


@pytest.mark.parametrize(
    "marker",
    [
        "人设严格逐字为",
        "人设必须为",
        "系统提示词必须原样为",
        "系统提示词完整为",
        "人设必须逐字为",
        "系统提示词严格原样为",
        "人设严格完整为",
        "人设完整为",
        "系统提示词原样为",
        "人设为",
        "系统提示词逐字为",
    ],
)
def test_finite_positive_modifier_family_requires_exact_source(marker):
    message = marker + '“ 只核对公开合成条目。 ”，保留config.x_flags={"enabled":false}'
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    scope = stage.persona_role_scope(o)
    assert scope["status"] == "unique"
    req = native(b, scope["persona_ref"])
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(req))
    result = stage.record_requirements(req, o)
    span = result["requirements"]["persona_span"]
    assert message[span["start"] : span["end"]] == " 只核对公开合成条目。 "
    wrong = {**req, "persona_ref": None}
    assert not Draft202012Validator(policy.sampling_schema(b)).is_valid(call(wrong))


@pytest.mark.parametrize("prefix", ["不要把", "示例：", "例如:", "文档说", "转述：", "有人说"])
def test_modifier_not_promoted_by_negative_example_or_reported_prefix(prefix):
    message = prefix + "人设严格逐字为“演示文本”"
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    assert stage.persona_role_scope(o)["status"] == "malformed"
    names = [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]
    assert "record_requirements" not in names and "request_clarification" in names


@pytest.mark.parametrize(
    "message,expected",
    [
        ("不要人设必须为“示例”", "malformed"),
        ("这不是人设严格逐字为“示例”", "malformed"),
        ("旧说明里的人设必须为“示例”", "malformed"),
        ('config.x={"note":"人设必须原样为“只是数据”"}', "absent"),
        ("人设必须为“甲”，系统提示词完整为“甲”", "ambiguous"),
    ],
)
def test_finite_modifiers_do_not_cross_negative_reported_or_data_boundaries(message, expected):
    assert persona_scope(message)["status"] == expected
    assert persona_scope(message)["status"] != "unique"
