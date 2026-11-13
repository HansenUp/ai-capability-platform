"""Compact, reversible transport for the unchanged v7 provenance contract.

The model supplies every edit/role/source explicitly. Expansion is a fixed
mapping, not inference, repair, omission-based retention or authorization.
"""

import hashlib
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v7 as previous

PROTOCOL = "builder-semantic-extract-v8"
FIELDS = previous.FIELDS
ROOT_KEYS = {"protocol", "operation", "decision", "question", "clarification_reason", "resource_ref", "edits"}
EDIT_KEYS = {"m", "q", "p", "s", "r", "h"}
baseline_values = previous.baseline_values
baseline_refs = previous.baseline_refs
resource_catalog = previous.resource_catalog


def planning_source(bundle, *, baseline=None, context=None):
    return {**previous.planning_source(bundle, baseline=baseline, context=context), "protocol": PROTOCOL}


def native_function():
    old = previous.native_function()["parameters"]["properties"]
    item = old["fields"]["items"]["properties"]
    edit = {
        "type": "object",
        "additionalProperties": False,
        "required": sorted(EDIT_KEYS),
        "properties": {
            "m": deepcopy(item["mode"]),
            "q": {"type": "string", "minLength": 1},
            "p": deepcopy(item["source"]["properties"]["pointer"]),
            "s": deepcopy(item["supersedes"]),
            "r": deepcopy(item["role_scope"]),
            "h": {"type": "string", "description": "Exact eligible human source_ref for this edit"},
        },
    }
    props = {k: deepcopy(old[k]) for k in ("operation", "decision", "question", "clarification_reason")}
    props.update(
        protocol={"type": "string", "enum": [PROTOCOL]},
        resource_ref=deepcopy(item["resource_ref"]),
        edits={"type": "object", "additionalProperties": False, "properties": {field: deepcopy(edit) for field in FIELDS}},
    )
    return {
        "name": "record_semantic_extraction_v8",
        "description": "Compact explicit source edits; no saving or approval",
        "parameters": {"type": "object", "additionalProperties": False, "required": sorted(ROOT_KEYS), "properties": props},
    }


def extraction_instructions():
    return previous.extraction_instructions().replace("record_semantic_extraction_v7", "record_semantic_extraction_v8") + (
        " IMPORTANT wire format: use edits as a JSON OBJECT keyed by system_prompt/model_alias/harness/config, never a string or array. "
        "Each edit has exactly m,q,p,s,r,h. m=mode, q=exact unique human quote, p=pointer, s=supersedes, "
        "r=role_scope, h=that edit's eligible human source_ref (including historical sources when needed). "
        "For persona set quote ONLY the requested persona value, excluding '人设为', labels and surrounding quotation marks. "
        "Top-level resource_ref appears only once: exact current_resource.ref if any select_resource/template_pending edit, "
        "otherwise null. It is mapped ONLY to those explicit resource modes; literal/keep have null resource ref. "
        "All four named edits are mandatory for extract. Omission requires clarify, never implied keep. "
        "Do not output fields, long-form source objects or extra keys; encode arguments as JSON exactly once."
    )


def expand_wire(extraction):
    binding._require(
        type(extraction) is dict and set(extraction) == ROOT_KEYS and extraction.get("protocol") == PROTOCOL,
        "Explicit compact v8 envelope required",
    )
    binding._require(
        type(extraction["operation"]) is str
        and extraction["operation"] in {"create", "update"}
        and type(extraction["decision"]) is str
        and extraction["decision"] in {"extract", "clarify"}
        and (extraction["question"] is None or type(extraction["question"]) is str)
        and (extraction["clarification_reason"] is None or type(extraction["clarification_reason"]) is str),
        "Typed compact decision envelope required",
    )
    edits = extraction["edits"]
    binding._require(type(edits) is dict and set(edits) <= set(FIELDS), "Named original edit object required")
    fields = []
    has_resource = False
    for field, edit in edits.items():
        binding._require(type(edit) is dict and set(edit) == EDIT_KEYS, "Exact compact source edit required")
        mode = edit["m"]
        binding._require(
            type(edit["q"]) is str
            and bool(edit["q"].strip())
            and type(edit["h"]) is str
            and bool(edit["h"])
            and (edit["p"] is None or type(edit["p"]) is str)
            and (edit["s"] is None or type(edit["s"]) is str)
            and type(edit["r"]) is str
            and edit["r"] in {"configuration_value", "example_data", "unresolved"},
            "Typed explicit original source evidence required",
        )
        binding._require(type(mode) is str and mode in {"set", "keep", "select_resource", "template_pending"}, "Explicit mode required")
        resource = mode in {"select_resource", "template_pending"}
        has_resource |= resource
        fields.append(
            {
                "field": field,
                "mode": mode,
                "source": {"ref": edit["h"], "quote": edit["q"], "pointer": edit["p"]},
                "supersedes": edit["s"],
                "role_scope": edit["r"],
                "resource_ref": extraction["resource_ref"] if resource else None,
            }
        )
    binding._require(
        (has_resource and type(extraction["resource_ref"]) is str) or (not has_resource and extraction["resource_ref"] is None),
        "Explicit resource selection binding required",
    )
    return {
        **{key: deepcopy(extraction[key]) for key in ("operation", "decision", "question", "clarification_reason")},
        "protocol": previous.PROTOCOL,
        "fields": fields,
    }


def bind_untrusted_extraction(bundle, extraction, *, baseline=None, baseline_config=None, context=None):
    derived = expand_wire(extraction)
    result = previous.bind_untrusted_extraction(bundle, derived, baseline=baseline, context=context)
    return {
        **result,
        "protocol": PROTOCOL,
        "original_wire": deepcopy(extraction),
        "source_wire_digest": sources.digest(extraction),
        "derived_v7_wire": derived,
        "derived_v7_wire_digest": sources.digest(derived),
        "derived_wire_is_model_output": False,
        "wire_mapping_policy": "explicit-compact-field-map-v1",
    }


parse_model_arguments = binding.parse_model_arguments


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "unchanged_resource_contract": previous.contract_digest(),
        }
    )
