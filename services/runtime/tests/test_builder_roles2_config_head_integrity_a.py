"""Config head lexical safety fix, actual source/catalog/compiler consumers."""

import json
from copy import deepcopy

import pytest

from ai_contract import builder_human_sources_v1 as sources
from runtime.execution import builder_multiturn_sources_v2 as human
from runtime.execution import builder_multiturn_tool_sources_v2 as tool_sources
from runtime.execution import builder_staged_intent_tools_v2 as composer
from runtime.execution import builder_staged_tool_policy_v9 as policy


def context(config_text):
    message = "人设为“公开助手”；执行模式为chat；" + config_text + "；工具模式为none"
    scope = {
        "tenant_id": "default",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "synthetic-target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    plan = {"message": message, "history": [], "baseline": None, "capabilities": None}
    turn = {
        **{key: scope[key] for key in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "b" * 32,
        "request_id": "c" * 32,
        "state": "planning",
        "message": message,
        "turn_input_digest": sources.digest(plan),
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [turn], current_turn_id=turn["turn_id"], pending_action_id=None)
    current = {
        "tenant_id": scope["tenant_id"],
        "subject": "human:alice",
        "session_id": scope["session_id"],
        "agent_id": scope["agent_id"],
        "version": "1",
        "session_revision": 1,
        "baseline_digest": scope["baseline_digest"],
    }
    return plan, bundle, current


def selection(schema):
    return {key: (value["const"] if "const" in value else value["enum"][0]) for key, value in schema["properties"].items()}


@pytest.mark.parametrize(
    "text",
    [
        'config.x={"note":"config.example"}；config.y={"enabled":false}',
        'config.x={"nested":{"note":"config.example"}}；config.y={"enabled":false}',
        'config.x={"note":"config.example"}；config.x={"note":"config.example"}',
    ],
)
def test_multiple_explicit_assignments_cannot_record_or_compile(text):
    plan, bundle, current = context(text)
    assert human.field_catalog(bundle)["fields"]["config"]["status"] == "ambiguous"
    with pytest.raises(human.ClarificationRequired):
        human.selection_schema(bundle)
    with pytest.raises(human.ClarificationRequired):
        composer.record_requirements(bundle, {}, selection(tool_sources.selection_schema(bundle)), plan)
    observations = [{"tool_name": "read_current_draft", "result": {"baseline": None}}]
    trajectory = [
        {
            "call_id": "d" * 32,
            "tool_name": "read_current_draft",
            "arguments": {},
            "result": {"baseline": None},
            "request_seq": 1,
            "result_seq": 2,
        }
    ]
    body = policy.build_input(
        plan,
        observations,
        source_bundle=bundle,
        trajectory=trajectory,
        step=1,
        remaining_tokens=32768,
        remaining_seconds=1800,
        remaining_native_calls=7,
    )
    encoded = json.dumps(policy.validation_schema(body))
    assert '"request_clarification"' in encoded and '"record_requirements"' not in encoded
    with pytest.raises(human.ClarificationRequired):
        composer.compile_proposal(
            bundle,
            {},
            selection(tool_sources.selection_schema(bundle)),
            execution_selection="chat.default",
            tool_selection={"mode": "none"},
            plan_input=plan,
            observations=observations,
            current_scope=current,
        )


@pytest.mark.parametrize("prefix", ["说明“config.example”；", "```config.example```；", "说明“config.note=literal”；"])
def test_external_real_assignment_is_preserved_in_actual_compiler(prefix):
    value = {"enabled": False, "n": 1, "ratio": 1.0, "empty": None, "nested": {"note": "config.inner", "values": [False, 1, 1.0, None]}}
    text = prefix + "config.x=" + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    plan, bundle, current = context(text)
    before = deepcopy(bundle)
    hs = selection(human.selection_schema(bundle))
    ts = selection(tool_sources.selection_schema(bundle))
    record = composer.record_requirements(bundle, hs, ts, plan)
    candidate, proof = composer.compile_proposal(
        bundle,
        hs,
        ts,
        execution_selection="chat.default",
        tool_selection={"mode": "none"},
        plan_input=plan,
        current_scope=current,
        observations=[
            {"tool_name": "read_current_draft", "result": {"baseline": None}},
            {"tool_name": "record_requirements", "result": record},
        ],
    )
    assert candidate.draft.config["x"] == value and type(candidate.draft.config["x"]["ratio"]) is float
    assert candidate.draft.config["tools"] == [] and candidate.draft.system_prompt == "公开助手"
    assert record["human_fields"]["fields"]["config_merge"] == {"x": value}
    assert bundle == before and proof["postprocessing_repair"] is False


@pytest.mark.parametrize(
    "text",
    [
        'config.__proto__={"inner":{"v":1}}',
        'config.x[0]={"inner":{"v":1}}',
        'foo.config.x={"v":1}',
        'config.x={bad:"config.fake"}；config.y={"enabled":false}',
    ],
)
def test_invalid_outer_or_invalid_json_does_not_gain_fallback(text):
    _, bundle, _ = context(text)
    assert human.field_catalog(bundle)["fields"]["config"]["status"] == "malformed"
    with pytest.raises(human.ClarificationRequired):
        human.selection_schema(bundle)


def test_only_choice_source_pin_changes_not_resources_native_or_tool_schema():
    from ai_contract import builder_configuration_roles_v2 as roles
    from runtime.execution import builder_staged_tool_policy_v8 as prior

    assert roles.contract_digest() == "6cd27361e98117ef201236211caf7a6748f4563b6dbb8e9e8b3236ad13ff0866"
    assert policy.choice_contract_digest() == "2fa01e204e07549c87490e5469e54a98cce8ad08ab5c071fe0f03a1777dd8cc5"
    assert prior.choice_contract_digest() == "f8d80effa02ee52c085a6cc2d1143866f54016e45949b68058ed1144d53f8845"
    assert policy.tool_catalog_digest() == "ef94072c092e6cbe4ea261fceb6b36771e94e10ef99a6611a687d6bf331bcd6d"
    assert policy.native_protocol_pins() == {
        "native_protocol": "builder-staged-native-functions-v9",
        "native_template_sha256": "d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4",
        "native_data_encoding": "builder-prompt-shared-json-v1+json-reversible-angle-escapes-v1",
        "native_compiler_digest": "bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696",
    }
    assert policy.builder_model14.manifest()["manifest_digest"] == "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54"
    assert policy.builder_model14.resource_contract_digest() == "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1"
    assert policy.MAX_NATIVE_CALLS == 8
