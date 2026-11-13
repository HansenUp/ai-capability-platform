import hashlib
import json

import pytest

from runtime.execution.builder_failure import FailureCode, FailureStage, RejectedPlanEvidence, rejected_plan_evidence


def test_failure_is_nonconfirmable_and_never_returns_native_prompt_header_or_paths():
    raw = '{"decision":"propose","operations":[{"value":"Bearer private-user-token /private/model/path"}]}'
    result = rejected_plan_evidence(code="BUILDER_PATCH_CONFLICT", input_digest="a" * 64,
        raw_native=raw, inference_evidence={"model_manifest_digest": "b" * 64, "prompt_sha256": "c" * 64,
        "schema_sha256": "d" * 64, "model_selection": "qwen2.5-14b", "planning_policy": "builder-typed-patch-v3",
        "input_tokens": 1387, "output_tokens": 100, "prompt": "private prompt", "Authorization": "private header",
        "raw_output": raw, "model_operations": {"secret": "private-operation"}, "model_root": "/private/model/path"})
    value = result.model_dump(mode="json")
    text = json.dumps(value)
    assert value["state"] == "failed" and value["decision"] == "unavailable"
    assert value["confirmable"] is value["executes_actions"] is False
    assert value["raw_output_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert value["usage"] == {"input_tokens": 1387, "output_tokens": 100}
    assert value["code"] == "BUILDER_PATCH_CONFLICT" and value["failure_stage"] == "patch_compile"
    for secret in (raw, "private-user-token", "/private/", "private prompt", "private header", "private-operation"):
        assert secret not in text
    assert not {"proposal_action_id", "draft", "model_operations", "raw_output", "prompt", "headers"}.intersection(value)


def test_unavailable_metadata_is_unknown_not_zero_or_an_invented_cause():
    result = rejected_plan_evidence(code="exception /private/path Bearer token", input_digest="a" * 64)
    assert result.code == FailureCode.UNAVAILABLE and result.failure_stage == FailureStage.UNKNOWN
    assert result.usage.input_tokens is result.usage.output_tokens is None
    assert result.raw_output_sha256 is result.model_manifest_digest is None
    assert "/private" not in result.model_dump_json()


@pytest.mark.parametrize("value", [True, -1, 1.2, "10", 1000001, None])
def test_usage_cannot_smuggle_strings_boolean_or_invalid_counts(value):
    result = rejected_plan_evidence(code="BUILDER_INFERENCE_INCOMPLETE", input_digest="a" * 64,
        inference_evidence={"input_tokens": value, "output_tokens": value})
    assert result.usage.input_tokens is result.usage.output_tokens is None
    assert result.failure_stage == FailureStage.INFERENCE


def test_metadata_whitelist_rejects_paths_and_arbitrary_policy_messages():
    result = rejected_plan_evidence(code="BUILDER_PROPOSAL_UNVERIFIED", input_digest="a" * 64,
        failure_stage="/private/exception", inference_evidence={"model_manifest_digest": "credential",
        "prompt_sha256": "/private/prompt", "schema_sha256": "not-a-hash", "model_selection": "/private/model",
        "planning_policy": "Bearer token", "raw_output_sha256": "e" * 64})
    assert result.failure_stage == FailureStage.UNKNOWN
    assert result.model_selection is result.planning_policy is None
    assert result.model_manifest_digest is result.prompt_sha256 is result.schema_sha256 is None
    assert result.raw_output_sha256 == "e" * 64


def test_oversized_native_is_only_hashed_not_truncated_or_retained():
    raw = "synthetic native content " * 10000
    result = rejected_plan_evidence(code="BUILDER_OUTPUT_SCHEMA_INVALID", input_digest="a" * 64, raw_native=raw)
    assert result.raw_output_sha256 == hashlib.sha256(raw.encode()).hexdigest()
    assert len(result.model_dump_json().encode()) < 2048


def test_invalid_input_binding_and_action_fields_are_not_accepted():
    with pytest.raises(ValueError, match="verified request digest"):
        rejected_plan_evidence(code="BUILDER_PLAN_UNAVAILABLE", input_digest="foreign-request")
    with pytest.raises(ValueError):
        RejectedPlanEvidence(code=FailureCode.UNAVAILABLE, failure_stage=FailureStage.UNKNOWN,
            input_digest="a" * 64, usage={"input_tokens": None, "output_tokens": None}, proposal_action_id="must-not-confirm")
    with pytest.raises(ValueError):
        RejectedPlanEvidence(code=FailureCode.UNAVAILABLE, failure_stage=FailureStage.UNKNOWN,
            input_digest="a" * 64, usage={"input_tokens": None, "output_tokens": None}, model_selection="/private/model")
