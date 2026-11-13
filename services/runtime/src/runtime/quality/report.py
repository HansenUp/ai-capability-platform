"""Recomputed, fail-closed release evidence for bounded formal quality runs."""

from __future__ import annotations

import math
import os
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api.auth import Principal
from runtime.quality import common, datasets, governed_replay, local_generation, source_contracts
from runtime.rag.quality import assessment_policy, evaluation_config, evaluation_scope
from runtime.state.db import AgentVersion

SOURCE = "runtime-quality-v1"


def policy(agent: AgentVersion | None = None, cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The caller cannot supply or lower release thresholds."""
    try:
        count = int(os.environ.get("QUALITY_MIN_ITEMS", os.environ.get("EVAL_MIN_ITEMS", "30")))
        rate = float(os.environ.get("QUALITY_MIN_PASS_RATE", os.environ.get("EVAL_MIN_PASS_RATE", "0.8")))
    except (ValueError, OverflowError):
        raise HTTPException(503, "quality policy unavailable") from None
    if count < 1 or count > 100 or not math.isfinite(rate) or not 0 <= rate <= 1:
        raise HTTPException(503, "quality policy unavailable")
    value = {
        "evaluator_version": datasets.EVALUATOR_VERSION,
        "min_items": count,
        "min_pass_rate": rate,
        "scope": "model-free-public-exact-text",
    }
    governed = governed_replay.rules(agent)
    if governed is not None:
        value.update(scope=governed_replay.SCOPE, governed_replay=governed, require_all_governed_cases_passed=True)
    local = local_generation.rules(agent) if agent is not None else None
    if local is not None:
        value.update(scope=local_generation.SCOPE, local_generation=local, require_all_local_generation_cases_passed=True)
    semantic = assessment_policy(agent)
    if semantic is not None:
        value.update(scope=evaluation_scope(agent), faithfulness=semantic, require_all_semantic_cases_passed=True)
    sources = source_contracts.rules(agent, cases)
    if sources is not None:
        if semantic is not None:
            raise HTTPException(409, "combined semantic and tool/attachment quality is unsupported")
        value.update(scope=source_contracts.SCOPE, source_contracts=sources, require_all_source_cases_passed=True)
    return value


def reference_id(reference: str | None) -> str | None:
    if not reference or not reference.startswith("quality:"):
        return None
    try:
        identifier = str(UUID(reference.removeprefix("quality:")))
    except (ValueError, AttributeError):
        return None
    return identifier if reference == "quality:" + identifier else None


async def _owner_access(session: AsyncSession, row: Any, principal: Principal | None) -> bool:
    """Admin summaries cannot impersonate current group/role membership.

    A current end-user request can use verified claims. Service-side release
    checks require an explicit identity grant or an unrestricted Agent ACL.
    """
    from runtime.api import agent_access

    if principal is not None:
        return await agent_access.allowed(row.agent_id, principal)
    if not agent_access.enabled():
        return True
    access = await session.scalar(
        select(agent_access.AgentAccess).where(
            agent_access.AgentAccess.tenant_id == row.tenant_id, agent_access.AgentAccess.agent_id == row.agent_id
        )
    )
    if access is None or not (access.groups or access.roles or access.allowlist):
        return True
    identities = {row.subject, row.subject.removeprefix("human:")}
    return bool(identities.intersection(access.allowlist))


async def build(session: AsyncSession, row: Any, agent: AgentVersion | None = None, principal: Principal | None = None) -> dict[str, Any]:
    from runtime.quality import regression

    reasons: list[str] = []
    binding = row.binding if isinstance(row.binding, dict) else {}
    agent = agent or await session.scalar(
        select(AgentVersion).where(
            AgentVersion.tenant_id == row.tenant_id, AgentVersion.agent_id == row.agent_id, AgentVersion.version == row.agent_version
        )
    )
    strict = evaluation_config(agent) is not None
    dataset = await session.get(datasets.QualityDataset, row.dataset_id, populate_existing=True)
    try:
        rules = policy(agent, dataset.frozen_cases if dataset else None)
    except HTTPException:
        if not strict:
            raise
        # An unavailable semantic policy is explicit blocked evidence, never the
        # old permissive numeric policy and never a cached eligible report.
        rules = {"scope": evaluation_scope(agent), "faithfulness": {"status": "unavailable"},
                 "min_items": 1, "min_pass_rate": 1.0, "require_all_semantic_cases_passed": True}
        reasons.append("SEMANTIC_POLICY_OR_MODEL_UNAVAILABLE")
    expected = {
        "tenant_id": row.tenant_id,
        "owner": row.subject,
        "agent_id": row.agent_id,
        "agent_version": row.agent_version,
        "dataset_id": row.dataset_id,
        "evaluator_version": datasets.EVALUATOR_VERSION,
        "policy_digest": common.digest(rules),
    }
    if any(binding.get(key) != value for key, value in expected.items()):
        reasons.append("REPORT_BINDING_MISMATCH")
    if (
        agent is None
        or agent.tenant_id != row.tenant_id
        or agent.agent_id != row.agent_id
        or agent.version != row.agent_version
        or agent.status != "published"
        or binding.get("config_digest") != common.config_digest(agent)
        or binding.get("snapshot_digest") != common.snapshot_digest(agent)
    ):
        reasons.append("EXECUTION_SNAPSHOT_CHANGED")
    if (
        dataset is None
        or dataset.tenant_id != row.tenant_id
        or dataset.subject != row.subject
        or dataset.agent_id != row.agent_id
        or dataset.state != "frozen"
        or not dataset.frozen_cases
        or binding.get("dataset_revision") != dataset.revision
        or binding.get("dataset_digest") != dataset.dataset_digest
        or datasets.frozen_digest(dataset, dataset.frozen_cases) != dataset.dataset_digest
    ):
        reasons.append("DATASET_BINDING_MISMATCH")
    if not await _owner_access(session, row, principal):
        reasons.append("CURRENT_OWNER_AUTHORIZATION_UNVERIFIABLE")
    if agent is not None and agent.rollout_percent == 0:
        from runtime.api.rollout import in_allowlist

        if not in_allowlist(agent, row.subject):
            reasons.append("CURRENT_CANDIDATE_AUTHORIZATION_REVOKED")
    evidence = await regression.evidence(session, row, principal)
    summary = evidence.get("summary", {})
    selected, verified, passed = (summary.get(key) for key in ("selected_count", "verified_count", "passed_count"))
    valid_counts = (
        all(type(value) is int and value >= 0 for value in (selected, verified, passed)) and selected > 0 and passed <= verified <= selected
    )
    if not valid_counts:
        reasons.append("EVIDENCE_COUNTS_INVALID")
        selected = len(dataset.frozen_cases or []) if dataset is not None else 0
        verified = passed = 0
    if evidence.get("status") != "COMPLETED":
        reasons.append("REGRESSION_NOT_COMPLETED")
    if verified != selected:
        reasons.append("EVIDENCE_INCOMPLETE")
    if selected < rules["min_items"]:
        reasons.append("INSUFFICIENT_CASES")
    rate = passed / selected if selected and verified == selected else None
    if rate is None or rate < rules["min_pass_rate"]:
        reasons.append("PASS_RATE_BELOW_POLICY")
    if rules.get("require_all_governed_cases_passed") is True and (selected != verified or selected != passed):
        reasons.append("GOVERNED_CASES_NOT_ALL_PASSED")
    if rules.get("require_all_local_generation_cases_passed") is True and (selected != verified or selected != passed):
        reasons.append("LOCAL_GENERATION_CASES_NOT_ALL_PASSED")
    if rules.get("require_all_source_cases_passed") is True and (selected != verified or selected != passed):
        reasons.append("SOURCE_CASES_NOT_ALL_PASSED")
    reasons += [reason for reason in evidence.get("reasons", []) if isinstance(reason, str) and reason not in reasons]
    quality_evaluation: dict[str, Any] | None = None
    if strict:
        cases = [
            {key: item.get(key) for key in ("case_id", "run_id", "verdict", "quality_evaluation")}
            for item in evidence.get("children", [])
        ]
        assessed = [item["quality_evaluation"] for item in cases if isinstance(item.get("quality_evaluation"), dict)]
        semantic_passed = sum(item.get("passed") is True and item.get("status") == "passed" for item in assessed)
        if len(assessed) != selected or semantic_passed != selected:
            reasons.append("FAITHFULNESS_CASES_NOT_ALL_PASSED")
        minima: dict[str, float | None] = {}
        for key in ("faithfulness", "citation_support", "semantic_equivalence", "semantic_relevance"):
            values = [item.get("scores", {}).get(key) for item in assessed]
            minima[key] = min(values) if values and all(type(v) in {int, float} and math.isfinite(v) for v in values) else None
        quality_evaluation = {
            "schema": "rag-faithfulness-report-v1", "policy": rules.get("faithfulness"),
            "selected_count": selected, "evaluated_count": len(assessed), "passed_count": semantic_passed,
            "minimum_scores": minima, "cases": cases,
        }
    eligible = not reasons
    source_evaluation = None
    if rules.get("require_all_source_cases_passed") is True:
        source_evaluation = {
            "schema": "local-source-quality-report-v1",
            "source_types": source_contracts.types(agent, dataset.frozen_cases if dataset else None),
            "selected_count": selected,
            "verified_count": verified,
            "passed_count": passed,
            "policy_digest": common.digest(rules),
            "cases": [
                {key: child[key] for key in ("case_id", "run_id", "verdict", "tool_evidence", "attachment_evidence") if key in child}
                for child in evidence.get("children", [])
            ],
        }
    local_evaluation = None
    if rules.get("require_all_local_generation_cases_passed") is True:
        local_evaluation = {"schema": "local-standalone-generation-report-v1", "selected_count": selected,
                            "verified_count": verified, "passed_count": passed, "policy_digest": common.digest(rules),
                            "cases": [{key: child[key] for key in ("case_id", "run_id", "verdict", "local_generation_evidence")
                                       if key in child} for child in evidence.get("children", [])]}
    governed_evaluation = None
    if rules.get("require_all_governed_cases_passed") is True:
        governed_evaluation = {
            "schema": "local-governed-replay-report-v1", "source_types": governed_replay.types(agent),
            "selected_count": selected, "verified_count": verified, "passed_count": passed, "policy_digest": common.digest(rules),
            "cases": [{key: child[key] for key in ("case_id", "run_id", "verdict", *governed_replay.FIELDS) if key in child}
                      for child in evidence.get("children", [])],
        }
    return {
        "report_id": "quality:" + row.regression_id,
        "source": SOURCE,
        "evaluation_scope": (governed_replay.SCOPE if governed_evaluation else local_generation.SCOPE if local_evaluation else
                             source_contracts.SCOPE if source_evaluation else evaluation_scope(agent)),
        "regression_id": row.regression_id,
        "binding": binding,
        "status": evidence.get("status", row.status),
        "gate_status": "passed" if eligible else "blocked",
        "selected_count": selected,
        "verified_count": verified,
        "passed_count": passed,
        "pass_rate": rate,
        "publish_eligible": eligible,
        "reasons": reasons,
        "policy": rules,
        "checked_at": datetime.now(UTC).isoformat(),
        **({"quality_evaluation": quality_evaluation} if strict else {}),
        **({"source_evaluation": source_evaluation} if source_evaluation else {}),
        **({"local_generation_evaluation": local_evaluation} if local_evaluation else {}),
        **({"governed_evaluation": governed_evaluation} if governed_evaluation else {}),
    }


def management_summary(value: dict[str, Any]) -> dict[str, Any]:
    """Exclude owner, source/child Run IDs, case IDs and all captured text."""
    keys = (
        "tenant_id",
        "agent_id",
        "agent_version",
        "config_digest",
        "snapshot_digest",
        "dataset_digest",
        "dataset_revision",
        "evaluator_version",
        "policy_digest",
    )
    return {
        key: value[key]
        for key in (
            "report_id",
            "source",
            "status",
            "gate_status",
            "selected_count",
            "verified_count",
            "passed_count",
            "pass_rate",
            "publish_eligible",
            "reasons",
            "policy",
            "checked_at",
        )
    } | {"binding": {key: value["binding"].get(key) for key in keys}, "evaluation_scope": value.get("evaluation_scope")} | (
        {"quality_evaluation": {key: item for key, item in value["quality_evaluation"].items() if key != "cases"}}
        if isinstance(value.get("quality_evaluation"), dict) else {}
    ) | (
        {"source_evaluation": {key: item for key, item in value["source_evaluation"].items() if key != "cases"}}
        if isinstance(value.get("source_evaluation"), dict) else {}
    ) | (
        {"local_generation_evaluation": {key: item for key, item in value["local_generation_evaluation"].items() if key != "cases"}}
        if isinstance(value.get("local_generation_evaluation"), dict) else {}
    ) | (
        {"governed_evaluation": {key: item for key, item in value["governed_evaluation"].items() if key != "cases"}}
        if isinstance(value.get("governed_evaluation"), dict) else {}
    )


async def check_release(session: AsyncSession, agent: AgentVersion, reference: str | None) -> str | None:
    from runtime.quality.regression import QualityRegression

    identifier = reference_id(reference)
    if identifier is None:
        return "formal quality reference required"
    row = await session.get(QualityRegression, identifier, populate_existing=True)
    if row is None or row.tenant_id != agent.tenant_id or row.agent_id != agent.agent_id or row.agent_version != agent.version:
        return "formal quality evidence unavailable or binding mismatch"
    try:
        value = await build(session, row, agent)
    except HTTPException:
        return "formal quality evidence unavailable"
    return None if value["publish_eligible"] else "formal quality gate rejected: " + ",".join(value["reasons"])
