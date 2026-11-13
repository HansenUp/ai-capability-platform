"""Independent explicit-role wrapper checks. Public synthetic only, native0."""

import json
from copy import deepcopy
from itertools import permutations

import pytest
from test_builder_semantic_extract_v7_independent_c import case
from test_builder_semantic_extract_v8_independent_c import compact

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v8 as prior
from ai_contract import builder_semantic_extract_v9 as subject


def fixture(update=False):
    bundle, baseline, context, old = case(update)
    wire = compact(old)
    wire["protocol"] = subject.PROTOCOL
    return bundle, baseline, context, wire


def test_prior_v8_contract_frozen():
    assert prior.contract_digest() == "21bb6938130f8f8ba046cb572b0523c7e7ffee07949960d507c2e6f351c72d8d"


@pytest.mark.parametrize("update", [False, True])
def test_protocol_only_mapping_never_approves_semantic_role(update):
    bundle, baseline, context, wire = fixture(update)
    original = deepcopy(wire)
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
    derived = {**deepcopy(wire), "protocol": prior.PROTOCOL}
    expected = prior.bind_untrusted_extraction(bundle, derived, baseline=baseline, context=context)
    assert wire == original
    assert result["original_wire"] == original
    assert result["derived_v8_wire"] == derived
    assert result["derived_wire_is_model_output"] is False
    assert result["derived_v8_is_model_output"] is False
    assert result["role_policy"] == "configuration-request-is-unverified-role-claim-v1"
    assert result["contract_revision"] == 2
    assert result["object_key_policy"] == "canonical-json-object-keys-before-expansion-v1"
    assert result["derived_v8_wire_digest"] == sources.digest(derived)
    assert result["source_wire_digest"] == sources.digest(original)
    assert result["candidate_preview"] == expected["candidate_preview"]
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False
    for record in result["revision_evidence"]:
        assert record["semantic_truth_verified"] is False
        assert record["authorizes_actions"] is False


@pytest.mark.parametrize("field", ["system_prompt", "model_alias", "harness", "config"])
@pytest.mark.parametrize("role", ["unresolved", "example_data", "authorization", None, {}, []])
def test_extract_roles_remain_explicit_strict_and_never_repaired(field, role):
    bundle, baseline, context, wire = fixture()
    wire["edits"][field]["r"] = role
    original = deepcopy(wire)
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
    assert wire == original


@pytest.mark.parametrize("role", ["unresolved", "example_data"])
def test_actual_ambiguous_role_can_clarify_without_candidate(role):
    bundle, baseline, context, wire = fixture()
    wire["edits"]["system_prompt"]["r"] = role
    wire.update(
        decision="clarify", question="Is the quoted sentence configuration or illustrative data?", clarification_reason="ambiguous_role"
    )
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
    assert result["candidate_preview"] is None
    assert result["question"] == wire["question"]
    assert result["saveable"] is result["confirmable"] is result["authorizes_actions"] is False
    assert result["original_wire"]["edits"]["system_prompt"]["r"] == role


@pytest.mark.parametrize("mutation", ["wrong_protocol", "missing_role", "wrong_resource", "wrong_source", "extra_root", "drop_field"])
def test_wrapper_does_not_weaken_existing_source_contract(mutation):
    bundle, baseline, context, wire = fixture()
    if mutation == "wrong_protocol":
        wire["protocol"] = prior.PROTOCOL
    elif mutation == "missing_role":
        del wire["edits"]["config"]["r"]
    elif mutation == "wrong_resource":
        wire["resource_ref"] = "f" * 64
    elif mutation == "wrong_source":
        wire["edits"]["system_prompt"]["h"] = "invented"
    elif mutation == "extra_root":
        wire["approved"] = True
    elif mutation == "drop_field":
        del wire["edits"]["config"]
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)


@pytest.mark.parametrize("order", list(permutations(("system_prompt", "model_alias", "harness", "config"))))
def test_json_object_order_and_db_roundtrip_are_not_semantic_changes(order):
    bundle, baseline, context, wire = fixture()
    canonical_wire = json.loads(json.dumps(wire, sort_keys=True))
    permuted = deepcopy(wire)
    permuted["edits"] = {field: permuted["edits"][field] for field in order}
    original_order = list(permuted["edits"])
    first = subject.bind_untrusted_extraction(bundle, permuted, baseline=baseline, context=context)
    second = subject.bind_untrusted_extraction(bundle, canonical_wire, baseline=baseline, context=context)
    assert list(permuted["edits"]) == original_order
    assert list(first["original_wire"]["edits"]) == original_order
    for key in (
        "derived_v8_wire",
        "derived_v7_wire",
        "revision_evidence",
        "candidate_preview",
        "source_wire_digest",
        "derived_v8_wire_digest",
        "derived_v7_wire_digest",
    ):
        assert first[key] == second[key], key
    assert list(first["derived_v8_wire"]["edits"]) == sorted(wire["edits"])
    assert first["saveable"] is first["confirmable"] is first["authorizes_actions"] is False
