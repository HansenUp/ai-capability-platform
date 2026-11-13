"""Public role-envelope and real local ToolSpec projection counterexamples."""

from copy import deepcopy

import pytest

from ai_contract import builder_tool_declarations_v1 as roles
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.execution import builder_tool_intent_v1 as tools


def test_tool_request_object_is_not_a_human_config_assignment():
    message = '工具配置为 {"mode":"selected","names":["ticket.get"]}'
    result = roles.intent_scopes(message)
    assert result["tool_declaration_status"] == "unique"
    assert result["config_scope"]["status"] == "absent"


def test_explicit_human_config_remains_exact_next_to_tool_request_object():
    message = '保留config.x={"a":false,"n":1,"ratio":0.25,"nil":null}；工具配置为 {"mode":"none"}'
    result = roles.intent_scopes(message)
    assert result["config_scope"]["status"] == "unique"
    assert result["config_scope"]["assignment"]["path"] == ["x"]
    assert result["config_scope"]["assignment"]["text"] == '{"a":false,"n":1,"ratio":0.25,"nil":null}'


def test_quoted_tool_syntax_is_persona_data_not_an_actual_selection():
    message = '系统提示词逐字为“只解释工具配置为 {"mode":"inherit"} 这段展示文本。”'
    result = roles.intent_scopes(message)
    # Absent declarations intentionally retain the old lexical result shape.
    assert roles.tool_declaration(message)["status"] == "absent"
    assert result["config_scope"]["status"] == "absent"


def gateway():
    scope = {
        "tenant_id": "synthetic",
        "subject": "human:alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "baseline_digest": "b" * 64,
    }
    spec = LOCAL_TOOLS["ticket.get"]
    item = {
        "id": spec.capability_id,
        "name": spec.name,
        "tenant": "synthetic",
        "decision": "allow",
        "input_schema": deepcopy(spec.input_schema),
        "risk_level": "read",
        "data_class": "public",
        "supports_dry_run": spec.supports_dry_run,
        "requires_idempotency_key": False,
    }
    envelope = {
        "protocol": "builder-session-capabilities-v1",
        "session_id": scope["session_id"],
        "tenant_id": "synthetic",
        "user_id": "alice",
        "agent_id": "target",
        "version": "1",
        "category": "tools",
        "selection_is_authorization": False,
        "status": "verified_current_catalog",
        "catalog": {
            "tenant_id": "synthetic",
            "subject": "human:alice",
            "agent_id": "target",
            "version": "1",
            "source": "gateway_policy_search",
            "config_digest": scope["baseline_digest"],
            "degraded": False,
            "complete": False,
            "snapshot_guaranteed": False,
            "tools": [item],
        },
    }
    return scope, spec, envelope


def test_real_local_descriptor_projects_only_current_public_gateway_classification_without_mutation():
    scope, spec, envelope = gateway()
    original = spec.model_dump(mode="json")
    observed = tools.observe_gateway_catalog(envelope, expected_scope=scope, local_specs=[spec], quality_profile_available=True)
    assert observed["items"][0]["spec"]["data_class"] == "public"
    assert spec.model_dump(mode="json") == original
    assert observed["selection_is_authorization"] is False


@pytest.mark.parametrize("field,value", [("decision", "deny"), ("data_class", "confidential"), ("requires_idempotency_key", 0)])
def test_gateway_denial_or_changed_spec_is_not_an_implicit_local_fallback(field, value):
    scope, spec, envelope = gateway()
    envelope["catalog"]["tools"][0][field] = value
    with pytest.raises((tools.ToolAuthorityChanged, tools.ToolClarification)):
        tools.observe_gateway_catalog(envelope, expected_scope=scope, local_specs=[spec], quality_profile_available=True)
