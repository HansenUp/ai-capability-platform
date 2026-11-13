"""Unique original quotes instead of model-counted codepoint positions.

The failed v5 wire remains unchanged. This explicit version reconstructs spans
by a prior exact-quote contract; those coordinates are system-derived evidence.
"""

import hashlib
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v5 as previous

PROTOCOL = "builder-semantic-extract-v6"
FIELDS = previous.FIELDS
ROOT_KEYS = previous.ROOT_KEYS
SOURCE_KEYS = {"ref", "quote", "pointer"}


def baseline_values(bundle, baseline):
    return previous.baseline_values(bundle, baseline)


def baseline_refs(bundle, baseline):
    return previous.baseline_refs(bundle, baseline)


def planning_source(bundle, *, baseline=None):
    value = previous.planning_source(bundle, baseline=baseline)
    value.pop("offset_unit")
    return {**value, "protocol": PROTOCOL, "selector": "exact-unique-original-human-quote"}


def native_function():
    value = deepcopy(previous.native_function())
    value["name"] = "record_semantic_extraction_v6"
    value["parameters"]["properties"]["protocol"]["enum"] = [PROTOCOL]
    value["parameters"]["properties"]["fields"]["items"]["properties"]["source"] = {
        "type": "object",
        "additionalProperties": False,
        "required": sorted(SOURCE_KEYS),
        "properties": {
            "ref": {"type": "string", "description": "Exact eligible human source_ref"},
            "quote": {
                "type": "string",
                "minLength": 1,
                "description": "Exact UNIQUE original substring; complete JSON for config, encode once",
            },
            "pointer": {
                "type": ["string", "null"],
                "description": "Config uses complete original JSON and empty string or RFC6901; literal/keep use null",
            },
        },
    }
    return value


def extraction_instructions():
    return previous.extraction_instructions().replace("record_semantic_extraction_v5", "record_semantic_extraction_v6").replace(
        "Select only eligible human source_ref plus Unicode codepoint start/end, end-exclusive. No rewritten text or values.",
        "Select only eligible human source_ref plus exact UNIQUE original source.quote; never output offsets. "
        "The server derives positions by a prior exact-quote rule. No rewritten text or extra values.",
    ) + (
        " Source has exactly ref, quote, pointer. For literal persona/model/harness, quote the requested VALUE only, pointer=null. "
        "For config, quote the COMPLETE original JSON object once, pointer=empty string for the full object. "
        "Do not set config pointer=null. Never double-escape quotes, wrap fields as a string, or repair the original JSON. "
        "A keep source.quote is the exact human retention instruction; kept values come from the bound baseline, not the quote."
    )


def bind_untrusted_extraction(bundle, extraction, *, baseline=None, baseline_config=None):
    binding._require(
        type(extraction) is dict and set(extraction) == ROOT_KEYS and extraction["protocol"] == PROTOCOL, "Explicit v6 envelope required"
    )
    fields = extraction["fields"]
    binding._require(type(fields) is list and len(fields) <= 4, "Bounded original fields required")
    humans = {row["source_ref"]: row for row in sources.source_catalog(bundle)["items"]}
    derived = deepcopy(extraction)
    derived["protocol"] = previous.PROTOCOL
    for item in derived["fields"]:
        binding._require(type(item) is dict and set(item) == previous.ITEM_KEYS, "Explicit original edit required")
        loc = item["source"]
        binding._require(
            type(loc) is dict and set(loc) == SOURCE_KEYS and type(loc["ref"]) is str and loc["ref"] in humans,
            "Eligible exact human quote required",
        )
        quote = loc["quote"]
        binding._require(type(quote) is str and bool(quote), "Nonempty original quote required")
        message = humans[loc["ref"]]["message"]
        start = message.find(quote)
        binding._require(start >= 0 and message.find(quote, start + 1) == -1, "Unique exact original quote required")
        item["source"] = {"ref": loc["ref"], "start": start, "end": start + len(quote), "pointer": loc["pointer"]}
    result = previous.bind_untrusted_extraction(bundle, derived, baseline=baseline, baseline_config=baseline_config)
    return {
        **result,
        "protocol": PROTOCOL,
        "original_wire": deepcopy(extraction),
        "source_wire_digest": sources.digest(extraction),
        "derived_v5_wire": derived,
        "span_origin": "server_exact_unique_original_quote",
        "derived_spans_are_model_output": False,
        "postprocessing_repair": False,
    }


parse_model_arguments = binding.parse_model_arguments


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "prior_exact_edit_contract": previous.contract_digest(),
        }
    )
