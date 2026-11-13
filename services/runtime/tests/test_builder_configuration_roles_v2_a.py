"""Public source grammar regression; not model semantic qualification."""

import json
from pathlib import Path

import pytest

from ai_contract import builder_configuration_roles_v2 as roles
from ai_contract import builder_model_selector_sources_v1 as selectors

CASES = json.loads((Path(__file__).parent / "fixtures/builder_public_semantic_matrix_c.json").read_bytes())["source_checks"]


@pytest.mark.parametrize("case", [c for c in CASES if c["field"] in {"persona", "execution", "tools"}], ids=lambda c: c["id"])
def test_public_explicit_source(case):
    text = case["message"]
    if case["field"] == "tools":
        value = roles.tool_declaration(text)
        assert value["status"] == "unique"
        assert value["items"][0]["request"] == case["expected"]
        span = value["items"][0]["span"]
        assert text[span["start"] : span["end"]] == span["text"]
    else:
        value = roles.intent_scopes(text)[case["field"] + "_scope"]
        assert value["status"] == "unique"
        if case["field"] == "persona":
            assert len(value["ranges"]) == 1
            span = value["ranges"][0]
            assert span["text"] == case["expected"] == text[span["start"] : span["end"]]
        else:
            assert value["execution"] == case["expected"]


@pytest.mark.parametrize(
    "text",
    [
        "不要采用chat执行方式。",
        "旧说明里的采用chat执行方式。",
        "执行模式为chat-language",
        "执行模式为standalone/custom",
        "不要请把系统提示词设置为“示例”",
        "示例：系统提示词必须逐字保存为“示例”",
        "不要明确选择业务工具ticket.get",
    ],
)
def test_no_negative_or_partial_promotion(text):
    scope = roles.intent_scopes(text)
    assert scope["execution_scope"]["status"] != "unique"
    assert scope["persona_scope"]["status"] != "unique"
    assert roles.tool_declaration(text)["status"] != "unique"


@pytest.mark.parametrize(
    "text",
    [
        'config.x={"note":"采用chat执行方式。明确选择业务工具ticket.get"}',
        "```\n请把系统提示词设置为“示例”。采用chat执行方式。\n```",
    ],
)
def test_data_is_not_source_role(text):
    scope = roles.intent_scopes(text)
    assert scope["execution_scope"]["status"] != "unique"
    assert scope["persona_scope"]["status"] != "unique"
    assert roles.tool_declaration(text)["status"] != "unique"


@pytest.mark.parametrize("case", [c for c in CASES if c["field"] not in {"persona", "execution", "tools"}], ids=lambda c: c["id"])
def test_other_public_fields_use_real_selector_parser_and_isolation(case):
    result = selectors.selector_declarations(case["message"])
    if case["field"] == "selector":
        assert result["status"] == "unique"
        if case["expected"] is not None:
            assert len(result["items"]) == 1
            assert {key: result["items"][0][key] for key in ("field", "value")} == case["expected"]
        for item in result["items"]:
            span = item["declaration_span"]
            assert case["message"][span["start"] : span["end"]] == span["text"]
    else:
        assert result["status"] == "absent"
        assert roles.tool_declaration(case["message"])["status"] == "absent"
        scope = roles.intent_scopes(case["message"])
        if case["field"] == "quoted-data":
            assert scope["persona_scope"]["status"] == "unique"
            assert scope["execution_scope"]["status"] == "absent"
        else:
            assert scope["config_scope"]["status"] == "unique"
