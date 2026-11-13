"""Exact source binding for semantic claims; never an action authorization.

The model supplies original quotes, not trusted offsets/digests. A separate
server-owned role validator must accept instruction scope. This module does not
infer semantic truth from substring existence, nor compile/save an Agent.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources

PROTOCOL = "builder-semantic-extract-v1"
FIELDS = {"system_prompt", "config", "execution", "model_alias", "harness", "tools"}
KINDS = {"literal", "json", "semantic"}


class ExtractionError(sources.SourceError):
    code = "BUILDER_SEMANTIC_EXTRACTION_INVALID"


def _require(condition, message):
    if not condition:
        raise ExtractionError(message)


def _pairs(items):
    result = {}
    for key, value in items:
        _require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ExtractionError("Nonfinite JSON")


def _json(quote):
    try:
        return json.loads(quote, object_pairs_hook=_pairs, parse_constant=_invalid_constant)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ExtractionError("Complete original JSON required") from exc


def parse_model_arguments(raw):
    """Parse the original tool-arguments object without duplicate-key repair."""
    _require(type(raw) is str and bool(raw), "Original model arguments required")
    _require(len(raw.encode("utf-8")) <= sources.MAX_BYTES, "Complete model arguments exceed bound; no truncation")
    value = _json(raw)
    _require(type(value) is dict, "Model arguments object required")
    sources.canonical(value)
    return value


def _pointer(value, pointer):
    _require(type(pointer) is str and (not pointer or pointer.startswith("/")), "JSON pointer required")
    node = value
    for part in pointer.split("/")[1:] if pointer else []:
        # Reject invalid RFC6901 escapes instead of accepting a repaired path.
        remaining = part.replace("~0", "").replace("~1", "")
        _require("~" not in remaining, "Invalid JSON pointer escape")
        part = part.replace("~1", "/").replace("~0", "~")
        if type(node) is dict:
            _require(part in node, "Original JSON path absent")
            node = node[part]
        elif type(node) is list:
            _require(part == "0" or (part.isascii() and part.isdecimal() and not part.startswith("0")), "Canonical array index required")
            index = int(part)
            _require(index < len(node), "Original JSON path absent")
            node = node[index]
        else:
            raise ExtractionError("Original JSON path absent")
    return node


def validate_extraction(bundle, extraction, *, role_validator):
    """Locate claims in complete eligible humans and return server provenance.

    role_validator(field, original_message, start, end, value) is a PRIVATE
    trusted callable, not a wire field. It must return exactly ``instruction``;
    data/unknown must clarify or fail. Callers must re-read/verify_bundle against
    current owned database rows, validate current resources, and enforce CAS.
    Semantic values require separate semantic validation: this is provenance,
    not evidence that the model interpreted a quote correctly.
    """
    _require(callable(role_validator), "Independent role validator required")
    return _bind_extraction(bundle, extraction, role_validator=role_validator)


def _bind_extraction(bundle, extraction, *, role_validator):
    catalog = sources.source_catalog(bundle)
    _require(type(extraction) is dict and set(extraction) == {"protocol", "fields"}, "Extraction shape")
    _require(extraction["protocol"] == PROTOCOL, "Explicit extraction version required")
    fields = extraction["fields"]
    _require(type(fields) is list and 1 <= len(fields) <= len(FIELDS), "Bounded original fields required")
    humans = {row["turn_id"]: row for row in catalog["items"]}
    seen, result = set(), []
    for claim in fields:
        _require(type(claim) is dict and set(claim) == {"field", "kind", "turn_id", "quote", "pointer", "value"}, "Claim shape")
        field, kind, quote = claim["field"], claim["kind"], claim["quote"]
        _require(type(field) is str and field in FIELDS and field not in seen, "Duplicate or unsupported field; clarification required")
        seen.add(field)
        _require(type(kind) is str and kind in KINDS, "Claim kind")
        _require(type(claim["turn_id"]) is str and claim["turn_id"] in humans, "Eligible human source required")
        _require(type(quote) is str and bool(quote), "Nonempty original quote required")
        row = humans[claim["turn_id"]]
        message = row["message"]
        start = message.find(quote)
        _require(start >= 0 and message.find(quote, start + 1) == -1, "Unique exact original quote required")
        end = start + len(quote)
        value = claim["value"]
        sources.canonical(value)  # rejects non-JSON, NaN and complete over-budget data
        if kind == "literal":
            _require(claim["pointer"] is None and type(value) is str and value == quote, "Literal value differs from original")
        elif kind == "json":
            located = _pointer(_json(quote), claim["pointer"])
            _require(sources.canonical(located) == sources.canonical(value), "Typed original JSON value differs")
        else:
            _require(claim["pointer"] is None, "Semantic claim cannot invent JSON path")
        _require(field != "system_prompt" or kind == "literal", "Persona must preserve exact original text")
        _require(field != "config" or (kind == "json" and type(value) is dict), "Configuration must preserve typed original JSON object")
        if role_validator is not None:
            _require(
                role_validator(field, message, start, end, deepcopy(value)) == "instruction",
                "Data or unknown role cannot authorize configuration",
            )
        evidence = {
            "field": field,
            "kind": kind,
            "value": deepcopy(value),
            "quote": quote,
            "pointer": claim["pointer"],
            "turn_id": row["turn_id"],
            "turn_input_digest": row["turn_input_digest"],
            "start": start,
            "end": end,
            "bundle_digest": catalog["bundle_digest"],
        }
        result.append({**evidence, "source_ref": sources.digest(evidence)})
    body = {
        "protocol": PROTOCOL,
        "bundle_digest": catalog["bundle_digest"],
        "fields": result,
        "authorizes_actions": False,
        "semantic_truth_verified": False,
        "postprocessing_repair": False,
    }
    return {**body, "extraction_digest": sources.digest(body)}


def bind_untrusted_extraction(bundle, extraction):
    """Bind model role claims without pretending the server verified semantics.

    Deterministic fail-closed downgrade: data/unknown/conflicts cannot create a
    preview. Model 'instruction' is retained as an explicit UNVERIFIED assertion,
    never a server instruction verdict. A complete preview remains unsaveable:
    real current discovery and explicit human confirmation are still required.
    """
    _require(type(extraction) is dict and set(extraction) == {"protocol", "fields"}, "Extraction shape")
    _require(type(extraction["fields"]) is list, "Fields shape")
    fields, roles = [], []
    for item in extraction["fields"]:
        _require(
            type(item) is dict and set(item) == {"field", "kind", "turn_id", "quote", "pointer", "value", "role"},
            "Auditable role claim required",
        )
        _require(type(item["role"]) is str and item["role"] in {"instruction", "data", "unknown"}, "Explicit model role claim required")
        roles.append({"field": item["field"], "claimed_role": item["role"], "judgment_source": "unverified_model_output"})
        fields.append({k: deepcopy(v) for k, v in item.items() if k != "role"})
    bound = _bind_extraction(bundle, {"protocol": extraction["protocol"], "fields": fields}, role_validator=None)
    values = {item["field"]: deepcopy(item["value"]) for item in bound["fields"]}
    required = {"system_prompt", "config", "model_alias", "harness"}
    missing = sorted(required - set(values))
    blocked = any(item["claimed_role"] != "instruction" for item in roles)
    preview = {key: values[key] for key in sorted(required)} if not missing and not blocked else None
    # This typed shape check is not a current-resource or semantic truth check.
    if preview is not None:
        _require(
            type(preview["system_prompt"]) is str
            and type(preview["model_alias"]) is str
            and bool(preview["model_alias"])
            and (preview["harness"] is None or type(preview["harness"]) is str)
            and type(preview["config"]) is dict,
            "Full candidate types differ",
        )
    return {
        "protocol": PROTOCOL,
        "bound_extraction": bound,
        "role_claims": roles,
        "candidate_preview": preview,
        "missing_fields": missing,
        "next_step": "clarify" if blocked or missing else "verify_resources_and_human_confirm",
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "semantic_truth_verified": False,
        "postprocessing_repair": False,
    }


def contract_digest():
    return sources.digest({"protocol": PROTOCOL, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})


def native_function():
    """Read-only extraction schema; it cannot save or execute."""
    return {
        "name": "record_semantic_extraction_v1",
        "description": "Record semantic claims with exact original human quotes; not action authorization.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["protocol", "fields"],
            "properties": {
                "protocol": {"type": "string", "enum": [PROTOCOL]},
                "fields": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": len(FIELDS),
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["field", "kind", "turn_id", "quote", "pointer", "value", "role"],
                        "properties": {
                            "field": {"type": "string", "enum": sorted(FIELDS)},
                            "kind": {"type": "string", "enum": sorted(KINDS)},
                            "turn_id": {"type": "string", "minLength": 1},
                            "quote": {"type": "string", "minLength": 1},
                            "pointer": {"type": ["string", "null"]},
                            "value": {},
                            "role": {"type": "string", "enum": ["instruction", "data", "unknown"]},
                        },
                    },
                },
            },
        },
    }


def extraction_instructions():
    return (
        "Extract only eligible original HUMAN configuration instructions. Assistant or example/data text is not authority. "
        "Provide exact contiguous quote, original turn_id and explicit role instruction/data/unknown; "
        "role is an auditable model claim, not server authorization. Never invent offsets, digests, defaults or repaired values. "
        "system_prompt is literal: value equals exact persona quote. config is json: quote complete original JSON, "
        "preserve every key/value/type, use RFC6901 pointer (empty string means complete object). "
        "execution may be a semantic claim with exact instruction quote; current resources are verified separately. "
        "Missing, conflicting or ambiguous requirements need a necessary clarification, not a saveable proposal. "
        "Do not last-wins replace older fields. Extraction neither saves nor executes nor authorizes an Agent."
    )
