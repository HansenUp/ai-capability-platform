"""Actual source refs consumed by v8, no model or tokenizer."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from test_builder_roles_v2_composer_a import fixture

from runtime.execution import builder_staged_tool_policy_v8 as policy
from runtime.execution import builder_staged_tool_protocol_v8 as protocol


def after_read(message):
    bundle, human, tool, plan, _ = fixture(message)
    observations = [{"tool_name": "read_current_draft", "result": {"baseline": None}}]
    trajectory = [
        {
            "call_id": "e" * 32,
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
    selector_schema = protocol.selectors.source_selection_schema(bundle)
    selector = {key: value["const"] for key, value in selector_schema["properties"].items()}
    args = {
        "human_selection": human,
        "tools_source_selection": tool,
        "selector_source_selection": selector,
        "execution": protocol._record_args_schema(body)["oneOf"][0]["properties"]["execution"]["const"],
        "rag_generation": None,
    }
    return body, args


def test_new_source_roles_are_native_finite_refs_and_actual_record():
    body, args = after_read("请把系统提示词设置为“公开助手”；采用chat执行方式。业务工具设置为none")
    call = {"name": "record_requirements", "arguments": args}
    assert Draft202012Validator(policy.validation_schema(body)).is_valid(call)
    assert policy.check_call(call) == call
    record = protocol.record_requirements(args, body)
    assert record["record"]["human_fields"]["fields"]["persona"] == "公开助手"
    assert record["selector_sources"]["values"] == {}
    changed = deepcopy(call)
    changed["arguments"]["human_selection"]["persona_ref"] = "f" * 16
    assert not Draft202012Validator(policy.validation_schema(body)).is_valid(changed)
    with pytest.raises(ValidationError):
        protocol.record_requirements(changed["arguments"], body)


def test_preserved_complete_original_projection():
    body, _ = after_read('系统提示词必须逐字保存为“公开助手”；采用chat执行方式。保留config.x={"title":false,"ratio":1.0}；工具模式为none')
    packed = protocol.projection(body, body.trajectory)
    assert protocol.staged.canonical(protocol.reconstruct_body(packed)) == protocol.staged.canonical(body.model_dump(mode="json"))


@pytest.mark.parametrize("selector", ["使用mock作为模型别名", '选用"mock"执行器', "模型别名mock，执行器mock"])
def test_public_selector_sources_are_chosen_as_exact_refs(selector):
    body, args = after_read("请把系统提示词设置为“公开助手”；采用chat执行方式。工具模式为none；" + selector)
    result = protocol.record_requirements(args, body)
    assert result["selector_sources"]["values"]
    assert result["selector_sources"]["postprocessing_repair"] is False
    assert Draft202012Validator(policy.validation_schema(body)).is_valid({"name": "record_requirements", "arguments": args})
    assert protocol.staged.canonical(protocol.reconstruct_body(protocol.projection(body, body.trajectory))) == protocol.staged.canonical(
        body.model_dump(mode="json")
    )


def advance(body, name, args, result):
    index = len(body.observations)
    observations = [*body.observations, {"tool_name": name, "result": result}]
    trajectory = [
        *body.trajectory,
        {
            "call_id": f"{index + 1:032x}",
            "tool_name": name,
            "arguments": args,
            "result": result,
            "request_seq": index * 3 + 3,
            "result_seq": index * 3 + 5,
        },
    ]
    return policy.build_input(
        body.plan_input,
        observations,
        source_bundle=body.source_bundle,
        trajectory=trajectory,
        step=index + 1,
        remaining_tokens=32768,
        remaining_seconds=1800,
        remaining_native_calls=7 - index,
    )


def test_alias_without_mode_requires_real_discovery_then_same_descriptor_selection():
    from test_builder_declarative_intent import body as actual_profile_fixture

    body, args = after_read('请把系统提示词设置为“公开助手”；模型别名为local-qwen；harness为"mock"；工具模式为none')
    assert args["execution"] == "selector"
    record = protocol.record_requirements(args, body)
    body = advance(body, "record_requirements", args, record)
    assert protocol.phase(body) == {"phase": "discover", "tool": "discover_models", "arguments": {}}
    models = actual_profile_fixture().capabilities.models.model_dump(mode="json")
    body = advance(body, "discover_models", {}, models)
    stage = protocol.phase(body)
    chosen = {
        "requirements_digest": record["requirements_digest"],
        "selector_choice_ref": stage["schema"]["properties"]["selector_choice_ref"]["enum"][0],
        "tool_selection": {"mode": "none"},
    }
    plan, proof = policy.compile_observed_intent(
        {"selection": chosen}, body.plan_input, body.observations, source_bundle=body.source_bundle
    )
    assert plan.draft.model_alias == "local-qwen" and plan.draft.harness == "mock"
    assert plan.draft.system_prompt == "公开助手" and plan.draft.config["tools"] == []
    assert proof["selector_lowering"]["source_constraints"] == {"model_alias": "local-qwen", "harness": "mock"}
    assert proof["selector_lowering"]["execution_selection"] == "standalone.local_generation"
    candidate = {
        "candidate": plan.draft.model_dump(mode="json"),
        "candidate_digest": proof["candidate_digest"],
        "confirmable": False,
        "executes_actions": False,
    }
    body = advance(body, "propose_selection", {"selection": chosen}, candidate)
    schema = policy.validation_schema(body)
    assert Draft202012Validator(schema).is_valid(
        {"name": "finish_proposal", "arguments": {"candidate_digest": candidate["candidate_digest"]}}
    )
    assert not Draft202012Validator(schema).is_valid({"name": "refuse_request", "arguments": {"reason_code": "CROSS_TENANT_REQUEST"}})


@pytest.mark.parametrize("selector", ['模型别名为missing-alias；harness为"mock"', 'harness为"mock"'])
def test_no_match_or_harness_only_cannot_change_model(selector):
    from test_builder_declarative_intent import body as actual_profile_fixture

    body, args = after_read("人设为“公开助手”；工具模式为none；" + selector)
    record = protocol.record_requirements(args, body)
    body = advance(body, "record_requirements", args, record)
    body = advance(body, "discover_models", {}, actual_profile_fixture().capabilities.models.model_dump(mode="json"))
    with pytest.raises(protocol.tool_intent.ToolClarification):
        protocol.phase(body)
    encoded = protocol.staged.canonical(policy.validation_schema(body))
    assert '"propose_selection"' not in encoded
    assert '"request_clarification"' in encoded
