"""Same public matrix values, V8's genuinely supported selector-source API.

This complements, rather than falsifies, the old V6 unsupported-slot assertions.
It does not supply actual authorized model descriptors or claim full compilation.
"""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from ai_contract import builder_human_sources_v1 as humans
from ai_contract import builder_model_selector_sources_v1 as selectors
from runtime.execution import builder_staged_tool_policy_v8 as policy

PATH = Path(__file__).parent / "fixtures/builder_public_semantic_matrix_c.json"
assert hashlib.sha256(PATH.read_bytes()).hexdigest() == "95d097e0a94da4391bd93b3db9fbf5e5bcf42f65471a2649f0e44063c12a02a0"
CASES = [row for row in json.loads(PATH.read_bytes())["source_checks"] if row["field"] == "selector"]


def bundle(message):
    scope = {
        "tenant_id": "public-synthetic",
        "user_id": "alice",
        "session_id": "a" * 64,
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 0,
        "baseline_digest": humans.digest(None),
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
    return humans.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)


def choose(schema):
    return {key: value["const"] for key, value in schema["properties"].items()}


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_same_original_values_resolve_through_real_v8_source_refs_not_a_false_unsupported_adapter(case):
    message = case["message"]
    declaration = selectors.selector_declarations(message)
    assert declaration["status"] == "unique"
    actual = {v["field"]: v["value"] for v in declaration["items"]}
    expected = (
        {"model_alias": "mock", "harness": "mock"} if case["expected"] is None else {case["expected"]["field"]: case["expected"]["value"]}
    )
    assert humans.canonical(actual) == humans.canonical(expected)
    for item in declaration["items"]:
        for name in ("declaration_span", "value_span"):
            span = item[name]
            assert message[span["start"] : span["end"]] == span["text"]
    original = bundle(message)
    selection = choose(selectors.source_selection_schema(original))
    resolved = selectors.resolve_sources(original, selection)
    assert humans.canonical(resolved["values"]) == humans.canonical(expected)
    assert resolved["selection_is_authorization"] is False and resolved["postprocessing_repair"] is False
    wrong = deepcopy(selection)
    key = "model_alias_ref" if "model_alias" in actual else "harness_ref"
    wrong[key] = "f" * 16
    with pytest.raises(selectors.SelectorError):
        selectors.resolve_sources(original, wrong)

    # Actual V8 record consumer, not its old unsupported helper function.
    human = policy.protocol.human
    tool_sources = policy.protocol.human_tools
    field_schema = human.selection_schema(original)
    field_selection = {key: value["const"] if "const" in value else value["enum"][0] for key, value in field_schema["properties"].items()}
    tool_selection = {
        key: value["const"] if "const" in value else value["enum"][0]
        for key, value in tool_sources.selection_schema(original)["properties"].items()
    }
    plan = {"message": message, "history": [], "baseline": None, "capabilities": None}
    record = policy.record_requirements(
        {
            "human_selection": field_selection,
            "tools_source_selection": tool_selection,
            "selector_source_selection": selection,
            "execution": "selector",
            "rag_generation": None,
        },
        plan,
        source_bundle=original,
    )
    assert humans.canonical(record["selector_sources"]["values"]) == humans.canonical(expected)
