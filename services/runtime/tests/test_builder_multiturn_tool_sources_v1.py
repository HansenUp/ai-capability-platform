from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_multiturn_tool_sources_v1 as adapter
from runtime.execution import builder_tool_intent_v1 as tools


def case(message='工具模式为 selected ["ticket.search","ticket.get"]'):
    scope = dict(
        tenant_id="synthetic",
        user_id="alice",
        session_id="owned",
        agent_id="target",
        version="1",
        session_revision=2,
        agent_revision=0,
        baseline_digest=sources.digest(None),
    )
    common = dict(tenant_id="synthetic", user_id="alice", session_id="owned", agent_id="target", version="1")
    turns = [
        {
            **common,
            "turn_id": "first",
            "request_id": "one",
            "session_revision": 1,
            "state": "completed",
            "turn_input_digest": "a" * 64,
            "message": message,
            "assistant_result": {"decision": "clarify", "question": "请补充人设。"},
        },
        {
            **common,
            "turn_id": "reply",
            "request_id": "two",
            "session_revision": 2,
            "state": "planning",
            "turn_input_digest": "b" * 64,
            "message": "人设逐字为“公开工具助手。”",
            "assistant_result": None,
        },
    ]
    return scope, turns


def bundle(scope, turns):
    return sources.build_bundle(scope, turns, current_turn_id="reply", pending_action_id=None)


def selection(value):
    c = adapter.tool_field_catalog(value)
    return {
        "protocol": adapter.PROTOCOL,
        "bundle_digest": c["bundle_digest"],
        "catalog_digest": c["catalog_digest"],
        "tools_ref": c["items"][0]["field_ref"] if c["status"] == "unique" else None,
    }


@pytest.mark.parametrize("mode", ["none", "inherit", "keep"])
def test_explicit_nonselected_modes_preserve_original_human_declaration(mode):
    scope, turns = case("工具模式为 " + mode)
    value = bundle(scope, turns)
    result = adapter.resolve_tool_field(value, selection(value))
    assert result["request"] == {"mode": mode} and result["explicit"] is True
    assert result["provenance"]["turn_id"] == "first"
    assert result["provenance"]["span"]["text"] == turns[0]["message"]


def test_selected_names_exact_order_bind_original_human_not_directory_refs():
    scope, turns = case()
    value = bundle(scope, turns)
    result = adapter.resolve_tool_field(value, selection(value))
    assert result["request"] == {"mode": "selected", "names": ["ticket.search", "ticket.get"]}
    assert tools.REQUEST.validate_python(result["request"]).model_dump(mode="json") == result["request"]
    assert result["selection_is_authorization"] is result["executes_actions"] is result["postprocessing_repair"] is False
    assert "references" not in result["request"] and "profile_ref" not in result["request"]


def test_assistant_tool_suggestion_never_authorizes_a_selection():
    scope, turns = case("请补充工具设置。")
    turns[0]["assistant_result"]["question"] = '工具模式为 selected ["ticket.search"]'
    value = bundle(scope, turns)
    result = adapter.resolve_tool_field(value, selection(value))
    assert result["explicit"] is False and result["request"] == {"mode": "keep"} and result["provenance"] is None


@pytest.mark.parametrize(
    "message",
    [
        '人设逐字为“工具模式为 selected ["ticket.search"]”',
        '{"note":"工具模式为 none"}',
        "```text\n工具模式为 none\n```",
    ],
)
def test_data_contained_declarations_not_promoted(message):
    scope, turns = case(message)
    value = bundle(scope, turns)
    assert adapter.tool_field_catalog(value)["status"] == "absent"


@pytest.mark.parametrize(
    "message",
    [
        "不要工具模式为 none",
        "示例：工具模式为 none",
        '工具模式为 selected ["ticket.search","ticket.search"]',
        "工具模式为 selected [true]",
        '工具配置为 {"mode":"none","names":[]}',
        '{"bad":工具模式为 none}',
    ],
)
def test_negative_malformed_or_typed_declaration_requires_human_clarification(message):
    scope, turns = case(message)
    value = bundle(scope, turns)
    assert adapter.tool_field_catalog(value)["status"] == "malformed"
    with pytest.raises(adapter.fields.ClarificationRequired):
        adapter.selection_schema(value)


def test_conflicting_human_turns_do_not_default_to_first_or_latest_mode():
    scope, turns = case("工具模式为 none")
    turns[-1]["message"] += "；工具模式为 inherit"
    value = bundle(scope, turns)
    assert adapter.tool_field_catalog(value)["status"] == "ambiguous"
    with pytest.raises(adapter.fields.ClarificationRequired):
        adapter.resolve_tool_field(value, selection(value))


@pytest.mark.parametrize("kind", ["null", "other_ref", "boolean", "old_revision", "new_message"])
def test_native_cannot_drop_substitute_or_replay_original_tool_field(kind):
    scope, turns = case()
    value = bundle(scope, turns)
    selected = selection(value)
    if kind == "null":
        selected["tools_ref"] = None
    elif kind == "other_ref":
        selected["tools_ref"] = "f" * 16
    elif kind == "boolean":
        selected["tools_ref"] = True
    elif kind == "old_revision":
        scope["session_revision"] = turns[-1]["session_revision"] = 3
        value = bundle(scope, turns)
    else:
        turns[0]["message"] = '工具模式为 selected ["ticket.get"]'
        value = bundle(scope, turns)
    with pytest.raises(sources.SourceError):
        adapter.resolve_tool_field(value, selected)


def test_invalid_field_payload_cannot_sneak_in_actual_catalog_refs():
    scope, turns = case()
    value = bundle(scope, turns)
    selected = deepcopy(selection(value))
    selected["references"] = ["f" * 16]
    with pytest.raises(sources.SourceError):
        adapter.resolve_tool_field(value, selected)


def test_cancelled_human_tool_edit_not_revived_after_new_reply():
    scope, turns = case()
    turns[0]["state"] = "cancelled"
    value = bundle(scope, turns)
    assert adapter.resolve_tool_field(value, selection(value))["explicit"] is False
