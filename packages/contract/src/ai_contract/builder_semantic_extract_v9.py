"""Explicit role-claim instructions over the unchanged compact v8 contract.

A configuration_value claim classifies a requested assignment; it never proves
truth, human confirmation, current permission or action authorization.
"""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v1 as binding
from ai_contract import builder_semantic_extract_v8 as previous

PROTOCOL = "builder-semantic-extract-v9"
CONTRACT_REVISION = 2
FIELDS = previous.FIELDS
ROOT_KEYS = previous.ROOT_KEYS
EDIT_KEYS = previous.EDIT_KEYS
baseline_values = previous.baseline_values
baseline_refs = previous.baseline_refs
resource_catalog = previous.resource_catalog


def planning_source(bundle, *, baseline=None, context=None):
    return {**previous.planning_source(bundle, baseline=baseline, context=context), "protocol": PROTOCOL}


def native_function():
    value = previous.native_function()
    value["name"] = "record_semantic_extraction_v9"
    value["parameters"]["properties"]["protocol"]["enum"] = [PROTOCOL]
    return value


def extraction_instructions():
    return previous.extraction_instructions().replace("record_semantic_extraction_v8", "record_semantic_extraction_v9") + (
        " Role classification r is DIFFERENT from verification/authorization. "
        "r=configuration_value means the human is requesting an assignment, explicit retention, current-resource selection "
        "or compatible-template proposal as the agent's configuration. It remains an UNVERIFIED model claim until the human confirms. "
        "Lack of human confirmation does NOT mean unresolved. "
        "r=example_data means content is only an example, quoted task data or illustration, not a configuration instruction. "
        "r=unresolved means genuinely ambiguous whether that content is a configuration instruction; "
        "choose clarify with an actual question. "
        "Never combine decision=extract with example_data/unresolved. Never pretend ambiguity is resolved merely to propose. "
        "For an unambiguous explicit configuration request, use configuration_value while all authorization/verification flags stay false."
    )


def bind_untrusted_extraction(bundle, extraction, *, baseline=None, baseline_config=None, context=None):
    binding._require(
        type(extraction) is dict and set(extraction) == ROOT_KEYS and extraction.get("protocol") == PROTOCOL,
        "Explicit v9 role-policy envelope required",
    )
    # JSON object key order carries no semantic meaning. Freeze a deterministic
    # mapping before the older binder derives ordered evidence arrays. Preserve
    # the actual received wire separately; never sort source text or value lists.
    derived = json.loads(sources.canonical({**deepcopy(extraction), "protocol": previous.PROTOCOL}))
    result = previous.bind_untrusted_extraction(bundle, derived, baseline=baseline, context=context)
    return {
        **result,
        "protocol": PROTOCOL,
        "original_wire": deepcopy(extraction),
        "source_wire_digest": sources.digest(extraction),
        "derived_v8_wire": derived,
        "derived_v8_wire_digest": sources.digest(derived),
        "derived_v8_is_model_output": False,
        "role_policy": "configuration-request-is-unverified-role-claim-v1",
        "object_key_policy": "canonical-json-object-keys-before-expansion-v1",
        "contract_revision": CONTRACT_REVISION,
    }


parse_model_arguments = binding.parse_model_arguments


def contract_digest():
    return sources.digest(
        {
            "protocol": PROTOCOL,
            "contract_revision": CONTRACT_REVISION,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "unchanged_compact_contract": previous.contract_digest(),
        }
    )
