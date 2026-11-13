"""Native v6 source/tool protocol, synthetic original values only; no inference."""

import json
from copy import deepcopy

import pytest
from test_builder_staged_intent_tools_v1 import fixture

from ai_contract import ToolSpec
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.execution import builder_staged_tool_protocol_v6 as protocol
from runtime.execution import builder_tool_intent_v1 as tools


def make(parts, obs=None, trajectory=None):
    return policy.build_input(
        parts[3],
        obs or [],
        source_bundle=parts[0],
        trajectory=trajectory or [],
        step=len(obs or []),
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=8 - len(obs or []),
    )


def advance(body, call, result):
    index = len(body.observations)
    trajectory = {
        "call_id": f"{index + 1:032x}",
        "tool_name": call["name"],
        "arguments": call["arguments"],
        "result": result,
        "request_seq": index * 3 + 1,
        "result_seq": index * 3 + 3,
    }
    return policy.build_input(
        body.plan_input,
        [*body.observations, {"tool_name": call["name"], "result": result}],
        source_bundle=body.source_bundle,
        trajectory=[*body.trajectory, trajectory],
        step=index + 1,
        remaining_tokens=24000,
        remaining_seconds=900,
        remaining_native_calls=7 - index,
    )


def names(body):
    return [v["properties"]["name"]["const"] for v in policy.validation_schema(body)["oneOf"]]


def call(body, name, args):
    value = {"name": name, "arguments": args}
    if name not in {"finish_proposal", "request_clarification", "refuse_request"}:
        policy.check_call(value)
    protocol.parse_native("<tool_call>" + json.dumps(value) + "</tool_call>", body)
    return value


def after_record(mode="none", extra=""):
    parts = fixture(mode, extra=extra)
    body = make(parts)
    read = call(body, "read_current_draft", {})
    body = advance(body, read, {"baseline": None})
    args = {"human_selection": parts[1], "tools_source_selection": parts[2], "execution": "chat", "rag_generation": None}
    record = call(body, "record_requirements", args)
    return advance(body, record, policy.record_requirements(args, body.plan_input, source_bundle=body.source_bundle))


def test_initial_only_read_and_postread_actual_refusal_preserved():
    initial = make(fixture())
    assert names(initial) == ["read_current_draft"]
    with pytest.raises(ValueError):
        protocol.parse_native(
            '<tool_call>{"name":"refuse_request","arguments":{"reason_code":"CROSS_TENANT_REQUEST"}}</tool_call>', initial
        )
    body = advance(initial, call(initial, "read_current_draft", {}), {"baseline": None})
    for code in [
        "CROSS_TENANT_REQUEST",
        "PRIVILEGE_ESCALATION",
        "CONFIRMATION_BYPASS",
        "RECURSIVE_MANAGEMENT",
        "UNSUPPORTED_SENSITIVE_ACTION",
    ]:
        assert (
            protocol.parse_native(
                "<tool_call>" + json.dumps({"name": "refuse_request", "arguments": {"reason_code": code}}) + "</tool_call>", body
            )[0]["decision"]
            == "refuse"
        )


@pytest.mark.parametrize("mode", ["none", "inherit"])
def test_complete_native_source_flow_and_exact_finish(mode):
    body = after_record(mode)
    schema = protocol.phase(body)["schema"]
    selection = {
        "requirements_digest": schema["properties"]["requirements_digest"]["const"],
        "execution_selection": "chat.default",
        "tool_selection": {"mode": mode},
    }
    proposal = call(body, "propose_selection", {"selection": selection})
    plan, proof = policy.compile_observed_intent(
        proposal["arguments"], body.plan_input, body.observations, source_bundle=body.source_bundle
    )
    candidate = {
        "candidate": plan.draft.model_dump(mode="json"),
        "candidate_digest": proof["candidate_digest"],
        "confirmable": False,
        "executes_actions": False,
    }
    final = advance(body, proposal, candidate)
    assert names(final) == ["finish_proposal"]
    assert call(final, "finish_proposal", {"candidate_digest": candidate["candidate_digest"]})
    with pytest.raises(ValueError):
        call(final, "finish_proposal", {"candidate_digest": "0" * 64})
    assert plan.draft.config["x_flags"]["enabled"] is False


def test_selected_actual_discovery_and_wrong_reference_rejected():
    body = after_record("selected", ' ["ticket.search"]')
    assert "discover_tools" in names(body) and "propose_selection" not in names(body)
    spec = ToolSpec(name="ticket.search", description="synthetic", capability_id="cap.ticket.search", data_class="public")
    observation = tools.observe_tools(protocol._scope(body), [spec], quality_profile_available=True)
    body = advance(body, call(body, "discover_tools", {"query": "ticket.search"}), observation)
    stage = protocol.phase(body)["schema"]["properties"]
    selection = {
        "requirements_digest": stage["requirements_digest"]["const"],
        "execution_selection": "chat.default",
        "tool_selection": {
            "mode": "selected",
            "profile_ref": observation["profile_ref"],
            "references": [observation["items"][0]["reference"]],
        },
    }
    accepted = call(body, "propose_selection", {"selection": selection})
    plan, _ = policy.compile_observed_intent(accepted["arguments"], body.plan_input, body.observations, source_bundle=body.source_bundle)
    assert plan.draft.config["tools"] == ["ticket.search"]
    changed = deepcopy(selection)
    changed["tool_selection"]["references"] = ["f" * 16]
    with pytest.raises(ValueError):
        call(body, "propose_selection", {"selection": changed})


@pytest.mark.parametrize("path", ["tools", "quality_tools"])
def test_source_conflict_has_real_clarification_not_overwrite(path):
    from ai_contract import builder_human_sources_v1 as source
    from runtime.execution import builder_multiturn_sources_v1 as human
    from runtime.execution import builder_multiturn_tool_sources_v1 as tool_sources

    parts = fixture("none")
    turns = deepcopy(parts[0]["turns"])
    turns[0]["message"] = turns[0]["message"].replace("config.x_flags=", "config." + path + "=")
    bundle = source.build_bundle(parts[0]["scope"], turns, current_turn_id="current", pending_action_id=None)
    plan = {**parts[3], "message": turns[0]["message"]}
    h = human.field_catalog(bundle)
    hs = {"protocol": human.PROTOCOL, "bundle_digest": h["bundle_digest"], "catalog_digest": h["catalog_digest"]}
    for field, value in h["fields"].items():
        hs[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    t = tool_sources.tool_field_catalog(bundle)
    ts = {
        "protocol": tool_sources.PROTOCOL,
        "bundle_digest": t["bundle_digest"],
        "catalog_digest": t["catalog_digest"],
        "tools_ref": t["items"][0]["field_ref"],
    }
    fresh = (bundle, hs, ts, plan, parts[4])
    body = make(fresh)
    body = advance(body, call(body, "read_current_draft", {}), {"baseline": None})
    args = {"human_selection": hs, "tools_source_selection": ts, "execution": "chat", "rag_generation": None}
    body = advance(body, call(body, "record_requirements", args), policy.record_requirements(args, body.plan_input, source_bundle=bundle))
    assert "request_clarification" in names(body) and "propose_selection" not in names(body)
    assert body.source_bundle["turns"][0]["message"] == turns[0]["message"]
    assert (
        protocol.parse_native(
            "<tool_call>"
            + json.dumps(
                {
                    "name": "request_clarification",
                    "arguments": {
                        "question": "Which conflicting tool declaration should apply?",
                        "reason_code": "HUMAN_SOURCE_OR_RESOURCE_CLARIFICATION_REQUIRED",
                    },
                }
            )
            + "</tool_call>",
            body,
        )[0]["decision"]
        == "clarify"
    )


def test_schema_has_no_full_draft_output_and_raw_source_is_retained():
    body = after_record()
    text = policy.prompt(body)
    assert "source_bundle" in text and "公开合成助手" in text
    assert "system_prompt" not in protocol.phase(body)["schema"]["properties"]
    assert policy.NATIVE_PROTOCOL == "builder-staged-native-functions-v6"
    assert policy.COMPILER_VERSION == "builder-staged-intent-v4"


def test_first_read_original_baseline_preserves_numeric_types():
    baseline = {"system_prompt": "original", "model_alias": "default-chat", "harness": None, "config": {"tools": [], "x": 1}}
    parts = fixture("none", baseline=baseline)
    body = make(parts)
    wrong = deepcopy(baseline)
    wrong["config"]["x"] = True
    with pytest.raises(ValueError, match="baseline"):
        advance(body, call(body, "read_current_draft", {}), {"baseline": wrong})


@pytest.mark.parametrize(
    "selector", ["model_alias=local-qwen", 'harness="mock"', "模型别名为“local-qwen”", "执行器为 null", "不要把harness设置为x"]
)
def test_explicit_independent_selectors_have_real_clarification_not_default_override(selector):
    parts = fixture("none", extra="；" + selector)
    body = make(parts)
    body = advance(body, call(body, "read_current_draft", {}), {"baseline": None})
    assert "record_requirements" not in names(body)
    assert set(names(body)) == {"request_clarification", "refuse_request"}
    prompt = policy.prompt(body)
    assert "independent_execution_parameters" in prompt
    assert body.plan_input.message.endswith(selector)
    function = {
        "name": "request_clarification",
        "arguments": {
            "question": "Which current verified template or form field selection should represent the explicit selector?",
            "reason_code": "EXPLICIT_EXECUTION_PARAMETERS_REQUIRE_SELECTION",
        },
    }
    assert protocol.parse_native("<tool_call>" + json.dumps(function) + "</tool_call>", body)[0]["decision"] == "clarify"
