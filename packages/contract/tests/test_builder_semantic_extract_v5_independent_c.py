"""Independent v5 engineering counterexamples; no blind scenario or model calls."""

import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v3 as v3
from ai_contract import builder_semantic_extract_v4 as v4
from ai_contract import builder_semantic_extract_v5 as subject


def example(update=False):
    baseline = (
        {
            "system_prompt": "old",
            "model_alias": "engineering-local",
            "harness": None,
            "config": {"extensions": {"enabled": False, "nullable": None, "items": [1, "二"]}},
        }
        if update
        else None
    )
    parts = {
        "system_prompt": "🧭原样保留空白\n新版",
        "model_alias": "engineering-local",
        "harness": "null",
        "config": '{"extensions":{"enabled":false,"nullable":null,"items":[1,"二"]}}',
    }
    message = "配置仅工程合同，不调用模型。\n" + "\n".join(f"{key}={value}" for key, value in parts.items()) + "\n其余字段保留。"
    scope = {
        "tenant_id": "engineering",
        "user_id": "reviewer",
        "session_id": "owned",
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "agent_revision": 3 if update else 0,
        "baseline_digest": sources.digest(baseline),
    }
    row = {
        "turn_id": "turn-current",
        "request_id": "request-current",
        "tenant_id": "engineering",
        "user_id": "reviewer",
        "session_id": "owned",
        "agent_id": "target",
        "version": "1",
        "session_revision": 1,
        "state": "planning",
        "message": message,
        "turn_input_digest": "a" * 64,
        "assistant_result": None,
    }
    bundle = sources.build_bundle(scope, [row], current_turn_id=row["turn_id"], pending_action_id=None)
    ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
    refs = subject.baseline_refs(bundle, baseline)
    fields = []
    for field, value in parts.items():
        start = message.index(value, message.index(field + "="))
        fields.append(
            {
                "field": field,
                "mode": "set",
                "source": {
                    "ref": ref,
                    "start": start,
                    "end": start + len(value),
                    "pointer": "" if field in {"harness", "config"} else None,
                },
                "supersedes": refs.get(field),
                "role_scope": "configuration_value",
            }
        )
    wire = {
        "protocol": subject.PROTOCOL,
        "operation": "update" if update else "create",
        "decision": "extract",
        "question": None,
        "clarification_reason": None,
        "fields": fields,
    }
    return bundle, baseline, wire


def test_exact_codepoints_types_and_no_mutation_no_authority():
    bundle, baseline, wire = example()
    old = deepcopy((bundle, wire))
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
    assert (bundle, wire) == old
    draft = result["candidate_preview"]
    assert draft["system_prompt"] == "🧭原样保留空白\n新版" and draft["harness"] is None
    assert draft["config"]["extensions"] == {"enabled": False, "nullable": None, "items": [1, "二"]}
    assert result["saveable"] is result["authorizes_actions"] is result["semantic_truth_verified"] is False


def test_explicit_keep_uses_typed_baseline_not_source_instruction_value():
    bundle, baseline, wire = example(True)
    row = sources.source_catalog(bundle)["items"][0]
    for item in wire["fields"][1:]:
        start = row["message"].index("其余字段保留。")
        item.update(mode="keep", source={"ref": row["source_ref"], "start": start, "end": start + len("其余字段保留。"), "pointer": None})
    result = subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
    for key in ("model_alias", "harness", "config"):
        assert result["candidate_preview"][key] == baseline[key]
    assert result["revision_evidence"][1]["change_kind"] == "keep"


@pytest.mark.parametrize(
    "change",
    [
        "operation",
        "foreign_ref",
        "boolean_offset",
        "negative_offset",
        "past_end",
        "empty_span",
        "utf16_end",
        "supersedes",
        "missing",
        "duplicate",
        "extra_item",
        "extra_root",
        "unresolved",
        "example",
        "literal_pointer",
        "config_pointer",
        "string_fields",
        "create_keep",
    ],
)
def test_reject_changed_source_and_missing_or_forged_evidence(change):
    bundle, baseline, wire = example()
    item = wire["fields"][0]
    if change == "operation":
        wire["operation"] = "update"
    elif change == "foreign_ref":
        item["source"]["ref"] = "f" * 16
    elif change == "boolean_offset":
        item["source"]["start"] = True
    elif change == "negative_offset":
        item["source"]["start"] = -1
    elif change == "past_end":
        item["source"]["end"] = 99999
    elif change == "empty_span":
        item["source"]["end"] = item["source"]["start"]
    elif change == "utf16_end":
        # UTF16 shifted boundary must not be accepted as a valid literal value.
        # A different in-bounds literal remains an unverified semantic claim,
        # so use out-of-bounds UTF16 source coordinates for this structural check.
        item["source"]["end"] = len(bundle["turns"][0]["message"].encode("utf-16-le")) // 2
    elif change == "supersedes":
        item["supersedes"] = "forged"
    elif change == "missing":
        wire["fields"].pop()
    elif change == "duplicate":
        wire["fields"][1] = deepcopy(item)
    elif change == "extra_item":
        item["value"] = "repair"
    elif change == "extra_root":
        wire["confirm"] = True
    elif change == "unresolved":
        item["role_scope"] = "unresolved"
    elif change == "example":
        item["role_scope"] = "example_data"
    elif change == "literal_pointer":
        item["source"]["pointer"] = ""
    elif change == "config_pointer":
        wire["fields"][3]["source"]["pointer"] = "/missing"
    elif change == "string_fields":
        wire["fields"] = "[]"
    else:
        item["mode"] = "keep"
    with pytest.raises((binding.ExtractionError, sources.SourceError)):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)


@pytest.mark.parametrize("change", ["baseline_value", "baseline_partial", "baseline_scope", "wrong_field_ref", "omitted_keep"])
def test_update_requires_full_current_baseline_and_per_field_supersedes(change):
    bundle, baseline, wire = example(True)
    if change == "baseline_value":
        baseline["system_prompt"] = "stale"
    elif change == "baseline_partial":
        baseline.pop("harness")
    elif change == "baseline_scope":
        # Baseline refs include revision, even when typed values do not change.
        bundle["scope"]["agent_revision"] += 1
        bundle["bundle_digest"] = sources.digest({k: v for k, v in bundle.items() if k != "bundle_digest"})
    elif change == "wrong_field_ref":
        wire["fields"][0]["supersedes"] = wire["fields"][1]["supersedes"]
    else:
        wire["fields"].pop()
    with pytest.raises((binding.ExtractionError, sources.SourceError)):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)


def test_v5_does_not_rewrite_legacy_source_or_contract_digests():
    expected = [
        (
            v3,
            "d4c2bbe0846056658e7e74e7cd030539b2abc0b45942a5c2ad5a9fe76cc849ef",
            "d3a78891711e2ab56cf0cb127713ec2267c480e0b56e7b29068e039ee6987cfe",
        ),
        (
            v4,
            "ff3d216ceb3a720ad45fb3f8725fcdb5894126d8da2bf4325e87b47fb00a80b3",
            "86315241e9e89671a236c969f4fd950f6094d3a113a01e17f482a6abd7736af8",
        ),
        (
            sources,
            "4de7c7d33dba2b98bc60d41c7fba1e69b1cd3054f768c113b1cce2aac3879b15",
            "fb2ee2c2fd4f76525a05169acb7291a5ceee1684ebf41fa91922966716cf028c",
        ),
    ]
    for module, sha, contract in expected:
        assert hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() == sha
        assert module.contract_digest() == contract


@pytest.mark.parametrize("replacement", ["{}", '{"extensions":{}}', '{"extensions":{"enabled":false}}'])
def test_config_replacement_rejects_omitted_existing_nested_keys_without_merge(replacement):
    bundle, baseline, wire = example(True)
    row = deepcopy(bundle["turns"][0])
    item = wire["fields"][3]
    start, end = item["source"]["start"], item["source"]["end"]
    row["message"] = row["message"][:start] + replacement + row["message"][end:]
    row["turn_input_digest"] = sources.digest(row["message"])
    bundle = sources.build_bundle(bundle["scope"], [row], current_turn_id=row["turn_id"], pending_action_id=None)
    ref = sources.source_catalog(bundle)["items"][0]["source_ref"]
    for field in wire["fields"]:
        field["source"]["ref"] = ref
    item["source"]["end"] = start + len(replacement)
    with pytest.raises(binding.ExtractionError, match="omit existing keys"):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)


def test_history_preserved_but_cancelled_values_never_selectable():
    bundle, baseline, wire = example(True)
    current = deepcopy(bundle["turns"][0])
    previous = {
        **deepcopy(current),
        "turn_id": "old-cancelled",
        "request_id": "old-request",
        "state": "cancelled",
        "message": "cancelled-original-value",
        "assistant_result": {"decision": "clarify", "question": "old-question?"},
    }
    current["session_revision"] = 2
    scope = {**bundle["scope"], "session_revision": 2}
    bundle = sources.build_bundle(scope, [previous, current], current_turn_id=current["turn_id"], pending_action_id=None)
    assert bundle["turns"][0]["message"] == "cancelled-original-value"
    assert bundle["eligible_human_turn_ids"] == [current["turn_id"]]
    record = {
        "bundle_digest": bundle["bundle_digest"],
        "turn_id": previous["turn_id"],
        "turn_input_digest": previous["turn_input_digest"],
        "message": previous["message"],
    }
    wire["fields"][0]["source"]["ref"] = sources.digest(record)[:16]
    for item in wire["fields"]:
        item["supersedes"] = subject.baseline_refs(bundle, baseline)[item["field"]]
    with pytest.raises(binding.ExtractionError, match="Eligible original human"):
        subject.bind_untrusted_extraction(bundle, wire, baseline=baseline)
