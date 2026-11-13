"""V7 projection round-trip and native schema equivalence, no inference."""

import importlib.util
import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

from runtime.execution import builder_staged_tool_policy_v6 as old
from runtime.execution import builder_staged_tool_policy_v7 as policy
from runtime.execution import builder_staged_tool_protocol_v7 as protocol


def states():
    path = Path("docs/evidence/core-mainline-8h-20261109/tools-intent-a/native-v7/prepare_generic_wholepath_a.py")
    spec = importlib.util.spec_from_file_location("public_generic_v7_budget", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build()


def test_all_five_complete_dynamic_states_roundtrip_and_full_values_survive():
    for name, body in states():
        packed = protocol.projection(body, body.trajectory)
        assert protocol.staged.canonical(protocol.reconstruct_body(packed)) == protocol.staged.canonical(body.model_dump(mode="json")), name
        decoded = protocol.sharing.unpack(packed)
        assert decoded["frame"]["source_bundle"] == body.source_bundle
        assert decoded["frame"]["request"]["history"] == body.plan_input.model_dump(mode="json")["history"]
        if name == "after-candidate":
            actual = decoded["history"][-1]["result"]["candidate"]
            assert actual["config"]["x_alpha"]["enabled"] is False
            assert type(actual["config"]["x_alpha"]["ratio"]) is float
            assert actual["config"]["x_alpha"]["default"]["values"] == [False, 1, 1.0, None, "公开文字"]
    assert policy.builder_model14.manifest()["parameters"]["context_tokens"] == 6144


def test_record_leaf_definitions_share_without_relaxing_acceptance():
    body = states()[1][1]
    props = protocol._record_args_schema(body)
    assert set(props["$defs"]) == {"HumanSelection", "ToolSourceSelection"}
    assert all(branch["properties"]["human_selection"] == {"$ref": "#/$defs/HumanSelection"} for branch in props["oneOf"])
    # Before record no protocol-specific result exists, so both full schemas
    # evaluate the same exact raw output call over the same complete input.
    prior = old.build_input(
        body.plan_input,
        body.observations,
        source_bundle=body.source_bundle,
        trajectory=body.trajectory,
        step=body.step,
        remaining_tokens=body.remaining_tokens,
        remaining_seconds=body.remaining_seconds,
        remaining_native_calls=body.remaining_native_calls,
    )
    hs = protocol.human.field_catalog(body.source_bundle)
    human = {"protocol": protocol.human.PROTOCOL, "bundle_digest": hs["bundle_digest"], "catalog_digest": hs["catalog_digest"]}
    for field, value in hs["fields"].items():
        human[field + "_ref"] = value["items"][0]["field_ref"] if value["status"] == "unique" else None
    ts = protocol.human_tools.tool_field_catalog(body.source_bundle)
    tool = {
        "protocol": protocol.human_tools.PROTOCOL,
        "bundle_digest": ts["bundle_digest"],
        "catalog_digest": ts["catalog_digest"],
        "tools_ref": ts["items"][0]["field_ref"],
    }
    call = {
        "name": "record_requirements",
        "arguments": {"human_selection": human, "tools_source_selection": tool, "execution": "chat", "rag_generation": None},
    }
    changed = deepcopy(call)
    changed["arguments"]["rag_generation"] = "structured_v2"
    wrong = deepcopy(call)
    wrong["arguments"]["human_selection"]["persona_ref"] = "f" * 16
    extra = deepcopy(call)
    extra["arguments"]["invented"] = True
    for value in [call, changed, wrong, extra]:
        a = Draft202012Validator(old.validation_schema(prior)).is_valid(value)
        b = Draft202012Validator(policy.validation_schema(body)).is_valid(value)
        assert a == b
    assert Draft202012Validator(policy.validation_schema(body)).is_valid(call)


def test_literal_projection_preserves_readable_source_values_and_paths():
    body = states()[1][1]
    view = protocol.literal_prompt_view(body)["literal_choices"]
    assert view["persona"]["choices"][0]["text"]
    assert view["config"]["choices"][0]["path"] == ["x_alpha"]
    assert json.loads(view["config"]["choices"][0]["text"])["enabled"] is False
    assert view["tools"]["choices"][0]["request"]["names"] == ["ticket.search", "ticket.get"]
