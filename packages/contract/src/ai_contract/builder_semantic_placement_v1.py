"""Untrusted semantic configuration destinations bound to original human text.

This is an explicit new extraction wire. No current-resource authorization or
human intent confirmation is inferred from a correctly located quote.
"""

from copy import deepcopy

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as extraction

PROTOCOL = "builder-semantic-extract-placement-v1"


def _target_path(quote, path):
    extraction._require(type(path) is list and 1 <= len(path) <= 8, "Explicit bounded destination required")
    extraction._require(all(type(x) is str and bool(x) for x in path), "Destination keys required")
    extraction._require(not any(x in {"__proto__", "constructor", "prototype"} for x in path), "Unsafe destination key")
    # Root key has a direct literal representation. Nested paths require the
    # exact RFC6901 spelling in the original source, not inferred dot notation.
    expected = path[0] if len(path) == 1 else "/" + "/".join(x.replace("~", "~0").replace("/", "~1") for x in path)
    extraction._require(quote == expected, "Destination path differs from original quote")
    return path


def bind_configuration_assignments(bundle, assignments, *, baseline_config):
    """Return complete preview preserving server-owned baseline and every value.

    No replacement or last-wins merge is accepted: overlapping destinations or
    an existing different value require a new explicit intent/confirmation flow.
    This helper never changes the baseline and never writes business state.
    """
    extraction._require(type(baseline_config) is dict, "Server-owned baseline config required")
    sources.canonical(baseline_config)
    extraction._require(type(assignments) is list and 1 <= len(assignments) <= 16, "Bounded assignments required")
    preview, bound, paths, clarify = deepcopy(baseline_config), [], [], False
    for item in assignments:
        extraction._require(type(item) is dict and set(item) == {"target", "value", "role"}, "Assignment shape")
        extraction._require(
            type(item["role"]) is str and item["role"] in {"instruction", "data", "unknown"}, "Explicit unverified role required"
        )
        target, value = item["target"], item["value"]
        extraction._require(type(target) is dict and set(target) == {"turn_id", "quote", "path"}, "Destination provenance required")
        extraction._require(type(value) is dict and set(value) == {"turn_id", "quote", "pointer", "value"}, "Original value required")
        path = _target_path(target["quote"], target["path"])
        for previous in paths:
            extraction._require(
                path[: len(previous)] != previous and previous[: len(path)] != path, "Overlapping destinations require clarification"
            )
        paths.append(deepcopy(path))
        # Reuse exact full-human provenance and strict typed JSON parsing; these
        # internal fields are only locations, never model/resource decisions.
        raw = {
            "protocol": extraction.PROTOCOL,
            "fields": [
                {
                    "field": "model_alias",
                    "kind": "literal",
                    "pointer": None,
                    "turn_id": target["turn_id"],
                    "quote": target["quote"],
                    "value": target["quote"],
                },
                {"field": "tools", "kind": "json", **deepcopy(value)},
            ],
        }
        located = extraction._bind_extraction(bundle, raw, role_validator=None)
        bound.append(
            {
                "path": deepcopy(path),
                "target_source": located["fields"][0],
                "value_source": located["fields"][1],
                "claimed_role": item["role"],
                "judgment_source": "unverified_model_output",
            }
        )
        if item["role"] != "instruction":
            clarify = True
            continue
        node = preview
        for key in path[:-1]:
            if key not in node:
                node[key] = {}
            if type(node[key]) is not dict:
                clarify = True
                break
            node = node[key]
        else:
            key = path[-1]
            if key in node and sources.canonical(node[key]) != sources.canonical(value["value"]):
                clarify = True
            else:
                node[key] = deepcopy(value["value"])
    return {
        "protocol": PROTOCOL,
        "bundle_digest": bundle["bundle_digest"],
        "baseline_config_digest": sources.digest(baseline_config),
        "assignments": bound,
        "config_preview": None if clarify else preview,
        "next_step": "clarify" if clarify else "verify_resources_and_human_confirm",
        "semantic_truth_verified": False,
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "postprocessing_repair": False,
    }


def native_function():
    field_schema = extraction.native_function()["parameters"]["properties"]["fields"]
    location = {
        "type": "object",
        "additionalProperties": False,
        "required": ["turn_id", "quote", "path"],
        "properties": {
            "turn_id": {"type": "string"},
            "quote": {"type": "string"},
            "path": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 8},
        },
    }
    value = {
        "type": "object",
        "additionalProperties": False,
        "required": ["turn_id", "quote", "pointer", "value"],
        "properties": {"turn_id": {"type": "string"}, "quote": {"type": "string"}, "pointer": {"type": "string"}, "value": {}},
    }
    return {
        "name": "record_semantic_extraction_placement_v1",
        "description": "Untrusted semantic claims and exact config destinations.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["protocol", "fields", "config_assignments"],
            "properties": {
                "protocol": {"type": "string", "enum": [PROTOCOL]},
                "fields": field_schema,
                "config_assignments": {
                    "type": "array",
                    "maxItems": 16,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["target", "value", "role"],
                        "properties": {
                            "target": location,
                            "value": value,
                            "role": {"type": "string", "enum": ["instruction", "data", "unknown"]},
                        },
                    },
                },
            },
        },
    }


def bind_untrusted_extraction(bundle, payload, *, baseline_config):
    """Actual consumer for the complete versioned native envelope."""
    extraction._require(type(payload) is dict and set(payload) == {"protocol", "fields", "config_assignments"}, "Envelope shape")
    extraction._require(payload["protocol"] == PROTOCOL, "Explicit placement version required")
    assignments = payload["config_assignments"]
    extraction._require(type(assignments) is list, "Assignments shape")
    fields = extraction.bind_untrusted_extraction(bundle, {"protocol": extraction.PROTOCOL, "fields": payload["fields"]})
    placement = None
    if assignments:
        extraction._require(not any(x["field"] == "config" for x in payload["fields"]), "Whole config and assignments conflict")
        placement = bind_configuration_assignments(bundle, assignments, baseline_config=baseline_config)
        missing = [x for x in fields["missing_fields"] if x != "config"]
        blocked = any(x["claimed_role"] != "instruction" for x in fields["role_claims"])
        if not missing and not blocked and placement["config_preview"] is not None:
            values = {x["field"]: deepcopy(x["value"]) for x in fields["bound_extraction"]["fields"]}
            fields["candidate_preview"] = {key: values[key] for key in ("system_prompt", "model_alias", "harness")}
            fields["candidate_preview"]["config"] = deepcopy(placement["config_preview"])
            extraction._require(
                type(values["system_prompt"]) is str
                and type(values["model_alias"]) is str
                and bool(values["model_alias"])
                and (values["harness"] is None or type(values["harness"]) is str),
                "Candidate field types differ",
            )
            fields["missing_fields"] = missing
            fields["next_step"] = "verify_resources_and_human_confirm"
    return {
        "protocol": PROTOCOL,
        "fields": fields,
        "placements": placement,
        "candidate_preview": fields["candidate_preview"],
        "next_step": fields["next_step"],
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "semantic_truth_verified": False,
        "postprocessing_repair": False,
    }


def extraction_instructions():
    return extraction.extraction_instructions() + (
        " For configuration placed under a named key, use config_assignments instead of pretending the JSON is the whole config. "
        "Each assignment supplies exact original target quote/turn/path and complete original JSON quote/turn/pointer/value. "
        "A root key path [key] requires quote equal to key. A nested path requires its exact RFC6901 spelling in the human text. "
        "Do not invent wrapping keys, overwrite existing values or discard current template fields. "
        "Whole config and config_assignments are mutually exclusive. Existing different values require clarification."
    )
