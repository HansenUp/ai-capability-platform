"""Synthetic signed-payload validation: no HTTP, model, tokenizer or permissions."""

import hashlib
from copy import deepcopy

import pytest

from console_api import builder_staged_tool_validation as v


def vector(assignment=False):
    text = '{"flag":true,"count":2,"ratio":1.5,"empty":null}'
    message = ("config.x_alpha = " if assignment else "") + text
    original = {"message": message, "history": [], "baseline": None, "capabilities": None}
    start = message.index("{")
    span = {"start": start, "end": len(message), "sha256": hashlib.sha256(text.encode()).hexdigest()}
    item = {"kind": "json_object", **span, "text": text}
    if assignment:
        path_text = "config.x_alpha"
        path_span = {"start": 0, "end": len(path_text), "sha256": hashlib.sha256(path_text.encode()).hexdigest()}
        span.update(path_span=path_span, path=["x_alpha"])
        item.update(kind="config_assignment", path_span=path_span, path=["x_alpha"])
    ref = v.payload_digest({"message_sha256": hashlib.sha256(message.encode()).hexdigest(), **item})
    args = {
        "requirements": {
            "protocol": "builder-staged-native-requirements-v1",
            "execution": "chat",
            "rag_generation": None,
            "persona_ref": None,
            "config_merge_ref": ref,
        }
    }
    req = {
        "protocol": "builder-staged-requirements-v1",
        "input_digest": v.payload_digest(original),
        "execution": "chat",
        "rag_generation": None,
        "persona_span": None,
        "config_merge_span": span,
    }
    result = {
        "protocol": "builder-staged-requirements-observed-v1",
        "requirements": req,
        "requirements_digest": v.payload_digest(req),
        "selection_is_authorization": False,
        "executes_actions": False,
    }
    return args, result, original


@pytest.mark.parametrize("assignment", [False, True])
def test_record_literal_binding_without_reenumerating_catalog(assignment):
    args, result, original = vector(assignment)
    assert v.validate_record(args, result, original) == result["requirements"]
    frozen = deepcopy((args, result, original))
    v.validate_record(args, result, original)
    assert frozen == (args, result, original)


@pytest.mark.parametrize("change", ["input", "ref", "span_bool", "path", "flag_int", "extra", "unknown_generation"])
def test_changed_original_or_typed_alias_or_reference_rejected(change):
    args, result, original = vector(True)
    if change == "input":
        original["history"] = [{"role": "user", "content": "changed"}]
    if change == "ref":
        args["requirements"]["config_merge_ref"] = "a" * 64
    if change == "span_bool":
        result["requirements"]["config_merge_span"]["start"] = True
    if change == "path":
        result["requirements"]["config_merge_span"]["path"] = ["flatten"]
    if change == "flag_int":
        result["selection_is_authorization"] = 0
    if change == "extra":
        result["extra"] = None
    if change == "unknown_generation":
        args["requirements"]["rag_generation"] = "auto"
    # Recomputed enclosing digest must not rescue invalid inner typed/source binding.
    result["requirements_digest"] = v.payload_digest(result["requirements"])
    with pytest.raises(ValueError):
        v.validate_record(args, result, original)


def proposal():
    args, record, original = vector(True)
    candidate = {
        "system_prompt": "",
        "model_alias": "default-chat",
        "harness": None,
        "config": {"tools": [], "x_alpha": {"flag": True, "count": 2, "ratio": 1.5, "empty": None}},
    }
    selected = {
        "protocol": "builder-staged-selection-v1",
        "requirements_digest": record["requirements_digest"],
        "catalog_digest": "a" * 64,
        "reference": "b" * 64,
    }
    proof = {
        "protocol": "builder-staged-intent-v1",
        "input_digest": v.payload_digest(original),
        "requirements_digest": record["requirements_digest"],
        "catalog_digest": "a" * 64,
        "reference": "b" * 64,
        "candidate_digest": v.payload_digest(candidate),
        "compiler_evidence": {"candidate_digest": v.payload_digest(candidate)},
        "literal_values_origin": "original-message-codepoint-ranges-v1",
        "postprocessing_repair": False,
        "executes_actions": False,
        "confirmable": False,
        "selection_is_authorization": False,
        "full_observations_digest": "c" * 64,
    }
    envelope = {"protocol": "builder-staged-callback-v1", "record_arguments": args, "record_result": record, "stage_evidence": proof}
    return {"selection": selected}, candidate, envelope, original


def test_candidate_scope_digest_binding_is_not_permission_or_compile_authorization():
    args, candidate, envelope, original = proposal()
    assert v.validate_candidate(args, candidate, envelope, original) == candidate


@pytest.mark.parametrize("field", ["reference", "requirements_digest", "candidate_digest", "input_digest", "full_observations_digest"])
def test_candidate_proof_tamper(field):
    args, candidate, envelope, original = proposal()
    envelope["stage_evidence"][field] = "bad" if field == "full_observations_digest" else "f" * 64
    with pytest.raises(ValueError):
        v.validate_candidate(args, candidate, envelope, original)


@pytest.mark.parametrize(
    "call",
    [
        {"name": "save", "arguments": {}},
        {"name": "propose_intent", "arguments": {}},
        {"name": "discover_rag", "arguments": {"query": "x", "generation": None}},
        {"name": "read_current_draft", "arguments": {"extra": 1}},
    ],
)
def test_unknown_and_legacy_calls_fail_closed(call):
    with pytest.raises(ValueError):
        v.check_call(call)


@pytest.mark.parametrize("path", ['config["x_alpha"]', "config.__proto__"])
def test_explicit_rejected_assignment_inner_ref_cannot_flatten(path):
    args, record, original = vector()
    original["message"] = path + ' = {"outer":{"safe":true}}'
    message = original["message"]
    text = '{"safe":true}'
    start = message.index(text)
    span = {"start": start, "end": start + len(text), "sha256": hashlib.sha256(text.encode()).hexdigest()}
    ref = v.payload_digest({"message_sha256": hashlib.sha256(message.encode()).hexdigest(), "kind": "json_object", **span, "text": text})
    args["requirements"]["config_merge_ref"] = ref
    record["requirements"].update(config_merge_span=span, input_digest=v.payload_digest(original))
    record["requirements_digest"] = v.payload_digest(record["requirements"])
    with pytest.raises(ValueError):
        v.validate_record(args, record, original)


@pytest.mark.parametrize("prefix", ["保留", "中文。", " "])
def test_selected_assignment_with_chinese_prefix_stays_bound(prefix):
    args, record, original = vector(True)
    original["message"] = prefix + original["message"]
    part = record["requirements"]["config_merge_span"]
    part["start"] += len(prefix)
    part["end"] += len(prefix)
    part["path_span"]["start"] += len(prefix)
    part["path_span"]["end"] += len(prefix)
    item = {"kind": "config_assignment", **part, "text": original["message"][part["start"] : part["end"]]}
    args["requirements"]["config_merge_ref"] = v.payload_digest(
        {"message_sha256": hashlib.sha256(original["message"].encode()).hexdigest(), **item}
    )
    record["requirements"]["input_digest"] = v.payload_digest(original)
    record["requirements_digest"] = v.payload_digest(record["requirements"])
    assert v.validate_record(args, record, original) == record["requirements"]


@pytest.mark.parametrize("prefix", ["foo", "prefix_", "root."])
def test_forged_config_path_span_cannot_hide_ascii_prefix(prefix):
    args, record, original = vector(True)
    original["message"] = prefix + original["message"]
    part = record["requirements"]["config_merge_span"]
    part["start"] += len(prefix)
    part["end"] += len(prefix)
    part["path_span"]["start"] += len(prefix)
    part["path_span"]["end"] += len(prefix)
    item = {"kind": "config_assignment", **part, "text": original["message"][part["start"] : part["end"]]}
    args["requirements"]["config_merge_ref"] = v.payload_digest(
        {"message_sha256": hashlib.sha256(original["message"].encode()).hexdigest(), **item}
    )
    record["requirements"]["input_digest"] = v.payload_digest(original)
    record["requirements_digest"] = v.payload_digest(record["requirements"])
    with pytest.raises(ValueError):
        v.validate_record(args, record, original)
