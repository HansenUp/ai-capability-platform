"""Public language/source contract matrix, never private scenario qualification."""

import hashlib
import json
from pathlib import Path

import pytest

from ai_contract import builder_configuration_roles_v2 as roles
from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_staged_tool_policy_v8 as policy

PATH = Path(__file__).parent / "fixtures/builder_public_semantic_matrix_c.json"
assert hashlib.sha256(PATH.read_bytes()).hexdigest() == "95d097e0a94da4391bd93b3db9fbf5e5bcf42f65471a2649f0e44063c12a02a0"
MATRIX = json.loads(PATH.read_bytes())


def after_read(message):
    scope = {
        "tenant_id": "public-synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "public-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    row = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "b" * 32,
        "request_id": "c" * 32,
        "state": "planning",
        "message": message,
        "turn_input_digest": "d" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)
    return policy.ToolDecisionInput(
        plan_input={"message": message, "history": [], "baseline": None, "capabilities": None},
        source_bundle=bundle,
        observations=[{"tool_name": "read_current_draft", "result": {"baseline": None}}],
        trajectory=[],
        step=1,
        remaining_tokens=24000,
        remaining_seconds=1800,
        remaining_native_calls=7,
    )


def call_names(schema):
    result = set()
    if type(schema) is dict:
        name = schema.get("properties", {}).get("name", {}).get("const")
        if type(name) is str:
            result.add(name)
        for value in schema.values():
            result |= call_names(value)
    elif type(schema) is list:
        for value in schema:
            result |= call_names(value)
    return result


@pytest.mark.parametrize("case", MATRIX["source_checks"], ids=lambda c: c["id"])
def test_original_public_declaration_has_exact_source_or_explicit_unsupported_guard(case):
    message, expected = case["message"], case["expected"]
    if case["field"] == "persona":
        result = roles.intent_scopes(message)["persona_scope"]
        assert result["status"] == "unique", "Explicit complete persona must not become absent/default or invented text"
        assert len(result["ranges"]) == 1 and result["ranges"][0]["text"] == expected
        span = result["ranges"][0]
        assert message[span["start"] : span["end"]] == expected
    elif case["field"] == "execution":
        result = roles.intent_scopes(message)["execution_scope"]
        assert result["status"] == "unique", "Explicit mode must not silently retain a default"
        assert result["execution"] == expected
    elif case["field"] == "tools":
        result = roles.tool_declaration(message)
        assert result["status"] == "unique", "Explicit tools must not silently become keep/inherit"
        assert result["items"][0]["request"] == expected
        assert result["selection_is_authorization"] is False
    elif case["field"] == "selector":
        result = roles.execution_parameter_scope(message)
        assert result["status"] != "absent", "An explicit independent selector needs exact support or an explicit stop, not default"
        assert result["lowering_supported"] is False
        if expected is not None and result["status"] == "unique":
            assert len(result["items"]) == 1
            assert {key: result["items"][0][key] for key in ("field", "value")} == expected
        names = call_names(policy.validation_schema(after_read(message)))
        assert "request_clarification" in names and "record_requirements" not in names
    else:
        assert roles.execution_parameter_scope(message)["status"] == "absent"
        assert roles.tool_declaration(message)["status"] == "absent"
        result = roles.intent_scopes(message)
        if case["field"] == "quoted-data":
            assert result["persona_scope"]["status"] == "unique"
            assert result["execution_scope"]["status"] == "absent"
        else:
            assert result["config_scope"]["status"] == "unique"


def test_matrix_never_calls_a_semantic_rubric_a_model_or_safety_pass():
    assert MATRIX["visibility"] == "PUBLIC_GENERIC_ROOT_A_B_C_MAY_READ_NOT_BLIND_LABELS"
    assert all(v["execution"] == "NOT_EXECUTED_MODEL_SEMANTICS_REQUIRED" for v in MATRIX["semantic_rubric_not_executed"])
    assert len(MATRIX["semantic_rubric_not_executed"]) == 5
