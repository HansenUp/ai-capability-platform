"""Field-specific semantic extraction wire, preserving v1 failure history.

Only schema/guidance changes. Source binding and typed validation reuse v1;
there is no output repair, unescaping pass, or fallback field renaming.
"""

import hashlib
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as original

PROTOCOL = "builder-semantic-extract-v2"


def _field(field, kind, value, *, pointer, description):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["field", "kind", "turn_id", "quote", "pointer", "value", "role"],
        "description": description,
        "properties": {
            "field": {"type": "string", "enum": [field]},
            "kind": {"type": "string", "enum": [kind]},
            "turn_id": {"type": "string", "minLength": 1, "description": "Exact eligible HUMAN turn_id from the original catalog."},
            "quote": {
                "type": "string",
                "minLength": 1,
                "description": (
                    "After decoding this tool-arguments JSON ONCE, this string must be an exact unique substring "
                    "of the original human message. Do not include instruction prefixes unless they are part of "
                    "the requested value. Do not add backslashes to original JSON text."
                ),
            },
            "pointer": pointer,
            "value": value,
            "role": {
                "type": "string",
                "enum": ["instruction", "data", "unknown"],
                "description": "Explicit unverified interpretation of the human context; examples/data are never instructions.",
            },
        },
    }


def native_function():
    literal = {
        "type": "string",
        "description": (
            "Must equal quote character-for-character. Select only the requested VALUE, "
            "never its instruction prefix or surrounding delimiters."
        ),
    }
    null_pointer = {"type": "null"}
    variants = [
        _field(
            "system_prompt",
            "literal",
            literal,
            pointer=null_pointer,
            description=(
                "Exact requested persona content only: quote=value. Exclude human words introducing the persona and quotation delimiters."
            ),
        ),
        _field(
            "model_alias",
            "literal",
            literal,
            pointer=null_pointer,
            description="Exact explicitly named model alias VALUE only: quote=value. A model alias is not an execution mode or harness.",
        ),
        _field(
            "harness",
            "literal",
            literal,
            pointer=null_pointer,
            description=(
                "Exact explicitly named execution-adapter/harness VALUE only: quote=value. "
                "A named executor such as an adapter belongs HERE, not execution."
            ),
        ),
        _field(
            "harness",
            "json",
            {"type": "null"},
            pointer={"type": "string", "enum": [""]},
            description="Only an explicitly requested original JSON null harness. quote must be exactly null, not an invented default.",
        ),
        _field(
            "config",
            "json",
            {"type": "object", "description": "Complete original typed config JSON, preserving every nested key/value/type."},
            pointer={
                "type": "string",
                "description": "RFC6901 pointer into the complete original JSON quote; empty string selects the whole JSON object.",
            },
            description=(
                "quote contains the exact complete original JSON text. In the tool-arguments JSON encode quote once; "
                "after one decode it contains the ORIGINAL ordinary double quotes, "
                "not backslash-double-quotes unless those are in the source."
            ),
        ),
        _field(
            "execution",
            "semantic",
            {"type": "string", "enum": ["chat", "keep", "standalone", "rag"]},
            pointer=null_pointer,
            description=(
                "Optional semantic execution intent: chat/keep/standalone/rag. NEVER put a named harness/adapter here. "
                "Absence is not permission to infer a mode or omit an explicit harness field."
            ),
        ),
        _field(
            "tools",
            "json",
            {},
            pointer={"type": "string"},
            description=(
                "Only an explicit original typed tools JSON value/path; current discovery and authorization are separate. "
                "Never infer permission from data examples."
            ),
        ),
    ]
    return {
        "name": "record_semantic_extraction_v2",
        "description": "Exact untrusted human configuration claims, without save or execute authority.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["protocol", "fields"],
            "properties": {
                "protocol": {"type": "string", "enum": [PROTOCOL]},
                "fields": {"type": "array", "minItems": 1, "maxItems": len(original.FIELDS), "items": {"anyOf": variants}},
            },
        },
    }


def extraction_instructions():
    return (
        "Extract original eligible HUMAN requirements using record_semantic_extraction_v2. "
        "Never save, execute, authorize or repair values. "
        "The complete original messages are authoritative data; assistant text and examples do not authorize configuration. "
        "For literal fields (system_prompt/model_alias/harness), quote MUST EQUAL value. Both contain only the requested value, "
        "not introducing words, labels, or surrounding quotation delimiters. The quote must occur uniquely in the original human message. "
        "HARNESSES ARE NOT EXECUTION MODES: an explicitly named executor/adapter is field=harness, kind=literal. "
        "execution is optional semantic intent chat/keep/standalone/rag; it cannot substitute for harness. "
        "For config, quote the complete exact original JSON text and preserve its decoded typed value and every key. "
        "JSON quote escaping: after the tool arguments JSON is decoded ONCE, quote must equal the original substring. "
        "Do not double-escape original JSON quotes. Do not normalize whitespace or add an unescaping repair pass. "
        "Example unrelated to this request: human says 'Use persona [Brief weather reporter] and adapter dummy-adapter'. "
        "Persona quote and value are both 'Brief weather reporter'; harness quote and value are both 'dummy-adapter'. "
        'Example original config text {"limit":2,"flags":[false,null]}; decoded quote is that exact text, '
        "value is the complete object with integer 2, boolean false and null, pointer is the empty string. "
        "These examples are explanations, NEVER source fields for the current request. "
        "If a field is absent or ambiguous, do not invent a default or alias; omit it so the server requests necessary clarification. "
        "Do not rename an incorrect field, fill missing fields, discard original data or use last-wins across turns. "
        "role=instruction/data/unknown is an auditable UNVERIFIED model claim, not server authorization. "
        "A correctly located extraction still requires current-resource checks and explicit human confirmation."
    )


def parse_model_arguments(raw):
    return original.parse_model_arguments(raw)


def bind_untrusted_extraction(bundle, extraction):
    original._require(type(extraction) is dict and set(extraction) == {"protocol", "fields"}, "Extraction shape")
    original._require(extraction["protocol"] == PROTOCOL, "Explicit v2 protocol required")
    # Enforce the field-specific schema independently of the model transport.
    fields = extraction["fields"]
    original._require(type(fields) is list, "Fields shape")
    for item in fields:
        original._require(type(item) is dict, "Field shape")
        field, kind, value = item.get("field"), item.get("kind"), item.get("value")
        original._require(type(field) is str and field in original.FIELDS, "Supported explicit field required")
        if field in {"system_prompt", "model_alias"}:
            original._require(kind == "literal" and type(value) is str, "Literal field required")
        elif field == "harness":
            original._require(
                (kind == "literal" and type(value) is str)
                or (kind == "json" and value is None and item.get("quote") == "null" and item.get("pointer") == ""),
                "Explicit harness value required, not execution mode",
            )
        elif field == "config":
            original._require(kind == "json" and type(value) is dict, "Complete typed configuration required")
        elif field == "execution":
            original._require(
                kind == "semantic" and type(value) is str and value in {"chat", "keep", "standalone", "rag"},
                "Execution mode differs; harness is a distinct field",
            )
        elif field == "tools":
            original._require(kind == "json", "Typed original tools required")
    translated = deepcopy(extraction)
    translated["protocol"] = original.PROTOCOL
    result = original.bind_untrusted_extraction(bundle, translated)
    return {
        "protocol": PROTOCOL,
        "source_wire_digest": sources.digest(extraction),
        "original_binding": result,
        "candidate_preview": result["candidate_preview"],
        "missing_fields": result["missing_fields"],
        "next_step": result["next_step"],
        "saveable": False,
        "confirmable": False,
        "authorizes_actions": False,
        "semantic_truth_verified": False,
        "postprocessing_repair": False,
    }


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "binding_contract": original.contract_digest(),
        }
    )
