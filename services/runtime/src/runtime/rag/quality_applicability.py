"""Pure v1 applicability diagnostics, never an evaluator or release permission.

Counts use the unchanged cited-claims-nli-v1 parser. Input, answers and reports
are not repaired, shortened, resegmented or re-evaluated by this module.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from runtime.rag import faithfulness

PROTOCOL = "builder-rag-quality-applicability-v1"
PARSER_VERSION = "sentence-and-bounded-conjunction-clauses-with-sentence-citations-v1"
Reason = Literal[
    "INPUT_OUTSIDE_BOUNDED_POLICY",
    "ANSWER_NO_CLAIMS",
    "ANSWER_CLAIM_LIMIT_EXCEEDED",
    "REFERENCE_NO_CLAIMS",
    "REFERENCE_CLAIM_LIMIT_EXCEEDED",
    "QUESTION_MULTI_INTENT_UNSUPPORTED",
    "QUESTION_TARGET_UNSUPPORTED",
    "ANSWER_TARGET_NOT_DETECTED",
]
Recovery = Literal["inspect_original_answer_and_report", "new_debug_explicit", "narrow_question_explicit", "edit_reference_explicit"]


EVALUATION_FIELDS = frozenset(
    {
        "schema",
        "model_digest",
        "policy_digest",
        "status",
        "passed",
        "answer_sha256",
        "query_sha256",
        "reference_sha256",
        "claims",
        "semantic_reference",
        "scores",
        "relevance",
        "reason_codes",
    }
)
EVALUATION_REASONS = frozenset(
    {
        "AMBIGUOUS_SUBJECT_REQUIRES_REVIEW",
        "CLAIMS_OUTSIDE_BOUND",
        "CLAIM_CITATION_MISSING_OR_INVALID",
        "INPUT_OUTSIDE_BOUNDED_POLICY",
        "INSTRUCTION_LIKE_CLAIM",
        "NLI_CONTRADICTION",
        "NLI_UNSUPPORTED",
        "NLI_UNKNOWN",
        "NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND",
        "PAIR_BUDGET_EXCEEDED",
        "POLARITY_NOT_LITERAL_SUPPORT",
        "QUANTITY_OR_UNIT_UNSUPPORTED",
        "QUESTION_RELEVANCE_OR_TARGET_UNSUPPORTED",
        "QUESTION_RELEVANCE_UNAVAILABLE",
        "QUESTION_SUBJECT_NOT_LITERAL_SUPPORT",
        "REFERENCE_CLAIMS_OUTSIDE_BOUND",
        "REFERENCE_SEMANTICS_NOT_BIDIRECTIONALLY_SUPPORTED",
        "SOURCE_CONFLICT_REQUIRES_REVIEW",
        "SOURCE_HASH_OR_BOUND_INVALID",
        "SOURCE_SENTENCES_OUTSIDE_BOUND",
        "SYNTHETIC_ENTITY_UNSUPPORTED",
    }
)


class QualityBinding(BaseModel):
    """Authoritative source/report identity supplied by the currently owned API.

    An old evaluator JSON has no principal fields. Both bindings must therefore
    come from actual source/Run/report records, never from the model or caller.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    tenant_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=7, max_length=256, pattern=r"^human:.+$")
    agent_id: str = Field(min_length=1, max_length=128)
    agent_version: str = Field(min_length=1, max_length=32)
    source_run_id: str = Field(min_length=1, max_length=128)
    source_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    evaluation_model_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    evaluation_policy_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    regression_id: str | None = Field(default=None, min_length=1, max_length=128)
    report_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Applicability(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    protocol: Literal["builder-rag-quality-applicability-v1"] = PROTOCOL
    policy_version: Literal["cited-claims-nli-v1"] = faithfulness.POLICY_VERSION
    claim_parser_version: Literal["sentence-and-bounded-conjunction-clauses-with-sentence-citations-v1"] = PARSER_VERSION
    inspection_scope: Literal["v1-claim-count-and-question-target-only"] = "v1-claim-count-and-question-target-only"
    status: Literal["applicable_not_evaluated", "unsupported", "invalid_input"]
    question_target: Literal["duration", "cost", "feature", "unsupported", "unsupported_multi_intent", "not_parsed"]
    answer_claim_count: int | None = Field(ge=0, le=2000)
    reference_claim_count: int | None = Field(ge=0, le=2000)
    max_claims: Literal[8] = 8
    answer_sha256: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    query_sha256: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    reference_sha256: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    reason_codes: tuple[Reason, ...]
    recovery_actions: tuple[Recovery, ...]
    evaluation_status: Literal["not_evaluated", "passed", "failed", "unknown"] = "not_evaluated"
    evaluation_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    binding: QualityBinding | None = None
    binding_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    evaluation_reason_codes: tuple[str, ...] = ()
    passed: Literal[False] = False
    release_authorized: Literal[False] = False
    executes_actions: Literal[False] = False
    diagnosis_is_authorization: Literal[False] = False

    @field_validator("passed", "release_authorized", "executes_actions", "diagnosis_is_authorization", mode="before")
    @classmethod
    def literal_false(cls, value):
        if value is not False:
            raise ValueError("Applicability cannot grant permission")
        return value

    @field_validator("max_claims", mode="before")
    @classmethod
    def exact_v1_limit(cls, value):
        if type(value) is not int or value != 8:
            raise ValueError("Unchanged v1 claim limit required")
        return value


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def inspect_inputs(*, query: str, answer: str, expected_answer: str | None = None) -> Applicability:
    """Inspect only deterministic v1 bounds; eligible does not mean NLI passed.

    Deliberately reuses the v1 implementation, including its conservative
    multi-intent heuristic. This adds explanations, not composite-QA support.
    No embedding, NLI, model/catalog verification, I/O or authorization occurs.
    """
    raw = {
        "answer_sha256": _sha(answer) if isinstance(answer, str) else None,
        "query_sha256": _sha(query) if isinstance(query, str) else None,
        "reference_sha256": _sha(expected_answer) if isinstance(expected_answer, str) else None,
    }
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 4000
        or not isinstance(answer, str)
        or not answer.strip()
        or len(answer) > 2000
        or expected_answer is not None
        and (not isinstance(expected_answer, str) or not expected_answer.strip() or len(expected_answer) > 2000)
    ):
        return Applicability(
            status="invalid_input",
            question_target="not_parsed",
            answer_claim_count=None,
            reference_claim_count=None,
            reason_codes=("INPUT_OUTSIDE_BOUNDED_POLICY",),
            recovery_actions=("inspect_original_answer_and_report", "new_debug_explicit"),
            **raw,
        )
    claims = faithfulness._claims(answer)
    reference_claims = faithfulness._claims(expected_answer) if expected_answer is not None else None
    target, target_present = faithfulness._question_target(query, answer)
    reasons: list[Reason] = []
    recovery: list[Recovery] = ["inspect_original_answer_and_report"]
    if not claims:
        reasons.append("ANSWER_NO_CLAIMS")
    elif len(claims) > faithfulness.MAX_CLAIMS:
        reasons.append("ANSWER_CLAIM_LIMIT_EXCEEDED")
    if reference_claims is not None:
        if not reference_claims:
            reasons.append("REFERENCE_NO_CLAIMS")
        elif len(reference_claims) > faithfulness.MAX_CLAIMS:
            reasons.append("REFERENCE_CLAIM_LIMIT_EXCEEDED")
    if target == "unsupported_multi_intent":
        reasons.append("QUESTION_MULTI_INTENT_UNSUPPORTED")
        recovery.append("narrow_question_explicit")
    elif target == "unsupported":
        reasons.append("QUESTION_TARGET_UNSUPPORTED")
        recovery.append("narrow_question_explicit")
    elif not target_present:
        reasons.append("ANSWER_TARGET_NOT_DETECTED")
    if any(reason.startswith("ANSWER_") for reason in reasons):
        recovery.append("new_debug_explicit")
    if any(reason.startswith("REFERENCE_") for reason in reasons):
        recovery.append("edit_reference_explicit")
    return Applicability(
        status="unsupported" if reasons else "applicable_not_evaluated",
        question_target=target,
        answer_claim_count=len(claims),
        reference_claim_count=len(reference_claims) if reference_claims is not None else None,
        reason_codes=tuple(reasons),
        recovery_actions=tuple(recovery) if reasons else (),
        **raw,
    )


def explain_result(
    evaluation: dict[str, Any],
    *,
    source_binding: QualityBinding,
    current_binding: QualityBinding,
    query: str,
    answer: str,
    expected_answer: str | None = None,
    policy_version: str = faithfulness.POLICY_VERSION,
) -> Applicability:
    """Bind a diagnosis to the exact existing v1 result without changing it.

    Caller still owns source/Run/report authorization. The digest is evidence of
    this result's bytes, never permission to consume a report or publish.
    """
    if (
        not isinstance(source_binding, QualityBinding)
        or not isinstance(current_binding, QualityBinding)
        or source_binding != current_binding
    ):
        raise ValueError("Quality diagnostic source binding changed")
    diagnosis = inspect_inputs(query=query, answer=answer, expected_answer=expected_answer)
    try:
        canonical = _canonical(evaluation)
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("Quality diagnostic result binding invalid") from None
    expected_hashes = {key: getattr(diagnosis, key) for key in ("answer_sha256", "query_sha256", "reference_sha256")}
    if (
        policy_version != faithfulness.POLICY_VERSION
        or not isinstance(evaluation, dict)
        or len(canonical) > 262144
        or not set(evaluation).issubset(EVALUATION_FIELDS)
        or evaluation.get("schema") != faithfulness.SCHEMA
        or evaluation.get("model_digest") != current_binding.evaluation_model_digest
        or evaluation.get("policy_digest") != current_binding.evaluation_policy_digest
        or any(evaluation.get(key) != value for key, value in expected_hashes.items())
        or any(
            not isinstance(evaluation.get(key), str) or not re.fullmatch(r"[a-f0-9]{64}", evaluation[key])
            for key in ("model_digest", "policy_digest")
        )
        or evaluation.get("status") not in {"passed", "failed", "unknown"}
        or type(evaluation.get("passed")) is not bool
        or evaluation["passed"] != (evaluation["status"] == "passed")
        or not isinstance(evaluation.get("reason_codes"), list)
        or len(evaluation["reason_codes"]) > 64
        or any(not isinstance(code, str) or code not in EVALUATION_REASONS for code in evaluation["reason_codes"])
    ):
        raise ValueError("Quality diagnostic result binding invalid")
    if evaluation["passed"] and diagnosis.status != "applicable_not_evaluated":
        raise ValueError("Quality result contradicts v1 applicability bounds")
    # Existing broad reasons remain verbatim; new deterministic reasons are in
    # a separate field and never masquerade as an original historical verdict.
    return diagnosis.model_copy(
        update={
            "evaluation_status": evaluation["status"],
            "evaluation_digest": hashlib.sha256(canonical).hexdigest(),
            "binding": source_binding,
            "binding_digest": hashlib.sha256(_canonical(source_binding.model_dump(mode="json"))).hexdigest(),
            "evaluation_reason_codes": tuple(evaluation["reason_codes"]),
        }
    )
