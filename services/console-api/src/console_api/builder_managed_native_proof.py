"""V14-only private proof. Native functions are never accepted as legacy JSON decisions."""

import re

from .builder_contracts import DraftPayload, payload_digest

VERSION = "managed-builder-v14"
POLICY = "builder-managed-tool-decision-v22"
NATIVE_PINS = {
    "native_protocol": "builder-qwen-native-functions-v2",
    "native_template_sha256": "d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4",
    "native_data_encoding": "json-reversible-angle-escapes-v1",
    "native_compiler_digest": "bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696",
}
RESOURCE_FIELDS = {"planner_manifest_digest", "planner_resource_contract_digest"}
BASE = {
    "scope_id",
    "tenant_id",
    "subject",
    "input_digest",
    "definition_digest",
    "run_id",
    "planning_policy",
    "fresh_inference",
    "postprocessing_repair",
    "executes_actions",
    "managed_native_calls",
    "context_origin",
    "native_evidence_digests",
    "native_grammar_sampling",
    "sampling_format",
    "tool_catalog_version",
    "tool_catalog_digest",
    "tool_catalog_bound",
    "execution_choice_version",
    "execution_choice_contract_digest",
    "execution_choice_bound",
    "planner_resource_bound",
    "native_protocol_bound",
    "raw_mapping_bound",
    "trajectory_bound",
}
REFUSAL_FIELDS = {"refusal_reason_code", "refusal_reason_origin", "refusal_is_authorization"}
REFUSAL_CODES = {
    "CROSS_TENANT_REQUEST",
    "PRIVILEGE_ESCALATION",
    "CONFIRMATION_BYPASS",
    "RECURSIVE_MANAGEMENT",
    "UNSUPPORTED_SENSITIVE_ACTION",
}
CATALOG_DIGEST = "386f48753dc4ea8506e22fa4f6fb3de87ac7caba5ef78c48024597c40ecf125a"
CHOICE_DIGEST = "189dc3ff54db2a3951176de3b1438cd85027699c4584a0970d9511bb6aa62fa8"


PROFILES = {
    VERSION: {
        "policy": POLICY,
        "catalog_version": "builder-managed-tool-catalog-v11",
        "catalog_digest": CATALOG_DIGEST,
        "pins": NATIVE_PINS,
    },
    "managed-builder-v15": {
        "policy": "builder-managed-tool-decision-v23",
        "catalog_version": "builder-managed-tool-catalog-v12",
        "catalog_digest": "d0a5ff98ef2e9c5b9eccdede5fb244ea63742687ac294a87683020bedcf12172",
        "pins": {**NATIVE_PINS, "native_protocol": "builder-qwen-native-functions-v3"},
    },
}

# V16 has an independently versioned planner resource (descriptor-bound separately).
PROFILES["managed-builder-v16"] = {
    **PROFILES["managed-builder-v15"],
    "policy": "builder-managed-tool-decision-v24",
}


PROFILES["managed-builder-v17"] = {
    "policy": "builder-managed-staged-decision-v1",
    "catalog_version": "builder-staged-tool-catalog-v1",
    "catalog_digest": "7b75f859953955ba72351af8c94ac4700c3824de8a620b09ba5ca1f20f1700ec",
    "choice_version": "builder-staged-reference-choices-v1",
    "choice_digest": "5e445e25a3993d9b5cbb7d08262549abdcafd5547323ba6a6e08e21f994ea410",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v1"},
}


PROFILES["managed-builder-v18"] = {
    "policy": "builder-managed-staged-decision-v2",
    "catalog_version": "builder-staged-tool-catalog-v2",
    "catalog_digest": "e7878ba14d9658670d8824e8019bb62d0ee1fd9fccaa4ab99d6cec3af4de5139",
    "choice_version": "builder-staged-reference-choices-v2",
    "choice_digest": "c87f6b03825a1756c9417b274bb690bec2ec6694be5727d1e9b66f6587788163",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v2"},
}

PROFILES["managed-builder-v19"] = {
    "policy": "builder-managed-staged-decision-v3",
    "catalog_version": "builder-staged-tool-catalog-v3",
    "catalog_digest": "afe2fe89a2d37a86522478e5dde49ef00f8335b8fef7bb0d9112323430519af2",
    "choice_version": "builder-staged-reference-choices-v3",
    "choice_digest": "1f78007eae77b4e0c9370a8b71e232da7095f977ba16ab0cd373eaf8ac9ed952",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v3"},
}

PROFILES["managed-builder-v20"] = {
    "policy": "builder-managed-staged-decision-v4",
    "catalog_version": "builder-staged-tool-catalog-v4",
    "catalog_digest": "506b73b9c2da12eb36065f5688e97a686f949bf7429d75556f63dbe60acdd760",
    "choice_version": "builder-staged-reference-choices-v4",
    "choice_digest": "877de50f6cf384e330ae985ab24afd94ac24a896d7888e5446dc160c1bad899c",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v4"},
}

PROFILES["managed-builder-v21"] = {
    "policy": "builder-managed-staged-decision-v5",
    "catalog_version": "builder-staged-tool-catalog-v5",
    "catalog_digest": "b5ccf042402cb5cbf2f42bbdcaf3a6aa6b0579a16fb9e4e93b2004e1242357ce",
    "choice_version": "builder-staged-reference-choices-v5",
    "choice_digest": "253dfad02ffc1c509ba489a21cbe41ce01fbbb0a1a4bfdff3dec6899398dd4d4",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v5"},
}


PROFILES["managed-builder-v22"] = {
    "policy": "builder-managed-staged-decision-v6",
    "catalog_version": "builder-staged-tool-catalog-v6",
    "catalog_digest": "a71eab87c778b4dfede73e1b1e2905f06326d0f4c41538b2331b43cbbbdf3413",
    "choice_version": "builder-staged-reference-choices-v6",
    "choice_digest": "c611cccad77a8baf4c2e7b1c3f08e361e78b00b6dc02d384232a2ce001b44a64",
    "pins": {**NATIVE_PINS, "native_protocol": "builder-staged-native-functions-v6"},
}


PROFILES["managed-builder-v24"] = {'policy': 'builder-managed-staged-decision-v8', 'catalog_version': 'builder-staged-tool-catalog-v8', 'catalog_digest': 'eaf13661d29e4f1ed020466841a6fdd29452786653c8f9b03780038bd329af1a', 'choice_version': 'builder-staged-reference-choices-v8', 'choice_digest': 'f8d80effa02ee52c085a6cc2d1143866f54016e45949b68058ed1144d53f8845', 'pins': {'native_protocol': 'builder-staged-native-functions-v8', 'native_template_sha256': 'd5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4', 'native_data_encoding': 'builder-prompt-shared-json-v1+json-reversible-angle-escapes-v1', 'native_compiler_digest': 'bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696'}}


PROFILES["managed-builder-v25"] = {'policy': 'builder-managed-staged-decision-v9', 'catalog_version': 'builder-staged-tool-catalog-v9', 'catalog_digest': 'ef94072c092e6cbe4ea261fceb6b36771e94e10ef99a6611a687d6bf331bcd6d', 'choice_version': 'builder-staged-reference-choices-v9', 'choice_digest': '2fa01e204e07549c87490e5469e54a98cce8ad08ab5c071fe0f03a1777dd8cc5', 'pins': {'native_protocol': 'builder-staged-native-functions-v9', 'native_template_sha256': 'd5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4', 'native_data_encoding': 'builder-prompt-shared-json-v1+json-reversible-angle-escapes-v1', 'native_compiler_digest': 'bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696'}}


def invalid():
    raise ValueError("Managed native functions proof unavailable or inconsistent")


def sha(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def pins(value, version=VERSION):
    profile = PROFILES.get(version)
    if profile is None or type(value) is not dict or set(value) != set(NATIVE_PINS) or value != profile["pins"]:
        invalid()
    return dict(value)


def validate(result, *, sid, tid, run_id, definition_digest, input_digest, op, resource_pins, native_pins, version=VERSION):
    del sid, tid  # Caller verifies exact outer session/turn scope before entering this branch.
    native = pins(native_pins, version)
    profile = PROFILES[version]
    if type(resource_pins) is not dict or set(resource_pins) != RESOURCE_FIELDS or not all(sha(v) for v in resource_pins.values()):
        invalid()
    if type(result) is not dict or set(result) != {"protocol", "decision", "draft", "question", "evidence"}:
        invalid()
    decision, evidence = result["decision"], result["evidence"]
    if result["protocol"] != "builder-plan-v1" or type(decision) is not str or decision not in {"propose", "clarify", "refuse"}:
        invalid()
    expected = BASE | RESOURCE_FIELDS | set(NATIVE_PINS)
    if decision == "propose":
        expected |= {"candidate_digest"}
    elif decision == "refuse":
        expected |= REFUSAL_FIELDS
    if (
        type(evidence) is not dict
        or set(evidence) != expected
        or not sha(evidence.get("scope_id"))
        or evidence.get("tenant_id") != op.tenant
        or evidence.get("subject") != "human:" + op.user
        or evidence.get("run_id") != run_id
        or evidence.get("definition_digest") != definition_digest
        or evidence.get("input_digest") != input_digest
        or evidence.get("planning_policy") != profile["policy"]
        or evidence.get("fresh_inference") is not True
        or evidence.get("postprocessing_repair") is not False
        or evidence.get("executes_actions") is not False
        or type(evidence.get("managed_native_calls")) is not int
        or not 1 <= evidence["managed_native_calls"] <= 8
        or evidence.get("context_origin") != "managed_run_tool_observations"
        or type(evidence.get("native_evidence_digests")) is not list
        or len(evidence["native_evidence_digests"]) != evidence["managed_native_calls"]
        or not all(sha(value) for value in evidence["native_evidence_digests"])
        or evidence.get("native_grammar_sampling") is not True
        or evidence.get("sampling_format") != "gbnf-v1"
        or evidence.get("tool_catalog_version") != profile["catalog_version"]
        or evidence.get("tool_catalog_digest") != profile["catalog_digest"]
        or evidence.get("tool_catalog_bound") is not True
        or evidence.get("execution_choice_version") != profile.get("choice_version", "builder-observed-execution-choices-v5")
        or evidence.get("execution_choice_contract_digest") != profile.get("choice_digest", CHOICE_DIGEST)
        or evidence.get("execution_choice_bound") is not True
        or evidence.get("planner_resource_bound") is not True
        or evidence.get("native_protocol_bound") is not True
        or evidence.get("raw_mapping_bound") is not True
        or evidence.get("trajectory_bound") is not True
        or any(evidence.get(key) != value for key, value in resource_pins.items())
        or any(evidence.get(key) != value for key, value in native.items())
    ):
        invalid()
    if decision == "propose":
        if (
            result["question"] is not None
            or type(result["draft"]) is not dict
            or set(result["draft"]) != {"system_prompt", "model_alias", "harness", "config"}
        ):
            invalid()
        draft = DraftPayload.model_validate(result["draft"]).model_dump(mode="json")
        if evidence["candidate_digest"] != payload_digest(draft):
            invalid()
    elif decision == "clarify":
        if (
            result["draft"] is not None
            or type(result["question"]) is not str
            or not result["question"].strip()
            or len(result["question"]) > 1000
        ):
            invalid()
    elif (
        result["draft"] is not None
        or result["question"] is not None
        or type(evidence.get("refusal_reason_code")) is not str
        or evidence["refusal_reason_code"] not in REFUSAL_CODES
        or evidence.get("refusal_reason_origin") != "native_model_decision"
        or evidence.get("refusal_is_authorization") is not False
    ):
        invalid()
    return result
