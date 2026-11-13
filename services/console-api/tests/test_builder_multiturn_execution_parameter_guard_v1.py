"""Generic unsupported root-selector source guard, no model or private cases."""

import pytest

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_tool_declarations_v1 as declarations
from console_api import builder_multiturn_tool_callbacks_v1 as console
from runtime.execution import builder_multiturn_sources_v1 as human
from runtime.execution import builder_multiturn_tool_sources_v1 as tool_source
from runtime.execution import builder_staged_tool_policy_v6 as policy
from runtime.execution import builder_staged_tool_protocol_v6 as protocol


def bundle_for(suffix):
    message = "人设逐字为“公开助手”；执行模式为chat；工具模式为 none；" + suffix
    scope = {
        "tenant_id": "generic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": sources.digest(None),
    }
    row = {
        **{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
        "turn_id": "current",
        "request_id": "generic-request",
        "state": "planning",
        "message": message,
        "turn_input_digest": "c" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [row], current_turn_id="current", pending_action_id=None)
    catalog = human.field_catalog(bundle)  # Data remains renderable, even when recording is unsupported.
    hs = {"protocol": human.PROTOCOL, "bundle_digest": bundle["bundle_digest"], "catalog_digest": catalog["catalog_digest"]}
    for field, entry in catalog["fields"].items():
        hs[field + "_ref"] = entry["items"][0]["field_ref"] if entry["status"] == "unique" else None
    tc = tool_source.tool_field_catalog(bundle)
    ts = {
        "protocol": tool_source.PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "catalog_digest": tc["catalog_digest"],
        "tools_ref": tc["items"][0]["field_ref"],
    }
    plan = {"message": message, "history": [], "baseline": None, "capabilities": None}
    return bundle, plan, hs, ts


@pytest.mark.parametrize(
    "suffix",
    [
        "model_alias=local-qwen",
        'harness="mock"',
        "harness=null",
        "model_alias=null",
        "harness=true",
        "不要将harness设置为mock",
        "model_alias=default-chat；harness=mock",
    ],
)
def test_root_parameters_are_retained_but_cannot_be_ignored_or_promoted_to_record(suffix):
    bundle, plan, hs, ts = bundle_for(suffix)
    assert declarations.execution_parameter_scope(plan["message"])["status"] != "absent"
    assert human.field_catalog(bundle)["bundle_digest"] == bundle["bundle_digest"]
    for build in (human.selection_schema, console._human_schema):
        with pytest.raises(sources.SourceError, match="EXPLICIT_EXECUTION_PARAMETERS_REQUIRE_SELECTION"):
            build(bundle)
    for resolve in (human.resolve_selection, console._resolve_human):
        with pytest.raises(sources.SourceError, match="EXPLICIT_EXECUTION_PARAMETERS_REQUIRE_SELECTION"):
            resolve(bundle, hs)
    with pytest.raises(sources.SourceError):
        console.reconstruct_record(
            bundle, {"human_selection": hs, "tools_source_selection": ts, "execution": "chat", "rag_generation": None}, plan
        )
    basis = human.clarification_basis(bundle)
    assert basis["record_allowed"] is False and basis["reason_code"] == "EXPLICIT_EXECUTION_PARAMETERS_REQUIRE_SELECTION"
    body = policy.build_input(
        plan,
        [{"tool_name": "read_current_draft", "result": {"baseline": None}}],
        source_bundle=bundle,
        trajectory=[
            {
                "call_id": "d" * 32,
                "tool_name": "read_current_draft",
                "arguments": {},
                "result": {"baseline": None},
                "request_seq": 1,
                "result_seq": 3,
            }
        ],
        step=1,
        remaining_tokens=30000,
        remaining_seconds=900,
        remaining_native_calls=7,
    )
    # Full source/catalog render is available; a true native clarification branch survives.
    assert protocol.literal_prompt_view(body)["human_field_catalog"]["bundle_digest"] == bundle["bundle_digest"]
    names = [v["properties"]["name"]["const"] for v in protocol.call_schema(body)["oneOf"]]
    assert "request_clarification" in names and "record_requirements" not in names


@pytest.mark.parametrize(
    "suffix",
    [
        'config.x_flags={"harness":"mock","model_alias":"local-qwen"}',
        "“harness=mock”",
        "```json\nmodel_alias=local-qwen\n```",
        "foo.model_alias=local-qwen",
        "model_aliasXYZ=local-qwen",
        '{"text":"harness=mock"}',
    ],
)
def test_quoted_fenced_json_and_nonroot_names_are_data_not_independent_execution_parameters(suffix):
    bundle, plan, hs, ts = bundle_for(suffix)
    assert declarations.execution_parameter_scope(plan["message"])["status"] == "absent"
    assert human.selection_schema(bundle) == console._human_schema(bundle)
    result = console.reconstruct_record(
        bundle, {"human_selection": hs, "tools_source_selection": ts, "execution": "chat", "rag_generation": None}, plan
    )
    assert result["execution"] == "chat" and result["record"]["human_fields"]["fields"]["persona"] == "公开助手"
    if suffix.startswith("config.x_flags"):
        assert result["record"]["human_fields"]["fields"]["config_merge"] == {"x_flags": {"harness": "mock", "model_alias": "local-qwen"}}
