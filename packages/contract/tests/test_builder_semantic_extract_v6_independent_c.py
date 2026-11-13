"""Independent v6 quote-lowering checks; never changes owner02 or blind cases."""

from copy import deepcopy

import pytest
from test_builder_semantic_extract_v5_independent_c import example

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v5 as v5
from ai_contract import builder_semantic_extract_v6 as subject


def case(update=False):
    bundle, baseline, wire = example(update)
    wire["protocol"] = subject.PROTOCOL
    catalog = {r["source_ref"]: r for r in sources.source_catalog(bundle)["items"]}
    for item in wire["fields"]:
        loc = item["source"]
        item["source"] = {"ref": loc["ref"], "quote": catalog[loc["ref"]]["message"][loc["start"] : loc["end"]], "pointer": loc["pointer"]}
    if not update:
        # Keep the positive source unambiguous. A repeated JSON null is
        # independently rejected below, never silently disambiguated.
        old_quote = wire["fields"][3]["source"]["quote"]
        new_quote = old_quote.replace('"nullable":null', '"empty":0')
        row = deepcopy(bundle["turns"][0])
        row["message"] = row["message"].replace(old_quote, new_quote)
        row["turn_input_digest"] = sources.digest(row["message"])
        bundle = sources.build_bundle(bundle["scope"], [row], current_turn_id=row["turn_id"], pending_action_id=None)
        ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
        wire["fields"][3]["source"]["quote"] = new_quote
        for item in wire["fields"]:
            item["source"]["ref"] = ref
    return bundle, baseline, wire


def test_v6_uses_exact_quote_and_marks_spans_as_server_derived():
    bundle, baseline, wire = case()
    original = deepcopy((bundle, wire))
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
    assert (bundle, wire) == original
    assert result["original_wire"] == wire
    assert result["derived_v5_wire"]["protocol"] == v5.PROTOCOL
    assert result["span_origin"] == "server_exact_unique_original_quote"
    assert result["derived_spans_are_model_output"] is result["postprocessing_repair"] is False
    assert result["authorizes_actions"] is result["confirmable"] is result["saveable"] is False
    assert result["candidate_preview"]["system_prompt"] == "🧭原样保留空白\n新版"
    assert result["candidate_preview"]["harness"] is None
    for item in result["derived_v5_wire"]["fields"]:
        message = bundle["turns"][0]["message"]
        assert message[item["source"]["start"] : item["source"]["end"]] == next(
            f["source"]["quote"] for f in wire["fields"] if f["field"] == item["field"]
        )


def test_update_explicit_retention_preserves_typed_baseline_and_supersedes():
    bundle, baseline, wire = case(True)
    for item in wire["fields"][1:]:
        item["mode"] = "keep"
        item["source"].update(quote="其余字段保留。", pointer=None)
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
    for field in ("model_alias", "harness", "config"):
        assert result["candidate_preview"][field] == baseline[field]
    assert all(r["supersedes"] == subject.baseline_refs(bundle, baseline)[r["field"]] for r in result["revision_evidence"])


@pytest.mark.parametrize(
    "mutation",
    [
        "rewritten",
        "trimmed",
        "double_escaped",
        "missing_ref",
        "extra_offsets",
        "empty_quote",
        "null_config_pointer",
        "wrong_pointer",
        "string_fields",
        "old_protocol",
        "duplicate_field",
        "missing_field",
        "invented_value",
    ],
)
def test_invalid_quote_or_shape_never_repaired_or_downgraded(mutation):
    bundle, baseline, wire = case()
    item = wire["fields"][0]
    if mutation == "rewritten":
        item["source"]["quote"] = "not-original"
    elif mutation == "trimmed":
        item["source"]["quote"] = " " + item["source"]["quote"]
    elif mutation == "double_escaped":
        wire["fields"][3]["source"]["quote"] = wire["fields"][3]["source"]["quote"].replace('"', '\\"')
    elif mutation == "missing_ref":
        item["source"]["ref"] = "f" * 16
    elif mutation == "extra_offsets":
        item["source"].update(start=0, end=5)
    elif mutation == "empty_quote":
        item["source"]["quote"] = ""
    elif mutation == "null_config_pointer":
        wire["fields"][3]["source"]["pointer"] = None
    elif mutation == "wrong_pointer":
        wire["fields"][3]["source"]["pointer"] = "/absent"
    elif mutation == "string_fields":
        wire["fields"] = "[]"
    elif mutation == "old_protocol":
        wire["protocol"] = v5.PROTOCOL
    elif mutation == "duplicate_field":
        wire["fields"][1] = deepcopy(item)
    elif mutation == "missing_field":
        wire["fields"].pop()
    else:
        item["value"] = "repair"
    with pytest.raises((binding.ExtractionError, sources.SourceError)):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)


def test_duplicate_original_quote_is_ambiguous_not_first_match():
    bundle, baseline, wire = case()
    row = deepcopy(bundle["turns"][0])
    row["message"] += "\n" + wire["fields"][0]["source"]["quote"]
    row["turn_input_digest"] = sources.digest(row["message"])
    bundle = sources.build_bundle(bundle["scope"], [row], current_turn_id=row["turn_id"], pending_action_id=None)
    ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
    for item in wire["fields"]:
        item["source"]["ref"] = ref
    with pytest.raises(binding.ExtractionError, match="Unique exact"):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)


def test_native_output_has_no_offsets_and_v5_failed_contract_is_unchanged():
    source_schema = subject.native_function()["parameters"]["properties"]["fields"]["items"]["properties"]["source"]
    assert set(source_schema["properties"]) == {"ref", "quote", "pointer"}
    assert "never output offsets" in subject.extraction_instructions()
    assert v5.contract_digest() == "2621758a997a6c3c93a518c67621c1c9f8ba9415a66aa57ae5ab4dca42add064"
    bundle, baseline, wire = case()
    assert "offset_unit" not in subject.planning_source(bundle, baseline=baseline)
    with pytest.raises(binding.ExtractionError):
        v5.bind_untrusted_extraction(bundle, wire, baseline=baseline)


def test_repeated_null_in_harness_and_config_requires_explicit_disambiguation():
    bundle, baseline, wire = example()
    wire["protocol"] = subject.PROTOCOL
    message = bundle["turns"][0]["message"]
    for item in wire["fields"]:
        loc = item["source"]
        item["source"] = {"ref": loc["ref"], "quote": message[loc["start"] : loc["end"]], "pointer": loc["pointer"]}
    with pytest.raises(binding.ExtractionError, match="Unique exact"):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
