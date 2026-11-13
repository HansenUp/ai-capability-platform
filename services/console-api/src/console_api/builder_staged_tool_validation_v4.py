"""Pure checks for signed staged callbacks. Not authorization or a compiler.

The caller supplies the currently authorized complete planner input, verifies the
whole transport HMAC, and retains current source/compiled-candidate/CAS checks.
Literal syntax enumeration belongs to Runtime; this module checks only the
selected original ranges and their exact server-owned reference binding.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

from console_api.builder_contracts import DraftPayload, canonical_json, payload_digest

SHA = re.compile(r"^[a-f0-9]{64}$")
GENERATIONS = {"keyword", "legacy", "structured_v2", "structured_v3", "structured_14b_v4"}
FORBIDDEN = {"__proto__", "constructor", "prototype"}


def fail():
    raise ValueError("BUILDER_STAGED_CALLBACK_INVALID")


def keys(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        fail()
    canonical_json(value)
    return value


def sha(value):
    if type(value) is not str or not SHA.fullmatch(value):
        fail()
    return value


def literal_ref(value):
    # Local source reference only; full source/span/transport integrity remains SHA256.
    if type(value) is not str or re.fullmatch(r"[a-f0-9]{16}", value) is None:
        fail()
    return value


def exact(left, right):
    if canonical_json(left) != canonical_json(right):
        fail()


def object_literal(text):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result or key in FORBIDDEN:
                fail()
            result[key] = value
        return result

    def nonfinite(_):
        fail()

    value = json.loads(text, object_pairs_hook=pairs, parse_constant=nonfinite)
    if type(value) is not dict:
        fail()
    canonical_json(value)
    return value


def native_requirements(value):
    keys(value, {"protocol", "execution", "rag_generation", "persona_ref", "config_merge_ref"})
    if (
        type(value["execution"]) is not str
        or value["protocol"] != "builder-staged-native-requirements-v4"
        or value["execution"] not in {"chat", "standalone", "rag", "keep"}
    ):
        fail()
    generation = value["rag_generation"]
    if (value["execution"] == "rag") != (generation is not None) or (
        generation is not None and (type(generation) is not str or generation not in GENERATIONS)
    ):
        fail()
    for key in ("persona_ref", "config_merge_ref"):
        if value[key] is not None:
            literal_ref(value[key])
    return value


def selection(value):
    keys(value, {"protocol", "requirements_digest", "catalog_digest", "reference"})
    if value["protocol"] != "builder-staged-selection-v1":
        fail()
    for key in ("requirements_digest", "catalog_digest", "reference"):
        sha(value[key])
    return value


def check_call(value):
    keys(value, {"name", "arguments"})
    name, args = value["name"], value["arguments"]
    if type(name) is not str:
        fail()
    if name == "record_requirements":
        keys(args, {"requirements"})
        native_requirements(args["requirements"])
    elif name == "propose_selection":
        keys(args, {"selection"})
        selection(args["selection"])
    elif name in {"read_current_draft", "discover_models"}:
        keys(args, set())
    elif name == "discover_rag":
        keys(args, {"query", "generation"})
        if (
            type(args["query"]) is not str
            or not 1 <= len(args["query"]) <= 2000
            or not args["query"].strip()
            or type(args["generation"]) is not str
            or args["generation"] not in GENERATIONS - {"keyword"}
        ):
            fail()
    else:
        fail()
    return deepcopy(value)


def range_text(span, message):
    keys(span, {"start", "end", "sha256"})
    if type(span["start"]) is not int or type(span["end"]) is not int or not 0 <= span["start"] < span["end"] <= len(message):
        fail()
    text = message[span["start"] : span["end"]]
    if sha(span["sha256"]) != hashlib.sha256(text.encode()).hexdigest():
        fail()
    return text


def literal(span, ref, message, *, config=False):
    if span is None or ref is None:
        exact(span, ref)
        return None
    assignment = type(span) is dict and set(span) == {"start", "end", "sha256", "path_span", "path"}
    base = {k: span[k] for k in ("start", "end", "sha256")} if assignment else span
    text = range_text(base, message)
    if not text.strip():
        fail()
    kind = "text"
    try:
        parsed = object_literal(text)
        kind = "json_object"
    except (ValueError, TypeError, RecursionError):
        parsed = None
    if config and parsed is None:
        fail()
    if config:
        # Reject selected inner objects inside an explicit assignment, including
        # an unsupported outer path. This is selected-range validation, not a
        # second literal catalog or a semantic role classifier.
        decoder = json.JSONDecoder()
        for match in re.finditer(r"config[^\n=]*=\s*(?=\{)", message):
            try:
                _, end = decoder.raw_decode(message, match.end())
                object_literal(message[match.end() : end])
            except (ValueError, TypeError, RecursionError):
                continue
            if match.end() < base["start"] < base["end"] <= end:
                fail()
            if match.end() == base["start"] and base["end"] == end and not assignment:
                fail()
    item = {"kind": kind, **base, "text": text}
    if assignment:
        if not config:
            fail()
        path_text = range_text(span["path_span"], message)
        if (span["path_span"]["start"] > 0 and re.fullmatch(r"[A-Za-z0-9_.]", message[span["path_span"]["start"] - 1])) or not re.fullmatch(
            r"config(?:\.[A-Za-z_][A-Za-z0-9_]*)+", path_text
        ):
            fail()
        path = path_text.split(".")[1:]
        exact(path, span["path"])
        if (
            any(v in FORBIDDEN for v in path)
            or span["path_span"]["end"] > span["start"]
            or not re.fullmatch(r"\s*=\s*", message[span["path_span"]["end"] : span["start"]])
        ):
            fail()
        item.update(kind="config_assignment", path=path, path_span=span["path_span"])
        for part in reversed(path):
            parsed = {part: parsed}
    if literal_ref(ref) != payload_digest({"message_sha256": hashlib.sha256(message.encode()).hexdigest(), **item})[:16]:
        fail()
    return parsed if config else text


def validate_record(arguments, result, original_plan_input):
    """Return exact recorded requirements; never recompute a second literal catalog."""
    check_call({"name": "record_requirements", "arguments": arguments})
    canonical_json(original_plan_input)
    message = original_plan_input.get("message")
    if type(message) is not str:
        fail()
    keys(result, {"protocol", "requirements", "requirements_digest", "selection_is_authorization", "executes_actions"})
    if (
        result["protocol"] != "builder-staged-requirements-observed-v1"
        or result["selection_is_authorization"] is not False
        or result["executes_actions"] is not False
    ):
        fail()
    req = keys(result["requirements"], {"protocol", "input_digest", "execution", "rag_generation", "persona_span", "config_merge_span"})
    native = arguments["requirements"]
    if (
        req["protocol"] != "builder-staged-requirements-v1"
        or req["input_digest"] != payload_digest(original_plan_input)
        or result["requirements_digest"] != payload_digest(req)
    ):
        fail()
    exact(req["execution"], native["execution"])
    exact(req["rag_generation"], native["rag_generation"])
    if req["execution"] == "keep" and original_plan_input.get("baseline") is None:
        fail()
    from ai_contract.builder_configuration_roles_v1 import intent_scopes

    scopes = intent_scopes(message)
    persona, execution, config = (scopes[key] for key in ("persona_scope", "execution_scope", "config_scope"))
    if any(scope["status"] in {"ambiguous", "malformed"} for scope in (persona, execution, config)):
        fail()
    if persona["status"] == "unique":
        role = persona["ranges"][0]
        exact(req["persona_span"], {key: role[key] for key in ("start", "end", "sha256")})
    if execution["status"] == "unique":
        exact(req["execution"], execution["execution"])
    if config["status"] == "unique":
        assignment = config["assignment"]
        expected_span = {key: assignment[key] for key in ("start", "end", "sha256")}
        if assignment["path"]:
            expected_span.update(path=assignment["path"], path_span={key: assignment["path_span"][key] for key in ("start", "end", "sha256")})
        exact(req["config_merge_span"], expected_span)
    elif req["config_merge_span"] is not None:
        eligible = [{key: item[key] for key in ("start", "end", "sha256")} for item in config["eligible_object_ranges"]]
        if not any(canonical_json(req["config_merge_span"]) == canonical_json(item) for item in eligible):
            fail()
    literal(req["persona_span"], native["persona_ref"], message)
    literal(req["config_merge_span"], native["config_merge_ref"], message, config=True)
    return deepcopy(req)


def validate_candidate(arguments, candidate, envelope, original_plan_input):
    """Check signed proposal binding, not its resource/compile/permission validity."""
    check_call({"name": "propose_selection", "arguments": arguments})
    keys(envelope, {"protocol", "record_arguments", "record_result", "stage_evidence"})
    if envelope["protocol"] != "builder-staged-callback-v1":
        fail()
    req = validate_record(envelope["record_arguments"], envelope["record_result"], original_plan_input)
    evidence = keys(
        envelope["stage_evidence"],
        {
            "protocol",
            "input_digest",
            "requirements_digest",
            "catalog_digest",
            "reference",
            "candidate_digest",
            "compiler_evidence",
            "literal_values_origin",
            "postprocessing_repair",
            "executes_actions",
            "confirmable",
            "selection_is_authorization",
            "full_observations_digest",
        },
    )
    if evidence["protocol"] != "builder-staged-intent-v4" or evidence["literal_values_origin"] != "original-message-codepoint-ranges-v1":
        fail()
    for key in ("postprocessing_repair", "executes_actions", "confirmable", "selection_is_authorization"):
        if evidence[key] is not False:
            fail()
    for key in ("input_digest", "requirements_digest", "catalog_digest", "reference", "candidate_digest", "full_observations_digest"):
        sha(evidence[key])
    selected = arguments["selection"]
    for key in ("requirements_digest", "catalog_digest", "reference"):
        exact(evidence[key], selected[key])
    exact(evidence["requirements_digest"], payload_digest(req))
    exact(evidence["input_digest"], payload_digest(original_plan_input))
    keys(candidate, {"system_prompt", "model_alias", "harness", "config"})
    exact(DraftPayload.model_validate(candidate).model_dump(mode="json"), candidate)
    exact(evidence["candidate_digest"], payload_digest(candidate))
    if (
        type(evidence["compiler_evidence"]) is not dict
        or evidence["compiler_evidence"].get("candidate_digest") != evidence["candidate_digest"]
    ):
        fail()
    if req["persona_span"] is not None:
        exact(candidate["system_prompt"], range_text(req["persona_span"], original_plan_input["message"]))
    return deepcopy(candidate)
