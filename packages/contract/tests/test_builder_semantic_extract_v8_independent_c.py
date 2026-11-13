"""Independent compact transport checks. Public synthetic sources; native0."""

import json
from copy import deepcopy

import pytest
from test_builder_semantic_extract_v7_independent_c import case

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v7 as prior
from ai_contract import builder_semantic_extract_v8 as subject


def compact(wire):
    refs = {f["resource_ref"] for f in wire["fields"] if f["resource_ref"] is not None}
    assert len(refs) <= 1
    return {
        **{k: v for k, v in wire.items() if k != "fields"},
        "protocol": subject.PROTOCOL,
        "resource_ref": next(iter(refs), None),
        "edits": {
            f["field"]: {
                "m": f["mode"],
                "q": f["source"]["quote"],
                "p": f["source"]["pointer"],
                "s": f["supersedes"],
                "r": f["role_scope"],
                "h": f["source"]["ref"],
            }
            for f in wire["fields"]
        },
    }


@pytest.mark.parametrize("update", [False, True])
def test_explicit_transport_roundtrip_and_original_preserved(update):
    bundle, baseline, context, old = case(update)
    wire = compact(old)
    snapshot = deepcopy((bundle, context, wire))
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
    assert subject.expand_wire(wire) == old
    assert (bundle, context, wire) == snapshot
    assert result["original_wire"] == wire
    assert result["derived_v7_wire"] == old
    assert result["derived_wire_is_model_output"] is False
    assert result["source_wire_digest"] == sources.digest(wire)
    assert result["derived_v7_wire_digest"] == sources.digest(old)
    assert (
        result["candidate_preview"] == prior.bind_untrusted_extraction(bundle, old, baseline=baseline, context=context)["candidate_preview"]
    )


@pytest.mark.parametrize("key", ["m", "q", "p", "s", "r", "h"])
@pytest.mark.parametrize("value", [None, 42, {}, []])
def test_invalid_edit_types_rejected(key, value):
    bundle, baseline, context, old = case()
    wire = compact(old)
    wire["edits"]["system_prompt"][key] = value
    # Null pointer and supersedes are legitimate, all other invalid types reject.
    if value is None and key in {"p", "s"}:
        return
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)


@pytest.mark.parametrize(
    "mutation",
    ["string", "list", "unknown", "missing", "extra_item", "root_source", "wrong_resource", "wrong_human", "bad_role", "bad_mode"],
)
def test_malformed_compact_and_forged_sources_rejected(mutation):
    bundle, baseline, context, old = case()
    wire = compact(old)
    if mutation == "string":
        wire["edits"] = json.dumps(wire["edits"])
    elif mutation == "list":
        wire["edits"] = list(wire["edits"].values())
    elif mutation == "unknown":
        wire["edits"]["other"] = wire["edits"]["config"]
    elif mutation == "missing":
        del wire["edits"]["system_prompt"]["h"]
    elif mutation == "extra_item":
        wire["edits"]["system_prompt"]["extra"] = True
    elif mutation == "root_source":
        wire["source_ref"] = "invented"
    elif mutation == "wrong_resource":
        wire["resource_ref"] = "f" * 64
    elif mutation == "wrong_human":
        wire["edits"]["system_prompt"]["h"] = "invented"
    elif mutation == "bad_role":
        wire["edits"]["system_prompt"]["r"] = "authorization"
    elif mutation == "bad_mode":
        wire["edits"]["system_prompt"]["m"] = "inherit"
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)


def test_no_resource_cannot_smuggle_global_profile_and_no_omission_inheritance():
    bundle, baseline, context, old = case(True)
    wire = compact(old)
    wire["resource_ref"] = "f" * 64
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
    wire["resource_ref"] = None
    del wire["edits"]["config"]
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)


@pytest.mark.parametrize("key", ["operation", "decision", "question", "clarification_reason", "resource_ref"])
@pytest.mark.parametrize("value", [{}, []])
def test_unhashable_root_types_controlled_rejection(key, value):
    bundle, baseline, context, old = case()
    wire = compact(old)
    wire[key] = value
    with pytest.raises(ValueError):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline, context=context)
