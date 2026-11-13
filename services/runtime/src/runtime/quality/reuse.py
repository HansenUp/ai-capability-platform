"""Read-only reuse preflight; never replaces actual regression or release checks."""

from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.quality import common, datasets, regression, report, source_contracts, tool_configuration, tool_evidence
from runtime.rag import generation_policy as generation
from runtime.rag import quality as rag_quality
from runtime.rag import retrieval
from runtime.state import db


def _retrieval_evidence(payload: dict[str, Any]) -> dict[str, Any]:
    # Generation changes schema/algorithm and adds model output, while the
    # remaining retrieval ranking, citations and source fingerprints stay bound.
    return {
        key: value
        for key, value in payload.items()
        if key not in {"schema", "algorithm", "answer_sha256", "generation", "quality_evaluation"}
    }


def compare_case(
    case: dict[str, Any], result: retrieval.RetrievalResult | None, system_prompt: str, semantic_policy: dict[str, Any] | None
) -> list[str]:
    """Compare immutable baselines to recomputed retrieval without generating text."""
    prior = case.get("rag_evidence")
    if result is None:
        return ["EXECUTION_PROFILE_CHANGED"] if prior is not None else []
    if not isinstance(prior, dict):
        return ["EXECUTION_PROFILE_CHANGED"]
    current = rag_quality.metadata(result.payload())
    reasons = []
    if _retrieval_evidence(prior) != _retrieval_evidence(current):
        reasons.append("RAG_SOURCE_OR_RETRIEVAL_CHANGED")
    config = result.reference.generation
    old_generation = prior.get("generation")
    if config is None:
        if prior.get("schema") != current.get("schema") or prior.get("algorithm") != current.get("algorithm"):
            reasons.append("EXECUTION_PROFILE_CHANGED")
    elif not isinstance(old_generation, dict):
        reasons.append("EXECUTION_PROFILE_CHANGED")
    else:
        module = generation.module_for(result.reference)
        if module.SCHEMA in {"local-generative-rag-v5", "local-generative-rag-v6", "local-generative-rag-v7"}:
            try:
                if module.SCHEMA == "local-generative-rag-v7":
                    rag_quality.validate_v4_generation(prior)
                elif module.SCHEMA == "local-generative-rag-v6":
                    rag_quality.validate_v3_generation(prior)
                else:
                    rag_quality.validate_v2_generation(prior)
            except HTTPException:
                reasons.append("GENERATION_EVIDENCE_INVALID")
            if prior.get("schema") != module.SCHEMA or prior.get("algorithm") != module.ALGORITHM:
                reasons.append("EXECUTION_PROFILE_CHANGED")
            if (
                old_generation.get("policy") != module.POLICY
                or old_generation.get("generation_contract") != module.POLICY
                or old_generation.get("template_version") != module.TEMPLATE_VERSION
            ):
                reasons.append("GENERATION_POLICY_OR_TEMPLATE_CHANGED")
            if old_generation.get("source_binding_sha256") != module.source_binding(result):
                reasons.append("RAG_SOURCE_OR_RETRIEVAL_CHANGED")
            if old_generation.get("model_manifest") != generation.validate_reference(result.reference):
                reasons.append("GENERATION_MODEL_CHANGED")
        elif old_generation.get("policy") is not None or prior.get("schema") in {
            "local-generative-rag-v5",
            "local-generative-rag-v6",
            "local-generative-rag-v7",
        }:
            reasons.append("EXECUTION_PROFILE_CHANGED")
        if old_generation.get("model_digest") != config.model_digest:
            reasons.append("GENERATION_MODEL_CHANGED")
        if old_generation.get("prompt_version") != module.PROMPT_VERSION or old_generation.get("prompt_sha256") != retrieval.digest(
            generation.prompt_for(result, str(case["input"]), system_prompt)
        ):
            reasons.append("GENERATION_PROMPT_CHANGED")
        expected_evaluation = config.evaluation.model_dump() if config.evaluation else None
        if old_generation.get("evaluation") != expected_evaluation:
            reasons.append("EVALUATION_MODEL_OR_POLICY_CHANGED")
        assessment = prior.get("quality_evaluation")
        if semantic_policy is not None:
            if not isinstance(assessment, dict) or assessment.get("policy_digest") != semantic_policy.get("policy_digest"):
                reasons.append("EVALUATION_MODEL_OR_POLICY_CHANGED")
        elif assessment is not None:
            reasons.append("EVALUATION_MODEL_OR_POLICY_CHANGED")
    return sorted(set(reasons))


async def inspect(session: AsyncSession, dataset_id: str, agent_version: str, principal: Principal) -> dict[str, Any]:
    row = await datasets.owned(session, dataset_id, principal)
    agent = await common.authorize_agent(session, principal, row.agent_id, agent_version)
    result: dict[str, Any] = {
        "schema": "quality-dataset-compatibility-v1",
        "dataset_id": row.dataset_id,
        "agent_id": row.agent_id,
        "agent_version": agent.version,
        "dataset_digest": row.dataset_digest,
        "config_digest": common.config_digest(agent),
        "snapshot_digest": common.snapshot_digest(agent),
        "policy_digest": None,
        "status": "unavailable",
        "compatible": False,
        "case_count": len(row.frozen_cases) if isinstance(row.frozen_cases, list) else 0,
        "compatible_cases": 0,
        "reason_codes": [],
        "cases": [],
        "next_action": "resolve_unavailable",
    }
    if row.state != "frozen" or not isinstance(row.frozen_cases, list) or not row.frozen_cases:
        result["reason_codes"] = ["FROZEN_DATASET_REQUIRED"]
        return result
    if len(row.frozen_cases) > 100 or any(
        not isinstance(case, dict)
        or not isinstance(case.get("case_id"), str)
        or not isinstance(case.get("input"), str)
        or not isinstance(case.get("expected_output"), str)
        for case in row.frozen_cases
    ):
        result["reason_codes"] = ["DATASET_EVIDENCE_INVALID"]
        return result
    try:
        valid_digest = datasets.frozen_digest(row, row.frozen_cases) == row.dataset_digest
    except (ValueError, TypeError):
        valid_digest = False
    if not valid_digest or len({case["case_id"] for case in row.frozen_cases}) != len(row.frozen_cases):
        result["reason_codes"] = ["DATASET_EVIDENCE_INVALID"]
        return result
    try:
        regression.bounded(agent)
        result["policy_digest"] = common.digest(report.policy(agent, row.frozen_cases))
        semantic_policy = rag_quality.assessment_policy(agent)
        reference = retrieval.config_of(agent.config)
        document: Any = None
        chunks: list[Any] = []
        if reference is not None:
            if (
                os.environ.get("RUNTIME_SYNTHETIC_RAG") != "1"
                or auth.settings.runtime_env != "dev"
                or db.engine.url.get_backend_name() != "sqlite"
                or not auth.settings.auth_required
            ):
                raise HTTPException(409, "RAG quality local profile unavailable")
            from runtime.rag.ingestion import authorized_document, load_verified_document

            await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
            document, chunks = await load_verified_document(session, reference.document_id, reference.version, reference.sha256)
            generation.validate_reference(reference)
        # 工具兼容预检以 Run 冻结绑定为权威（与 confirmed_binding/service_binding 同一规则）：
        # 网关可达时按权威目录复算；不可达时保持原 LOCAL_TOOLS 回退路径。只复算一次，逐用例比较。
        expected_tools: dict[str, Any] | None = None
        tools_drift = False
        for case in row.frozen_cases:
            retrieved = retrieval.search_document(document, chunks, reference, case["input"]) if reference else None
            reasons = compare_case(case, retrieved, agent.system_prompt, semantic_policy)
            await source_contracts.recheck_case(session, agent, principal, case, tenant_id=principal.tenant_id, subject=principal.subject)
            if ("tool_evidence" in case) != tool_evidence.enabled(agent):
                reasons.append("EXECUTION_PROFILE_CHANGED")
            elif "tool_evidence" in case:
                if not isinstance(case["tool_evidence"], dict):
                    raise HTTPException(409, "tool baseline evidence invalid")
                if expected_tools is None and not tools_drift:
                    try:
                        expected_tools, _ = await tool_evidence.preflight_binding(
                            agent, subject=principal.subject, user_token=principal.token
                        )
                    except tool_evidence.CatalogDrift:
                        tools_drift = True
                if tools_drift or case["tool_evidence"].get("binding") != expected_tools:
                    reasons.append("TOOL_SOURCE_OR_POLICY_CHANGED")
                else:
                    await source_contracts.recheck_case(
                        session, agent, principal, case, tenant_id=principal.tenant_id, subject=principal.subject
                    )
            if "attachment_evidence" in case:
                if reference is not None or tool_evidence.enabled(agent):
                    reasons.append("EXECUTION_PROFILE_CHANGED")
                else:
                    await source_contracts.recheck_case(
                        session, agent, principal, case, tenant_id=principal.tenant_id, subject=principal.subject
                    )
            result["cases"].append({"case_id": case["case_id"], "compatible": not reasons, "reason_codes": reasons})
        if reference is not None:
            from runtime.rag import execution

            current = await execution.current_principal(agent, principal.token, principal.subject)
            async with db.SessionLocal() as fresh:
                await authorized_document(fresh, current, reference.document_id, reference.version, reference.sha256)
                await load_verified_document(fresh, reference.document_id, reference.version, reference.sha256)
            generation.validate_reference(reference)
        async with db.SessionLocal() as fresh:
            latest = await common.authorize_agent(fresh, principal, row.agent_id, agent_version)
            if common.config_digest(latest) != result["config_digest"] or common.snapshot_digest(latest) != result["snapshot_digest"]:
                raise HTTPException(409, "quality candidate changed during preflight")
        result["compatible_cases"] = sum(item["compatible"] for item in result["cases"])
        result["reason_codes"] = sorted({reason for item in result["cases"] for reason in item["reason_codes"]})
        result["compatible"] = result["compatible_cases"] == result["case_count"]
        result["status"] = "ready" if result["compatible"] else "recapture_required"
        result["next_action"] = "run_regression" if result["compatible"] else "capture_current_candidate"
    except tool_configuration.ToolConfigurationError as exc:
        result.update(status="unavailable", compatible=False, compatible_cases=0,
                      reason_codes=[exc.code], cases=[], next_action="resolve_unavailable")
    except HTTPException as exc:
        if exc.status_code in {401, 403, 404}:
            raise
        result.update(
            status="unavailable",
            compatible=False,
            compatible_cases=0,
            reason_codes=["CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE"],
            cases=[],
            next_action="resolve_unavailable",
        )
    except (retrieval.RagError, KeyError, TypeError, ValueError):
        # No source text, private model paths or exception payloads cross this API.
        result.update(
            status="unavailable",
            compatible=False,
            compatible_cases=0,
            reason_codes=["CURRENT_CANDIDATE_OR_SOURCE_UNAVAILABLE"],
            cases=[],
            next_action="resolve_unavailable",
        )
    return result
