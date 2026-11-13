"""Public cross-module conflict cases, no private blind labels or services."""

import json
from copy import deepcopy

import pytest

from ai_contract import ToolSpec
from ai_contract import builder_human_sources_v1 as human
from runtime.execution import builder_multiturn_sources_v1 as fields
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_fields
from runtime.execution import builder_staged_intent_tools_v1 as composer
from runtime.execution import builder_tool_intent_v1 as tools


def compose(config):
    message = (
        "系统提示词逐字为“公开合成查询助手。”；执行模式为chat；保留config="
        + json.dumps(config, ensure_ascii=False, separators=(",", ":"))
        + '；工具模式为selected ["ticket.search"]'
    )
    scope = {
        "tenant_id": "synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 2,
        "agent_revision": 0,
        "baseline_digest": human.digest(None),
    }
    row = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "original",
        "request_id": "original",
        "state": "planning",
        "message": message,
        "turn_input_digest": "c" * 64,
        "assistant_result": None,
    }
    bundle = human.build_bundle(scope, [row], current_turn_id="original", pending_action_id=None)
    catalog = fields.field_catalog(bundle)
    human_selection = {
        "protocol": fields.PROTOCOL,
        "bundle_digest": catalog["bundle_digest"],
        "catalog_digest": catalog["catalog_digest"],
        **{key + "_ref": value["items"][0]["field_ref"] for key, value in catalog["fields"].items()},
    }
    tool_catalog = tool_fields.tool_field_catalog(bundle)
    source_selection = {
        "protocol": tool_fields.PROTOCOL,
        "bundle_digest": tool_catalog["bundle_digest"],
        "catalog_digest": tool_catalog["catalog_digest"],
        "tools_ref": tool_catalog["items"][0]["field_ref"],
    }
    plan_input = {"message": message, "history": [], "baseline": None, "capabilities": None}
    record = composer.record_requirements(bundle, human_selection, source_selection, plan_input)
    tool_scope = {k: v for k, v in scope.items() if k not in {"user_id", "agent_revision"}}
    tool_scope["subject"] = "human:alice"
    spec = ToolSpec(name="ticket.search", description="public independent read", capability_id="cap.ticket.search", data_class="public")
    observed = tools.observe_tools(tool_scope, [spec], quality_profile_available=True)
    selection = {"mode": "selected", "profile_ref": observed["profile_ref"], "references": [observed["items"][0]["reference"]]}
    return composer.compile_proposal(
        bundle,
        human_selection,
        source_selection,
        execution_selection="chat.default",
        tool_selection=selection,
        plan_input=plan_input,
        current_scope=tool_scope,
        observations=[
            {"tool_name": "read_current_draft", "result": {"baseline": None}},
            {"tool_name": "record_requirements", "result": record},
            {"tool_name": "discover_tools", "result": observed},
        ],
    )


@pytest.mark.parametrize(
    "config",
    [
        {"tools": ["ticket.get"], "x_public": {"enabled": False}},
        {"quality_tools": {"policy": "different-explicit-policy"}, "x_public": {"enabled": False}},
    ],
)
def test_conflicting_human_config_and_tool_declaration_requires_clarification(config):
    original = deepcopy(config)
    with pytest.raises(tools.ToolClarification, match="SOURCE_CONFIG_CONFLICT"):
        compose(config)
    assert human.canonical(config) == human.canonical(original)
