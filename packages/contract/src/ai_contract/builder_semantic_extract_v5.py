"""Explicit edits and baseline retention from bounded original human spans.

A set/keep role is an unverified model claim. This contract creates only a
preview; current resources, human confirmation and save CAS remain mandatory.
Legacy extraction/source modules are never rewritten by this version.
"""

import hashlib
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v3 as previous

PROTOCOL = "builder-semantic-extract-v5"
FIELDS = ("system_prompt", "model_alias", "harness", "config")
ROOT_KEYS = {"protocol", "operation", "decision", "question", "clarification_reason", "fields"}
ITEM_KEYS = {"field", "mode", "source", "supersedes", "role_scope"}
SOURCE_KEYS = {"ref", "start", "end", "pointer"}


def baseline_values(bundle, baseline):
    sources.source_catalog(bundle)
    if baseline is None:
        binding._require(
            bundle["scope"]["agent_revision"] == 0 and bundle["scope"]["baseline_digest"] == sources.digest(None),
            "Original new-target baseline required",
        )
        return None
    binding._require(type(baseline) is dict and set(baseline) == set(FIELDS), "Private complete baseline values required")
    binding._require(
        bundle["scope"]["agent_revision"] > 0 and sources.digest(baseline) == bundle["scope"]["baseline_digest"],
        "Fresh original baseline binding differs",
    )
    return deepcopy(baseline)


def baseline_refs(bundle, baseline):
    values = baseline_values(bundle, baseline)
    if values is None:
        return {}
    return {field: sources.digest({"scope": bundle["scope"], "field": field, "value": values[field]})[:16] for field in FIELDS}


def planning_source(bundle, *, baseline=None):
    values = baseline_values(bundle, baseline)
    return {
        "protocol": PROTOCOL,
        "source_bundle": previous.planning_source(bundle),
        "human_sources": sources.source_catalog(bundle)["items"],
        "operation": "create" if values is None else "update",
        "baseline": values,
        "baseline_field_refs": baseline_refs(bundle, baseline),
        "offset_unit": "unicode-codepoints",
        "authorizes_actions": False,
    }


def native_function():
    source = {
        "type": "object",
        "additionalProperties": False,
        "required": sorted(SOURCE_KEYS),
        "properties": {
            "ref": {"type": "string", "description": "Exact server-provided human source_ref"},
            "start": {"type": "integer", "minimum": 0},
            "end": {"type": "integer", "minimum": 1},
            "pointer": {
                "type": ["string", "null"],
                "description": "RFC6901 in COMPLETE original JSON span for config/null harness; else null",
            },
        },
    }
    return {
        "name": "record_semantic_extraction_v5",
        "description": "Select human spans and explicit baseline keep/edit; never save or approve",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": sorted(ROOT_KEYS),
            "properties": {
                "protocol": {"type": "string", "enum": [PROTOCOL]},
                "operation": {"type": "string", "enum": ["create", "update"]},
                "decision": {"type": "string", "enum": ["extract", "clarify"]},
                "question": {"type": ["string", "null"]},
                "clarification_reason": {"type": ["string", "null"], "enum": [*sorted(previous.REASONS), None]},
                "fields": {
                    "type": "array",
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": sorted(ITEM_KEYS),
                        "properties": {
                            "field": {"type": "string", "enum": list(FIELDS)},
                            "mode": {"type": "string", "enum": ["set", "keep"]},
                            "source": source,
                            "supersedes": {"type": ["string", "null"], "description": "Exact baseline_field_ref on update; null on create"},
                            "role_scope": {"type": "string", "enum": list(previous.SCOPES)},
                        },
                    },
                },
            },
        },
    }


def extraction_instructions():
    return (
        "Use record_semantic_extraction_v5 exactly once. Read full human/assistant history and current source catalog. "
        "Select only eligible human source_ref plus Unicode codepoint start/end, end-exclusive. No rewritten text or values. "
        "Set system_prompt/model_alias/named harness from the exact value span, excluding introducing labels/quotes. "
        "Set config from the COMPLETE original JSON object span, pointer empty or exact RFC6901. Null harness uses original null JSON. "
        "operation must equal supplied create/update. On create all four fields need explicit source; no keep or inferred defaults. "
        "On update each field is explicitly set or keep; supersedes is that exact server baseline_field_ref. "
        "keep source span locates the human instruction to retain that field or other fields, never assistant text. "
        "Set source locates the newly requested value; old value comes only from current baseline. "
        "All four fields must occur exactly once for extract. Never infer keep from omission. "
        "Configuration replacement is complete, not a patch: preserve all unrelated existing keys; do not silently drop or merge. "
        "role_scope is configuration_value for requested assignment/retention; examples are example_data, ambiguity unresolved. "
        "Role claims remain unverified until separate human confirmation. Missing fields or ambiguity require a genuine question, "
        "decision clarify with missing_field/ambiguous_role/conflicting_sources; extract question/reason null. "
        "No last-wins, no invented reply/resource, no save/run/approve/publish authority. Do not output values or repeat JSON in arguments."
    )


def _preserves_keys(old, new):
    return type(new) is dict and all(
        key in new and (type(value) is not dict or _preserves_keys(value, new[key])) for key, value in old.items()
    )


def bind_untrusted_extraction(bundle, extraction, *, baseline=None, baseline_config=None):
    # baseline_config alone cannot authorize retaining other baseline fields.
    values = baseline_values(bundle, baseline)
    binding._require(
        type(extraction) is dict and set(extraction) == ROOT_KEYS and extraction["protocol"] == PROTOCOL, "Explicit v5 envelope required"
    )
    binding._require(extraction["operation"] == ("create" if values is None else "update"), "Original operation differs")
    decision, question, reason = (extraction[k] for k in ("decision", "question", "clarification_reason"))
    binding._require(decision in {"extract", "clarify"}, "Explicit decision required")
    if decision == "extract":
        binding._require(question is None and reason is None, "Extract cannot invent clarification")
    else:
        binding._require(
            type(question) is str and 0 < len(question.strip()) <= 1000 and reason in previous.REASONS,
            "Actual necessary clarification required",
        )
    fields = extraction["fields"]
    binding._require(type(fields) is list and len(fields) <= 4, "Bounded explicit fields required")
    humans = {r["source_ref"]: r for r in sources.source_catalog(bundle)["items"]}
    refs, seen, candidate, records = baseline_refs(bundle, baseline), set(), {}, []
    for item in fields:
        binding._require(type(item) is dict and set(item) == ITEM_KEYS, "Explicit edit evidence required")
        field, mode, loc = item["field"], item["mode"], item["source"]
        binding._require(type(field) is str and field in FIELDS and field not in seen, "Duplicate or unsupported edit")
        seen.add(field)
        binding._require(
            type(mode) is str and mode in {"set", "keep"} and item["role_scope"] in previous.SCOPES, "Explicit mode/role required"
        )
        binding._require(
            type(loc) is dict and set(loc) == SOURCE_KEYS and type(loc["ref"]) is str and loc["ref"] in humans,
            "Eligible original human source required",
        )
        row = humans[loc["ref"]]
        start, end = loc["start"], loc["end"]
        binding._require(
            type(start) is int and type(end) is int and 0 <= start < end <= len(row["message"]), "Original codepoint span required"
        )
        quote = row["message"][start:end]
        binding._require(item["supersedes"] == refs.get(field), "Explicit original field supersedes differs")
        if mode == "keep":
            binding._require(
                values is not None and loc["pointer"] is None and bool(quote.strip()), "Explicit human baseline retention required"
            )
            value = deepcopy(values[field])
        elif field == "config" or field == "harness" and loc["pointer"] is not None:
            value = binding._pointer(binding._json(quote), loc["pointer"])
            binding._require(field != "config" or type(value) is dict, "Complete original config object required")
            binding._require(field != "harness" or value is None, "Named harness requires original literal")
            if field == "config" and values is not None:
                binding._require(_preserves_keys(values["config"], value), "Config replacement cannot silently omit existing keys")
        else:
            binding._require(loc["pointer"] is None, "Literal original value cannot have pointer")
            value = quote
        candidate[field] = deepcopy(value)
        record = {
            "field": field,
            "path": [field],
            "change_kind": "keep" if mode == "keep" else "replace" if values is not None else "set",
            "baseline_digest": bundle["scope"]["baseline_digest"],
            "supersedes": item["supersedes"],
            "turn_id": row["turn_id"],
            "turn_input_digest": row["turn_input_digest"],
            "source_ref": loc["ref"],
            "source_span": {"start": start, "end": end},
            "original_quote": quote,
            "pointer": loc["pointer"],
            "derived_typed_value": deepcopy(value),
            "model_claimed_scope": item["role_scope"],
            "semantic_truth_verified": False,
            "authorizes_actions": False,
        }
        records.append({**record, "record_digest": sources.digest(record)})
    missing = sorted(set(FIELDS) - seen)
    if decision == "extract":
        binding._require(
            not missing and all(r["model_claimed_scope"] == "configuration_value" for r in records),
            "Missing/unresolved field requires clarification",
        )
        binding._require(
            type(candidate["system_prompt"]) is str
            and type(candidate["model_alias"]) is str
            and bool(candidate["model_alias"])
            and (candidate["harness"] is None or type(candidate["harness"]) is str)
            and type(candidate["config"]) is dict,
            "Complete candidate shape differs",
        )
    elif reason == "missing_field":
        binding._require(bool(missing), "Missing-field question unsupported")
    elif reason == "ambiguous_role":
        binding._require(any(r["model_claimed_scope"] != "configuration_value" for r in records), "Ambiguous-role evidence required")
    return {
        "protocol": PROTOCOL,
        "original_wire": deepcopy(extraction),
        "source_wire_digest": sources.digest(extraction),
        "source_bundle_digest": bundle["bundle_digest"],
        "baseline_config_digest": sources.digest(values["config"]) if values else None,
        "candidate_preview": candidate if decision == "extract" else None,
        "revision_evidence": records,
        "missing_fields": missing,
        "decision": decision,
        "question": question,
        "clarification_reason": reason,
        "next_step": "clarify" if decision == "clarify" else "verify_resources_and_human_confirm",
        "derived_values_are_model_output": False,
        "postprocessing_repair": False,
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "semantic_truth_verified": False,
    }


parse_model_arguments = binding.parse_model_arguments


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "source_contract": sources.contract_digest(),
            "field_binding_contract": binding.contract_digest(),
        }
    )
