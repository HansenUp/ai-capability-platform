"""Small failure receipts, without model text, prompts, credentials or actions.

This module does not infer, persist, authorize or repair a proposal. The API must
bind its input digest to the verified human request; Console keeps state failed.
Native text remains only in explicitly authorized local evaluation evidence.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FailureCode(StrEnum):
    UNAVAILABLE = "BUILDER_PLAN_UNAVAILABLE"
    MODEL_SELECTION = "BUILDER_MODEL_SELECTION_INVALID"
    MODEL_UNAVAILABLE = "BUILDER_MODEL_UNAVAILABLE"
    POLICY = "BUILDER_POLICY_INVALID"
    TOKENIZATION = "BUILDER_TOKENIZATION_FAILED"
    CONTEXT = "BUILDER_CONTEXT_EXCEEDED"
    INCOMPLETE = "BUILDER_INFERENCE_INCOMPLETE"
    TIMEOUT = "BUILDER_INFERENCE_TIMEOUT"
    CANCELLED = "BUILDER_INFERENCE_CANCELLED"
    OUTPUT_SCHEMA = "BUILDER_OUTPUT_SCHEMA_INVALID"
    PATCH_INVALID = "BUILDER_PATCH_INVALID"
    PATCH_CONFLICT = "BUILDER_PATCH_CONFLICT"
    UNVERIFIED = "BUILDER_PROPOSAL_UNVERIFIED"


class FailureStage(StrEnum):
    UNKNOWN = "unknown"
    MODEL = "model_verification"
    POLICY = "policy_validation"
    TOKENIZATION = "tokenization"
    CONTEXT = "context_budget"
    INFERENCE = "inference"
    OUTPUT = "output_schema"
    PATCH = "patch_compile"
    CAPABILITY = "capability_guard"


STAGES = {FailureCode.MODEL_SELECTION: FailureStage.MODEL, FailureCode.MODEL_UNAVAILABLE: FailureStage.MODEL,
    FailureCode.POLICY: FailureStage.POLICY, FailureCode.TOKENIZATION: FailureStage.TOKENIZATION,
    FailureCode.CONTEXT: FailureStage.CONTEXT, FailureCode.INCOMPLETE: FailureStage.INFERENCE,
    FailureCode.TIMEOUT: FailureStage.INFERENCE, FailureCode.CANCELLED: FailureStage.INFERENCE,
    FailureCode.OUTPUT_SCHEMA: FailureStage.OUTPUT, FailureCode.PATCH_INVALID: FailureStage.PATCH,
    FailureCode.PATCH_CONFLICT: FailureStage.PATCH, FailureCode.UNVERIFIED: FailureStage.CAPABILITY}
SELECTIONS = {"legacy-0.5b", "qwen2.5-7b", "qwen2.5-14b"}
POLICIES = {"full-snapshot-v1", "builder-typed-patch-v1", "builder-typed-patch-v2", "builder-typed-patch-v3", "builder-typed-patch-v4", "builder-typed-patch-v5", "builder-declarative-intent-v6", "builder-declarative-intent-v7", "builder-declarative-intent-v8"}


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    input_tokens: int | None = Field(default=None, ge=0, le=1000000)
    output_tokens: int | None = Field(default=None, ge=0, le=1000000)


class RejectedPlanEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    protocol: Literal["builder-rejected-plan-evidence-v1"] = "builder-rejected-plan-evidence-v1"
    state: Literal["failed"] = "failed"
    decision: Literal["unavailable"] = "unavailable"
    confirmable: Literal[False] = False
    executes_actions: Literal[False] = False
    code: FailureCode
    failure_stage: FailureStage
    input_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    model_manifest_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    prompt_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    schema_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    raw_output_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    model_selection: Literal["legacy-0.5b", "qwen2.5-7b", "qwen2.5-14b"] | None = None
    planning_policy: Literal["full-snapshot-v1", "builder-typed-patch-v1", "builder-typed-patch-v2", "builder-typed-patch-v3", "builder-typed-patch-v4", "builder-typed-patch-v5", "builder-declarative-intent-v6", "builder-declarative-intent-v7", "builder-declarative-intent-v8"] | None = None
    usage: Usage


def _sha(value: Any) -> str | None:
    return value if type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) else None


def _count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value <= 1000000 else None


def rejected_plan_evidence(*, code: str, input_digest: str, inference_evidence: Mapping[str, Any] | None = None,
                           failure_stage: str | None = None, raw_native: str | None = None) -> RejectedPlanEvidence:
    """Whitelist trusted metadata. Never include an exception message or raw text.

    A supplied native string is only hashed, never retained in the result. Missing
    metadata stays unknown; zero usage or a specific failure cause is not invented.
    """
    if _sha(input_digest) is None:
        raise ValueError("verified request digest required")
    try:
        fixed_code = FailureCode(code)
    except (TypeError, ValueError):
        fixed_code = FailureCode.UNAVAILABLE
    try:
        stage = FailureStage(failure_stage) if failure_stage is not None else STAGES.get(fixed_code, FailureStage.UNKNOWN)
    except (TypeError, ValueError):
        stage = FailureStage.UNKNOWN
    source = inference_evidence if isinstance(inference_evidence, dict) else {}
    raw_sha = _sha(source.get("raw_output_sha256"))
    if raw_native is not None:
        if type(raw_native) is not str:
            raise ValueError("native output must be text")
        raw_sha = hashlib.sha256(raw_native.encode("utf-8")).hexdigest()
    selection, policy = source.get("model_selection"), source.get("planning_policy")
    return RejectedPlanEvidence(code=fixed_code, failure_stage=stage, input_digest=input_digest,
        model_manifest_digest=_sha(source.get("model_manifest_digest")),
        prompt_sha256=_sha(source.get("prompt_sha256")), schema_sha256=_sha(source.get("schema_sha256")),
        raw_output_sha256=raw_sha, model_selection=selection if type(selection) is str and selection in SELECTIONS else None,
        planning_policy=policy if type(policy) is str and policy in POLICIES else None,
        usage=Usage(input_tokens=_count(source.get("input_tokens")), output_tokens=_count(source.get("output_tokens"))))
