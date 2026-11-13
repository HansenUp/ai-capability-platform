"""Verify minimal authoritative Runtime quality reports; never trust a pass flag."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, cast
from uuid import UUID

from console_api import runtime_client

SOURCE = "runtime-quality-v1"
SEMANTIC_SCOPE = "local-generative-rag-claim-entailment-citation-and-semantic-v5"
RECORD_SCOPE = "local-structured-record-scope-and-predicate-nli-v1"
TYPED_SCOPE = "local-typed-record-canonical-whole-nli-v1"
SOURCE_SCOPE = "local-readonly-tool-and-synthetic-txt-quality-v1"
LOCAL_GENERATION_SCOPE = "local-standalone-generation-reference-v1"
GOVERNED_SCOPE = "local-governed-interactive-and-synthetic-write-quality-v1"


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _result(reason: str | None, value: dict[str, Any] | None = None, unavailable: bool = False) -> dict[str, Any]:
    value = value or {}
    return {
        "status": "passed" if reason is None else "unavailable" if unavailable else "blocked",
        "reason": reason,
        "source": SOURCE,
        "passed_items": value.get("passed_count"),
        "total_items": value.get("selected_count"),
        "pass_rate": value.get("pass_rate"),
        "sample_details": None,
        "report_id": value.get("report_id"),
        "policy": value.get("policy"),
    }


def _semantic_summary(value: dict[str, Any], policy: dict[str, Any]) -> bool:
    """Verify the authoritative management aggregate, never client pass flags."""
    semantic, assessment = policy.get("faithfulness"), value.get("quality_evaluation")
    if not isinstance(semantic, dict) or not isinstance(assessment, dict):
        return False
    if semantic.get("version") in {"cited-scoped-atomic-nli-v1", "typed-record-canonical-nli-v1"}:
        rules, bounds = semantic.get("rules"), semantic.get("bounds")
        typed = semantic["version"] == "typed-record-canonical-nli-v1"
        inference = ("source-fields-only-fixed-S的R是V。-derived-premise-to-complete-semantic-claim" if typed else
                     "original-fact-line-to-original-contiguous-predicate-span-no-rewrite-no-subject-insertion")
        whole = ("all-original-whole-and-atom-candidates-audit-only-in-structured-mode" if typed else
                 "all-original-candidates-audit-only-in-structured-mode")
        if (type(semantic.get("policy_revision")) is not int or semantic["policy_revision"] != 1
                or not isinstance(rules, dict) or not isinstance(bounds, dict)
                or rules.get("mode") != "structure-before-scores;header-requires-complete-scope-proof;no-invalid-header-fallback"
                or rules.get("inference") != inference or rules.get("whole_claim") != whole
                or bounds.get("max_structured_claims") != 1 or bounds.get("max_structured_cited_sources") != 1):
            return False
        if typed and (rules.get("canonical_template") != "subject-possessive-relation-copula-source-value-stop-v1"
                      or rules.get("canonical_origins") != "every-output-codepoint-source-field-span-or-fixed-policy-grammar;never-answer-values"):
            return False
    expected_scope = (TYPED_SCOPE if semantic.get("version") == "typed-record-canonical-nli-v1" else
                      RECORD_SCOPE if semantic.get("version") == "cited-scoped-atomic-nli-v1" else SEMANTIC_SCOPE)
    if (value.get("evaluation_scope") != expected_scope or policy.get("require_all_semantic_cases_passed") is not True
            or (semantic.get("schema"), semantic.get("version")) not in {
                ("local-rag-faithfulness-evaluation-v1", "cited-claims-nli-v1"),
                ("local-rag-faithfulness-evaluation-v2", "cited-claims-nli-v2"),
                ("local-rag-scoped-atomic-evaluation-v1", "cited-scoped-atomic-nli-v1"),
                ("local-rag-typed-record-nli-evaluation-v1", "typed-record-canonical-nli-v1"),
            }
            or semantic.get("thresholds") != {"entailment_min": .8, "contradiction_max": .1, "contradiction_min": .5,
                                             "semantic_relevance_cosine_min": .35}
            or not isinstance(semantic.get("rules"), dict) or semantic["rules"].get("unknown") != "never-passes"):
        return False
    try:
        if semantic.get("policy_digest") != _digest({k: v for k, v in semantic.items() if k != "policy_digest"}):
            return False
        model = semantic["model_manifest"]
        if (not isinstance(model, dict) or model.get("manifest_digest") != semantic.get("model_digest")
                or model.get("manifest_digest") != _digest({k: v for k, v in model.items() if k != "manifest_digest"})):
            return False
    except (ValueError, KeyError, TypeError):
        return False
    selected = value.get("selected_count")
    if (assessment.get("schema") != "rag-faithfulness-report-v1" or assessment.get("policy") != semantic
            or any(type(assessment.get(key)) is not int or assessment[key] != selected
                   for key in ("selected_count", "evaluated_count", "passed_count"))):
        return False
    scores = assessment.get("minimum_scores")
    if not isinstance(scores, dict):
        return False
    for key, minimum in (("faithfulness", 1), ("citation_support", 1), ("semantic_equivalence", .8), ("semantic_relevance", .35)):
        number = scores.get(key)
        if type(number) not in {int, float}:
            return False
        numeric = cast(float, number)
        if not minimum <= numeric <= 1 or not math.isfinite(numeric):
            return False
    return True


def _source_summary(value: dict[str, Any], policy: dict[str, Any]) -> bool:
    contracts, summary = policy.get("source_contracts"), value.get("source_evaluation")
    if not isinstance(contracts, dict) or not isinstance(summary, dict):
        return False
    tools = {
        "policy": "local-readonly-tools-v1", "tools": ["ticket.get", "ticket.search"],
        "executor": "local-synthetic-no-business-effects", "risk": "read", "data_class": "public",
        "max_calls": 4, "max_json_bytes": 16384,
        "call_order": "sequential-request-decision-executing-executed-result",
        "comparison": "exact-canonical-spec-input-output-hashes",
        "authorization": "current-jwt-user-or-authoritative-owner-without-inferred-claims",
        "service_owner_acl": "explicit-identity-or-unrestricted-no-group-role-inference", "unknown": "reject",
    }
    attachments = {
        "schema": "quality-synthetic-attachments-v1", "scanner": "synthetic-only-v1", "max_files": 3,
        "max_file_bytes": 4096, "max_input_chars": 16000, "format": "UTF-8-TXT", "history": "none",
        "classification": "public-unchanged-redaction", "comparison": "exact-composed-input-and-source-registration",
        "unknown": "reject",
    }
    if (policy.get("require_all_source_cases_passed") is not True
            or value.get("evaluation_scope") != SOURCE_SCOPE
            or set(contracts) != {"tools", "attachments", "comparison", "unknown"}
            or contracts.get("comparison") != "exact-final-text-and-bound-source-evidence"
            or contracts.get("unknown") != "reject"
            or contracts.get("tools") not in (None, tools)
            or contracts.get("attachments") not in (None, attachments)):
        return False
    expected = sorted(key for key in ("tools", "attachments") if contracts.get(key) is not None)
    if (not expected or summary.get("schema") != "local-source-quality-report-v1"
            or summary.get("source_types") != expected
            or summary.get("policy_digest") != _digest(policy)):
        return False
    selected = value.get("selected_count")
    return type(selected) is int and selected > 0 and all(
        type(summary.get(key)) is int and summary[key] == selected
        for key in ("selected_count", "verified_count", "passed_count")
    )


def _local_generation_summary(value: dict[str, Any], policy: dict[str, Any]) -> bool:
    rules, summary = policy.get("local_generation"), value.get("local_generation_evaluation")
    if not isinstance(rules, dict) or not isinstance(summary, dict):
        return False
    if (
        value.get("evaluation_scope") != LOCAL_GENERATION_SCOPE
        or policy.get("require_all_local_generation_cases_passed") is not True
        or set(rules) != {"policy", "model_digest", "comparison", "unknown", "semantic_claim"}
        or rules.get("policy") != "locked-local-chat-v1"
        or not isinstance(rules.get("model_digest"), str)
        or re.fullmatch(r"[a-f0-9]{64}", rules["model_digest"]) is None
        or rules.get("comparison") != "exact-final-text-and-bound-fresh-inference"
        or rules.get("unknown") != "reject"
        or rules.get("semantic_claim") != "reference-consistency-only-not-factual-correctness"
        or summary.get("schema") != "local-standalone-generation-report-v1"
        or summary.get("policy_digest") != _digest(policy)
    ):
        return False
    selected = value.get("selected_count")
    return type(selected) is int and selected > 0 and all(
        type(summary.get(key)) is int and summary[key] == selected
        for key in ("selected_count", "verified_count", "passed_count")
    )


def _governed_summary(value: dict[str, Any], policy: dict[str, Any]) -> bool:
    contract, summary = policy.get("governed_replay"), value.get("governed_evaluation")
    if not isinstance(contract, dict) or not isinstance(summary, dict):
        return False
    interactive = {
        "schema": "quality-public-interactive-evidence-v1", "policy": "local-governed-replay-v1",
        "tool": "request_user_input", "max_interactions": 1, "max_answer_bytes": 4096, "max_answer_depth": 8,
        "classification": "public-unchanged-redaction", "replay": "fresh-run-real-pending-input-and-schema-validated-answer",
        "comparison": "exact-final-text-and-prompt-schema-answer",
        "authorization": "current-owner-or-explicit-service-owner-grant", "unknown": "reject",
    }
    writing = {
        "policy": "fresh-approved-synthetic-write-quality-v1", "tool": "ticket.close_batch",
        "execution": "existing-local-synthetic-broker", "business_effect": False, "max_calls": 1,
        "comparison": "exact-final-text-and-spec-input-output-hashes",
        "approval": "new-run-new-operation-different-human-current-permission-valid-at-execution",
        "approval_reuse": "never-copy-source-approval", "idempotency": "existing-run-scoped-operation",
        "service_owner_acl": "explicit-identity-or-unrestricted-no-inferred-claims", "unknown": "reject",
    }
    if (value.get("evaluation_scope") != GOVERNED_SCOPE or policy.get("require_all_governed_cases_passed") is not True
            or set(contract) != {"interactive", "write", "comparison", "approval_reuse", "unknown"}
            or contract.get("comparison") != "exact-final-text-and-bound-new-execution"
            or contract.get("approval_reuse") != "never-copy-source-approval" or contract.get("unknown") != "reject"):
        return False
    for key, expected in (("interactive", interactive), ("write", writing)):
        if contract[key] is not None and _digest(contract[key]) != _digest(expected):
            return False
    active = sorted(key for key in ("interactive", "write") if contract[key] is not None)
    if (len(active) != 1 or summary.get("schema") != "local-governed-replay-report-v1"
            or summary.get("source_types") != active or summary.get("policy_digest") != _digest(policy)):
        return False
    selected = value.get("selected_count")
    return type(selected) is int and selected > 0 and all(
        type(summary.get(key)) is int and summary[key] == selected
        for key in ("selected_count", "verified_count", "passed_count")
    )


async def evaluate(
    agent_id: str, version: str, reference: str | None, *, tenant: str, user: str, expected_config_digest: str
) -> dict[str, Any]:
    if not reference or not reference.startswith("quality:"):
        return _result("formal quality reference required")
    try:
        identifier = str(UUID(reference.removeprefix("quality:")))
        if reference != "quality:" + identifier:
            return _result("formal quality reference invalid")
    except ValueError:
        return _result("formal quality reference invalid")
    try:
        value = await runtime_client.call(
            "GET", "/admin/quality/reports/" + identifier, user=user, tenant=tenant, params={"tenant_id": tenant}
        )
    except (runtime_client.RuntimeSyncError, ValueError, TypeError):
        # Invalid JSON or a non-object upstream body is unavailable evidence, not a server error.
        return _result("formal quality source unavailable", unavailable=True)
    binding, policy = value.get("binding"), value.get("policy")
    if not isinstance(binding, dict) or not isinstance(policy, dict):
        return _result("formal quality source malformed", unavailable=True)
    expected = {
        "tenant_id": tenant,
        "agent_id": agent_id,
        "agent_version": version,
        "config_digest": expected_config_digest,
        "evaluator_version": "quality-exact-text-v1",
    }
    if (
        value.get("source") != SOURCE
        or value.get("report_id") != reference
        or any(binding.get(key) != item for key, item in expected.items())
        or any(
            not isinstance(binding.get(key), str) or re.fullmatch(r"[a-f0-9]{64}", binding[key]) is None
            for key in ("config_digest", "snapshot_digest", "dataset_digest", "policy_digest")
        )
    ):
        return _result("formal quality source binding mismatch")
    try:
        if binding["policy_digest"] != _digest(policy):
            return _result("formal quality policy binding mismatch")
    except (ValueError, TypeError):
        return _result("formal quality policy malformed", unavailable=True)
    scope = policy.get("scope")
    if (policy.get("evaluator_version") != "quality-exact-text-v1"
            or not isinstance(scope, str)
            or scope not in {"model-free-public-exact-text", SEMANTIC_SCOPE, RECORD_SCOPE, TYPED_SCOPE, SOURCE_SCOPE,
                             LOCAL_GENERATION_SCOPE, GOVERNED_SCOPE}
            or (scope in {SEMANTIC_SCOPE, RECORD_SCOPE, TYPED_SCOPE} and not _semantic_summary(value, policy))
            or (scope == SOURCE_SCOPE and not _source_summary(value, policy))
            or (scope == LOCAL_GENERATION_SCOPE and not _local_generation_summary(value, policy))
            or (scope == GOVERNED_SCOPE and not _governed_summary(value, policy))):
        return _result("formal quality policy unsupported")
    selected, verified, passed = (value.get(key) for key in ("selected_count", "verified_count", "passed_count"))
    rate, minimum, threshold = value.get("pass_rate"), policy.get("min_items"), policy.get("min_pass_rate")
    if not all(type(item) is int for item in (selected, verified, passed, minimum)) or any(
        type(item) not in (int, float) for item in (rate, threshold)
    ):
        return _result("formal quality evidence incomplete or below policy")
    selected, verified, passed, minimum = (cast(int, item) for item in (selected, verified, passed, minimum))
    rate, threshold = cast(float, rate), cast(float, threshold)
    if (
        not 0 < minimum <= selected <= 100
        or not 0 <= passed <= verified == selected
        or not 0 <= rate <= 1
        or not 0 <= threshold <= 1
        or not math.isfinite(rate)
        or not math.isfinite(threshold)
        or not 0 <= threshold <= 1
        or rate != passed / selected
        or rate < threshold
    ):
        return _result("formal quality evidence incomplete or below policy")
    if value.get("publish_eligible") is not True or value.get("status") != "COMPLETED" or value.get("reasons") != []:
        return _result("formal quality gate rejected")
    return _result(None, value)
