"""V4 joint source-role contract, no native or independent private cases."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from test_builder_staged_intent import case
from test_builder_staged_tool_policy_v1 import pair

from ai_contract.builder_configuration_roles_v1 import intent_scopes
from runtime.execution import builder_staged_intent_v4 as stage
from runtime.execution import builder_staged_tool_policy_v4 as policy


def body(message, baseline=None):
    o, _, read, *_ = case(baseline=baseline)
    o["message"] = message
    return policy.build_input(
        o,
        read,
        step=1,
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=7,
        trajectory=[pair("read_current_draft", {}, read[0]["result"], 1)],
    )


def native(b, execution="standalone"):
    o = b.plan_input.model_dump(mode="json")
    s = stage.source_intent_scopes(o)
    return {
        "protocol": "builder-staged-native-requirements-v4",
        "execution": execution,
        "rag_generation": "keyword" if execution == "rag" else None,
        "persona_ref": stage.persona_role_scope(o)["persona_ref"],
        "config_merge_ref": stage._config_source_ref(o, s) if s["config_scope"]["status"] == "unique" else None,
    }


def call(req):
    return {"name": "record_requirements", "arguments": {"requirements": req}}


@pytest.mark.parametrize(
    "directive",
    [
        "必须使用真实本地模型",
        "采用独立本地对话模型模板",
        "采用当前有权读取的独立本地对话模型模板",
        "明确选择当前已验证的本地独立生成模板",
        "选择已验证的独立本地生成模型模板",
        "选择当前已验证的本地独立生成模板",
        "通过模型目录选择独立本地生成模型模板",
        "执行模式为“standalone”",
        "执行模式为独立本地生成",
    ],
)
def test_joint_explicit_mode_persona_config_and_actual_discovery_precondition(directive):
    message = (
        directive
        + "，人设必须为“ 公开合成材料审阅员。 ”，config.x_alpha="
        + '{"enabled":false,"n":1,"weight":1.0,"reserved":null,"nested":{"values":[false,2]}}'
    )
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    frozen = deepcopy(o)
    req = native(b)
    scope = stage.source_intent_scopes(o)
    assert scope["execution_scope"]["execution"] == "standalone"
    assert scope["config_scope"]["status"] == "unique"
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(req))
    for key, value in [("execution", "chat"), ("config_merge_ref", None)]:
        bad = {**req, key: value}
        assert not Draft202012Validator(policy.sampling_schema(b)).is_valid(call(bad))
        with pytest.raises(ValueError):
            stage.record_requirements(bad, o)
    record = stage.record_requirements(req, o)
    r = record["requirements"]
    span = r["config_merge_span"]
    assert span["path"] == ["x_alpha"]
    assert type(stage._object(message[span["start"] : span["end"]])["n"]) is int
    assert type(stage._object(message[span["start"] : span["end"]])["weight"]) is float
    obs = [*b.observations, {"tool_name": "record_requirements", "result": record}]
    traj = [*b.trajectory, pair("record_requirements", {"requirements": req}, record, 2)]
    current = policy.build_input(o, obs, step=2, remaining_tokens=23000, remaining_seconds=800, remaining_native_calls=6, trajectory=traj)
    names = [v["properties"]["name"]["const"] for v in policy.sampling_schema(current)["oneOf"]]
    assert "discover_models" in names and "propose_selection" not in names
    assert o == frozen and b.trajectory[0]["result"] == {"baseline": None}


@pytest.mark.parametrize(
    "message,config_status,execution_status",
    [
        ('config.x={"a":1}，config.y={"b":2}', "ambiguous", "absent"),
        ('config.x={"a":1}，config.x.y={"b":2}', "ambiguous", "absent"),
        ('config.x={"a":1}，config.x={"a":1}', "ambiguous", "absent"),
        ('config.__proto__={"a":{"inner":true}}', "malformed", "absent"),
        ('config["x"]={"a":{"inner":true}}', "malformed", "absent"),
        ('root.config.x={"a":{"inner":true}}', "malformed", "absent"),
        ('xconfig.x={"a":{"inner":true}}', "malformed", "absent"),
        ("config.x={bad:必须使用真实本地模型}", "malformed", "malformed"),
        ('config.x={"a":1', "malformed", "absent"),
        ('config.x={"a":1,"a":2}', "malformed", "absent"),
        ('config.x={"a":1e309}', "malformed", "absent"),
        ('不要保留config.x={"a":1}', "malformed", "absent"),
        ("使用真实本地模型，使用默认对话", "absent", "ambiguous"),
        ("执行模式为standaloneXYZ", "absent", "malformed"),
        ("执行模式为chatty", "absent", "malformed"),
        ("不要使用真实本地模型", "absent", "malformed"),
        ("旧说明里使用真实本地模型", "absent", "malformed"),
        ("示例：选择已验证的本地独立生成模板", "absent", "malformed"),
    ],
)
def test_bad_or_ambiguous_source_roles_clarify_not_guess(message, config_status, execution_status):
    s = intent_scopes(message)
    assert s["config_scope"]["status"] == config_status
    assert s["execution_scope"]["status"] == execution_status
    b = body(message)
    names = [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]
    assert "record_requirements" not in names and "request_clarification" in names and "refuse_request" in names
    policy.prompt(b)


@pytest.mark.parametrize(
    "message",
    [
        'config.x={"text":"选择当前已验证的本地独立生成模板"}',
        "人设必须为“选择已验证的本地独立生成模板，并保留config.x={text}”",
        '```选择当前已验证的本地独立生成模板，config.x={"a":1}```',
        '「选择当前已验证的本地独立生成模板，config.x={"a":1}」',
    ],
)
def test_data_cannot_become_execution_or_nested_assignment(message):
    s = intent_scopes(message)
    assert s["execution_scope"]["status"] == "absent"
    assert s["config_scope"]["status"] == ("unique" if message.startswith("config.x=") else "absent")


@pytest.mark.parametrize(
    "declaration", ['config={"enabled":false,"n":1}', '完整配置扩展为{"enabled":false,"n":1}', '配置为{"enabled":false,"n":1}']
)
def test_complete_root_config_source_is_mandatory_whole_object(declaration):
    b = body("使用默认对话，" + declaration)
    o = b.plan_input.model_dump(mode="json")
    req = native(b, "chat")
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(req))
    record = stage.record_requirements(req, o)
    assert "path" not in record["requirements"]["config_merge_span"]
    span = record["requirements"]["config_merge_span"]
    assert stage._object(o["message"][span["start"] : span["end"]]) == {"enabled": False, "n": 1}
    with pytest.raises(ValueError):
        stage.record_requirements({**req, "config_merge_ref": None}, o)


def test_chat_keep_and_unstated_modes_are_not_forced_to_standalone():
    for directive, execution in [("使用默认对话", "chat"), ("执行模式为“chat”", "chat")]:
        b = body(directive)
        assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(native(b, execution)))
    b = body("执行模式为keep")
    assert "record_requirements" not in [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]
    b = body("执行模式为keep", {"system_prompt": "原文", "model_alias": "default-chat", "harness": None, "config": {"x": False}})
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(native(b, "keep")))
    b = body("请拟一个合成助手。")
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(native(b, "chat")))


@pytest.mark.parametrize(
    "message",
    [
        '人设为“记录字符串config.x={"enabled":false}”',
        '```config.x={"enabled":false}```',
        '「config.x={"enabled":false}」',
        '[{"enabled":false}]',
    ],
)
def test_quoted_fenced_or_array_inner_json_cannot_be_selected_as_config(message):
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    req = native(b, "chat")
    scopes = stage.source_intent_scopes(o)
    assert scopes["config_scope"]["eligible_object_ranges"] == []
    candidates = [v for v in stage.literal_catalog(o) if v["kind"] in {"json_object", "config_assignment"}]
    for item in candidates:
        bad = {**req, "config_merge_ref": item["literal_ref"]}
        assert not Draft202012Validator(policy.sampling_schema(b)).is_valid(call(bad))
        with pytest.raises(ValueError):
            stage.record_requirements(bad, o)


def test_top_level_legacy_json_still_eligible_but_its_inner_json_is_not():
    message = '请核对扩展 {"outer":{"enabled":false}}'
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    req = native(b, "chat")
    candidates = [v for v in stage.literal_catalog(o) if v["kind"] == "json_object"]
    assert len(stage.source_intent_scopes(o)["config_scope"]["eligible_object_ranges"]) == 1
    for item in candidates:
        changed = {**req, "config_merge_ref": item["literal_ref"]}
        valid = item["text"] == '{"outer":{"enabled":false}}'
        assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(changed)) == valid
        if valid:
            stage.record_requirements(changed, o)
        else:
            with pytest.raises(ValueError):
                stage.record_requirements(changed, o)


@pytest.mark.parametrize("verb", ["采用", "明确选择"])
@pytest.mark.parametrize("modifier", ["当前已经验证完成的", "已验证的", "当前已验证通过的", "当前已经授权可用的"])
@pytest.mark.parametrize("mode", ["本地独立文本生成模板", "独立本地生成模型模板", "本地文本生成模型模板", "真实本地对话模型模板"])
def test_composable_finite_positive_components(verb, modifier, mode):
    message = verb + modifier + mode + '，人设必须为“ 公开合成审阅员。 ”，config.x_flags={"enabled":false,"n":1,"weight":1.0,"v":null}'
    b = body(message)
    o = b.plan_input.model_dump(mode="json")
    scope = stage.source_intent_scopes(o)
    assert scope["execution_scope"]["status"] == "unique"
    assert scope["execution_scope"]["execution"] == "standalone"
    valid = native(b)
    assert Draft202012Validator(policy.sampling_schema(b)).is_valid(call(valid))
    assert not Draft202012Validator(policy.sampling_schema(b)).is_valid(call({**valid, "execution": "chat"}))
    record = stage.record_requirements(valid, o)
    assert record["requirements"]["config_merge_span"]["path"] == ["x_flags"]


@pytest.mark.parametrize(
    "message,status",
    [
        ("不要采用当前已经验证完成的本地独立文本生成模板", "malformed"),
        ("旧说明：选择已验证的本地文本生成模板", "malformed"),
        ("示例：明确选择当前已经验证完成的本地独立文本生成模板", "malformed"),
        ("选择已验证的本地本地生成模板", "malformed"),
        ("选择已验证的独立未知类型模板", "malformed"),
        ("选择当前已验证的文本推理模板", "malformed"),
        ("选择当前已经验证完成的本地独立文本生成模板XYZ", "malformed"),
        ("人设为“选择当前已经验证完成的本地独立文本生成模板”", "absent"),
        ('config.x={"note":"选择已验证的本地独立文本生成模板"}', "absent"),
        ("```选择当前已经验证完成的本地独立文本生成模板```", "absent"),
    ],
)
def test_composable_components_preserve_conservative_boundaries(message, status):
    scope = intent_scopes(message)
    assert scope["execution_scope"]["status"] == status
    if status == "malformed":
        b = body(message)
        assert "record_requirements" not in [v["properties"]["name"]["const"] for v in policy.sampling_schema(b)["oneOf"]]


@pytest.mark.parametrize(
    "message",
    [
        "执行模式为chat-language",
        "执行模式为standalone/custom",
        "执行模式为standalone_custom",
        '执行模式为"chat-language"',
        "使用chat-language",
    ],
)
def test_mode_full_lexeme_never_accepts_unknown_suffix(message):
    assert intent_scopes(message)["execution_scope"]["status"] == "malformed"


@pytest.mark.parametrize("value", ["本地独立文本生成模板", "当前已经验证完成的本地独立文本生成模型模板"])
def test_explicit_mode_declaration_uses_same_finite_component_grammar(value):
    for message in ["执行模式为" + value, "执行模式为“" + value + "”"]:
        assert intent_scopes(message)["execution_scope"]["execution"] == "standalone"
