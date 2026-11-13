import pytest

from ai_contract import builder_tool_declarations_v1 as d


@pytest.mark.parametrize(
    "source,mode",
    [
        ("工具模式为 none", "none"),
        ("请设置工具模式为 inherit", "inherit"),
        ('工具配置为 {"mode":"keep"}', "keep"),
        ('工具模式为 selected ["ticket.search"]', "selected"),
    ],
)
def test_declared_original_span(source, mode):
    value = d.tool_declaration(source)
    assert value["status"] == "unique"
    item = value["items"][0]
    assert item["request"]["mode"] == mode
    assert item["span"]["text"] == source[item["span"]["start"] : item["span"]["end"]]
    assert value["selection_is_authorization"] is False


@pytest.mark.parametrize("source", ['{"note":"工具模式为 none"}', "“工具模式为 none”", "```工具模式为 none```"])
def test_data_not_declaration(source):
    assert d.tool_declaration(source)["status"] == "absent"


@pytest.mark.parametrize(
    "source",
    [
        "不要工具模式为 none",
        "工具模式为 none-other",
        '工具模式为 selected ["ticket.search","ticket.search"]',
        '工具配置为 {"mode":"none","mode":"inherit"}',
        "config.x={bad:工具模式为 none}",
        '工具配置为 {"mode":"none","names":[]}',
    ],
)
def test_invalid_not_silent_keep(source):
    assert d.tool_declaration(source)["status"] == "malformed"


def test_conflicting_sources_and_types():
    assert d.tool_declaration("工具模式为 none；工具模式为 inherit")["status"] == "ambiguous"
    assert d.tool_declaration("工具模式为 selected [false]")["status"] == "malformed"
    assert len(d.contract_digest()) == 64


def test_tool_json_is_exclusive_role_not_root_config():
    source = '工具配置为 {"mode":"selected","names":["ticket.search"]}'
    role = d.intent_scopes(source)
    assert role["config_scope"]["status"] == "absent"
    assert role["config_scope"]["eligible_object_ranges"] == []
    assert role["tool_declaration_status"] == "unique"
    assert role["source_digest"] == d.tool_declaration(source)["source_digest"]


def test_joint_roles_keep_original_persona_outer_assignment_and_typed_json():
    source = '人设逐字为“公开助手”；工具配置为 {"mode":"none"}；config.x_flags={"enabled":false,"n":1,"ratio":1.0,"empty":null}'
    role = d.intent_scopes(source)
    assert role["persona_scope"]["status"] == "unique"
    config = role["config_scope"]
    assert config["status"] == "unique"
    span = config["assignment"]
    assert span["text"] == source[span["start"] : span["end"]]
    assert span["path"] == ["x_flags"]
    assert len(config["eligible_object_ranges"]) == 1


@pytest.mark.parametrize(
    "source", ['工具配置为 {"mode":"none","mode":"inherit"}', "工具配置为 {bad:1}", "工具模式为 none；工具模式为 inherit"]
)
def test_invalid_tools_role_cannot_disappear_as_configuration(source):
    assert d.intent_scopes(source)["config_scope"]["status"] == "malformed"


@pytest.mark.parametrize(
    "source,mode,names",
    [
        ("工具模式为无", "none", None),
        ("不配置任何业务工具", "none", None),
        ("不使用业务工具", "none", None),
        ("继承默认业务工具", "inherit", None),
        ("保留当前业务工具", "keep", None),
        ("只使用业务工具ticket.search、ticket.get", "selected", ["ticket.search", "ticket.get"]),
        ('工具配置为指定 ["ticket.search"]', "selected", ["ticket.search"]),
        ("请设置业务工具为无", "none", None),
        ("使用工具：ticket.search和ticket.get", "selected", ["ticket.search", "ticket.get"]),
    ],
)
def test_finite_public_chinese_tool_components(source, mode, names):
    value = d.tool_declaration(source)
    assert value["status"] == "unique"
    assert value["items"][0]["request"] == ({"mode": mode} if names is None else {"mode": mode, "names": names})


@pytest.mark.parametrize("source", ["不要不配置工具", "不继承默认工具", "示例：不配置任何业务工具", "工具模式为未知模式"])
def test_unknown_negative_tool_modes_are_not_silent_keep(source):
    assert d.tool_declaration(source)["status"] == "malformed"


@pytest.mark.parametrize("head", ["人设设置为", "人设设为", "系统提示词设置为", "系统提示是", "角色设定：", "system_prompt="])
def test_public_persona_declaration_heads_keep_exact_quotes(head):
    source = head + "“ 完整公开助手\\n字面值 ”"
    scope = d.intent_scopes(source)["persona_scope"]
    assert scope["status"] == "unique"
    span = scope["ranges"][0]
    assert span["text"] == source[span["start"] : span["end"]] == " 完整公开助手\\n字面值 "


@pytest.mark.parametrize("source", ["model_alias=local-qwen", 'harness="mock"', "模型别名为“local-qwen”", "执行器为 null"])
def test_root_execution_parameters_are_preserved_not_defaulted(source):
    value = d.execution_parameter_scope(source)
    assert value["status"] == "unique" and value["lowering_supported"] is False
    span = value["items"][0]["span"]
    assert span["text"] == source[span["start"] : span["end"]]


@pytest.mark.parametrize(
    "source",
    [
        "人设为“model_alias=local-qwen”",
        '{"note":"harness=mock"}',
        "```harness=mock```",
        "foo.model_alias=local-qwen",
        "model_aliasXYZ=local-qwen",
    ],
)
def test_data_or_nonroot_parameters_are_not_root_selectors(source):
    assert d.execution_parameter_scope(source)["status"] == "absent"


@pytest.mark.parametrize("source", ["harness=true", "model_alias=123", "不要把harness设置为x", 'harness="mock', "{bad:harness=mock}"])
def test_typed_or_negative_parameter_failures_stay_conservative(source):
    assert d.execution_parameter_scope(source)["status"] == "malformed"


def test_repeated_selectors_do_not_pick_first_or_last():
    assert d.execution_parameter_scope("harness=mock；harness=mock")["status"] == "ambiguous"
    assert d.execution_parameter_scope("model_alias=local-qwen；model_alias=default-chat")["status"] == "ambiguous"


@pytest.mark.parametrize("source", ["指定业务工具为ticket.search", "选择工具：ticket.search", "业务工具仅限ticket.search"])
def test_finite_selected_declaration_verb_components(source):
    value = d.tool_declaration(source)
    assert value["status"] == "unique"
    assert value["items"][0]["request"] == {"mode": "selected", "names": ["ticket.search"]}
