"""Recompute every authorized retrieval stage; copied answers are never RAG proof."""

from __future__ import annotations

import asyncio
import os
import re
from copy import deepcopy
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.rag import execution, retrieval
from runtime.state import db


def is_generated_schema(value: Any) -> bool:
    from runtime.rag import generation_policy

    return generation_policy.is_generated_schema(value)


def bounded(agent: db.AgentVersion) -> None:
    try:
        execution.validate_agent(agent)
    except retrieval.RagError:
        raise HTTPException(409, "unsupported synthetic RAG quality profile") from None


def evaluation_scope(agent: db.AgentVersion | None) -> str:
    """Describe evidence checks without changing the established release policy hash."""
    if agent is None or "synthetic_rag" not in (agent.config or {}):
        return "model-free-public-exact-text"
    reference = (agent.config or {}).get("synthetic_rag")
    if isinstance(reference, dict) and isinstance(reference.get("generation"), dict) and "evaluation" in reference["generation"]:
        evaluation = reference["generation"]["evaluation"]
        if isinstance(evaluation, dict) and evaluation.get("policy_version") == "typed-record-canonical-nli-v1":
            return "local-typed-record-canonical-whole-nli-v1"
        if isinstance(evaluation, dict) and evaluation.get("policy_version") == "cited-scoped-atomic-nli-v1":
            return "local-structured-record-scope-and-predicate-nli-v1"
        return "local-generative-rag-claim-entailment-citation-and-semantic-v5"
    if isinstance(reference, dict) and "generation" in reference:
        return "local-pretrained-generative-rag-cited-numeric-facts-v4"
    if isinstance(reference, dict) and "search" in reference:
        search = reference.get("search")
        if isinstance(search, dict) and "neural" in search:
            return "local-pretrained-embedding-neural-rerank-source-hash-and-exact-extractive-answer-v3"
        return "local-synthetic-extractive-vector-hybrid-rule-rerank-source-hash-and-exact-answer-v2"
    return "local-synthetic-extractive-keyword-source-hash-and-exact-answer-v1"


def metadata(payload: dict[str, Any]) -> dict[str, Any]:
    """Freeze IDs, hashes and bounded numeric stages; never corpus text or filenames.

    v2/v3 stages contain only candidate IDs, ordinals, finite scores and ranks.
    Neural model manifests and inference parameters stay bound in the v3 pipeline;
    negative cross-encoder logits are valid evidence, not a reason to drop a row.
    The complete payload has already been recomputed before this projection, so
    the pipeline digest, parameters and ordering cannot come from client claims.
    """
    return payload | {
        "citations": [{key: value for key, value in item.items() if key not in {"text", "filename"}} for item in payload["citations"]]
    }


async def expected(
    session: AsyncSession,
    agent: db.AgentVersion,
    principal: Principal | None,
    query: str,
    *,
    tenant_id: str | None = None,
    subject: str | None = None,
    generate: bool = True,
) -> retrieval.RetrievalResult | None:
    bounded(agent)
    reference = retrieval.config_of(agent.config)
    if reference is None:
        return None
    from runtime.rag.ingestion import authorized_document, load_verified_document, stored_subject_allowed

    if (
        os.environ.get("RUNTIME_SYNTHETIC_RAG") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
    ):
        raise HTTPException(409, "RAG quality local profile unavailable")
    try:
        if principal is not None:
            if principal.tenant_id != agent.tenant_id:
                raise HTTPException(404, "RAG quality source unavailable")
            await authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
        document, chunks = await load_verified_document(session, reference.document_id, reference.version, reference.sha256)
        if principal is None and (tenant_id is None or subject is None or not stored_subject_allowed(document, tenant_id, subject)):
            # Service release checks cannot infer current JWT group/role membership.
            raise HTTPException(409, "RAG quality current owner authorization unavailable")
        result = retrieval.search_document(document, chunks, reference, query)
        if reference.generation is not None:
            from runtime.rag.generation_policy import complete, validate_reference

            if generate:
                result = await complete(result, query, agent.system_prompt)
            else:
                # V2 validates the original Run's actual answer against the
                # current source and explicit native contract, never a second
                # stochastic answer generated during capture/report reads.
                validate_reference(reference)
            # Generation is an await boundary: old ORM state and an expired human
            # token must not authorize capture/report after a concurrent revoke.
            async with db.SessionLocal() as fresh:
                if principal is not None:
                    current = await execution.current_principal(agent, principal.token, principal.subject)
                    await authorized_document(fresh, current, reference.document_id, reference.version, reference.sha256)
                current_document, current_chunks = await load_verified_document(
                    fresh, reference.document_id, reference.version, reference.sha256
                )
                if principal is None and not stored_subject_allowed(current_document, str(tenant_id), str(subject)):
                    raise HTTPException(409, "RAG quality current owner authorization unavailable")
                retrieval.search_document(current_document, current_chunks, reference, query)
                validate_reference(reference)
        return result
    except retrieval.RagError:
        raise HTTPException(409, "RAG quality source invalid") from None


async def _validate_kb_run(
    session: AsyncSession,
    agent: db.AgentVersion,
    principal: Principal | None,
    query: str,
    events: list[db.RunEventRow],
    *,
    tenant_id: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    """KB-mounted run evidence: deterministic recompute over the frozen version payload, then
    the exact structural comparison of the legacy extractive branch (one rag.retrieved event
    whose payload and answer equal the recomputation). Authorization: a present principal goes
    through the full KB preflight; a service-side recompute (principal None) may not mint a JWT,
    so it verifies the stored subject against the KB ACL (subjects only, never inferring
    groups/roles — stored_subject_allowed semantics) while integrity/drift stay enforced."""
    from runtime.rag import execution as rag_execution
    from runtime.rag import kb as kb_module

    if principal is not None:
        if principal.tenant_id != agent.tenant_id:
            raise HTTPException(404, "RAG quality source unavailable")
        result = await rag_execution.kb_expected(agent, query, principal)
    else:
        reference = rag_execution.kb_reference_of(agent)
        kb_row = await session.get(kb_module.RagKb, reference.kb_id, populate_existing=True)
        if (
            kb_row is None
            or (tenant_id is not None and kb_row.tenant_id != tenant_id)
            or not kb_row.active
            or not subject
            or subject not in kb_row.subjects
        ):
            raise HTTPException(409, "knowledge base current owner authorization unavailable")
        result = await rag_execution.kb_expected(agent, query, preflight=False)
    payload = result.payload()
    retrieved = [event for event in events if event.type.startswith("rag.")]
    responses = [event for event in events if event.type == "model.response"]
    answers = [event.payload.get("text") for event in responses]
    if (
        len(retrieved) != 1
        or retrieved[0].type != "rag.retrieved"
        or retrieved[0].payload != payload
        or answers != [result.answer]
        or retrieved[0].seq >= responses[0].seq
    ):
        raise HTTPException(409, "knowledge base source or answer evidence mismatch")
    return payload


async def validate_run(
    session: AsyncSession,
    agent: db.AgentVersion,
    principal: Principal | None,
    query: str,
    events: list[db.RunEventRow],
    *,
    tenant_id: str | None = None,
    subject: str | None = None,
) -> dict[str, Any] | None:
    from runtime.rag import generation_policy

    try:
        reference = retrieval.config_of(agent.config)
        generation_schema = generation_policy.schema_for(reference) if reference is not None else None
        structured = generation_schema in {"local-generative-rag-v5", "local-generative-rag-v6", "local-generative-rag-v7"}
    except retrieval.RagError:
        raise HTTPException(409, "unsupported synthetic RAG quality profile") from None
    if reference is None:
        from runtime.rag import execution as rag_execution

        try:
            kb_mounted = rag_execution.kb_reference_of(agent) is not None
        except retrieval.RagError as exc:
            raise HTTPException(409, f"knowledge base mount invalid: {exc.code}") from exc
        if kb_mounted:  # R-KB: judge KB child runs by deterministic recompute, not blanket not_verifiable
            return await _validate_kb_run(session, agent, principal, query, events, tenant_id=tenant_id, subject=subject)
    if structured:
        result = await expected(session, agent, principal, query, tenant_id=tenant_id, subject=subject, generate=False)
    else:
        result = await expected(session, agent, principal, query, tenant_id=tenant_id, subject=subject)
    retrieved = [event for event in events if event.type.startswith("rag.")]
    if result is None:
        if retrieved:
            raise HTTPException(409, "unexpected RAG source evidence")
        return None
    payload = result.payload()
    responses = [event for event in events if event.type == "model.response"]
    answers = [event.payload.get("text") for event in responses]
    if structured:
        generation_label = {"local-generative-rag-v7": "v4", "local-generative-rag-v6": "v3"}.get(generation_schema, "v2")
        if (
            len(retrieved) != 1
            or retrieved[0].type != "rag.retrieved"
            or len(responses) != 1
            or retrieved[0].seq >= responses[0].seq
            or type(answers[0]) is not str
        ):
            raise HTTPException(409, "RAG source or answer evidence mismatch")
        payload = retrieved[0].payload
        try:
            validator = {"local-generative-rag-v7": validate_v4_run_evidence, "local-generative-rag-v6": validate_v3_run_evidence}.get(
                generation_schema, validate_v2_run_evidence
            )
            validator(payload, result, query, agent.system_prompt, answers[0])
        except (ValueError, OSError, TypeError):
            raise HTTPException(409, f"RAG {generation_label} source or answer evidence unavailable") from None
        usage = responses[0].payload.get("usage")
        generation = payload["generation"]
        if (
            type(usage) is not dict
            or any(type(usage.get(key)) is not int or usage[key] != generation[key] for key in ("input_tokens", "output_tokens"))
            or usage.get("model") != generation["model_manifest"].get("model_id")
        ):
            raise HTTPException(409, f"RAG {generation_label} actual Run usage evidence mismatch")
        actual_answer = answers[0]
    elif (
        len(retrieved) != 1
        or retrieved[0].type != "rag.retrieved"
        or retrieved[0].payload != payload
        or answers != [result.answer]
        or retrieved[0].seq >= responses[0].seq
    ):
        raise HTTPException(409, "RAG source or answer evidence mismatch")
    else:
        actual_answer = result.answer
    if evaluation_config(agent) is not None:
        payload = payload | {"quality_evaluation": await assess(agent, query, actual_answer, result.citations)}
        await recheck(agent, principal, query, tenant_id=tenant_id, subject=subject)
    elif generation_policy.is_generated_schema(payload.get("schema")) and payload.get("matched"):
        actual_facts = numeric_facts(actual_answer)
        refs = payload["generation"]["citation_refs"]
        source_facts = numeric_facts("\n".join(result.citations[index - 1]["text"] for index in refs))
        if not actual_facts or not actual_facts.issubset(source_facts):
            raise HTTPException(409, "generated answer numeric facts are unsupported by retrieved sources")
    return metadata(payload)


_NUMERIC_FACT = re.compile(r"([0-9]+|[零〇一二两三四五六七八九十百千]+)\s*(个?月|工作日|天|年|小时|分钟|元|%|％)")
_DIGITS = {char: value for value, char in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}


def _number(value: str) -> int:
    if value.isascii() and value.isdigit():
        return int(value)
    total = current = 0
    for char in value:
        if char in _DIGITS:
            current = _DIGITS[char]
        else:
            total += (current or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            current = 0
    return total + current


def numeric_facts(text: str) -> frozenset[tuple[int, str]]:
    """Literal integer/unit anchors, without entailment, polarity or unit conversion."""
    return frozenset((_number(number), unit.replace("个月", "月").replace("％", "%")) for number, unit in _NUMERIC_FACT.findall(text))


V2_OUTPUT_FIELDS = frozenset(
    {
        "answer_sha256",
        "output_tokens",
        "citation_refs",
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "transport_end_marker_removed",
        "termination_evidence",
    }
)
V2_BASE_FIELDS = frozenset(
    {
        "model_manifest",
        "model_digest",
        "policy",
        "generation_contract",
        "prompt_version",
        "template_version",
        "prompt_sha256",
        "source_binding_sha256",
        "status",
        "input_tokens",
        "output_tokens",
        "finish_reason",
        "answer_sha256",
        "citation_refs",
        "citation_policy",
        "postprocessing_repair",
    }
)
V2_NATIVE_FIELDS = frozenset(
    {
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
        "sampling_adaptation_policy",
        "transport_end_marker_removed",
        "protocol_projection",
        "native_schema_sampling",
        "fresh_inference",
        "preflight_input_tokens",
        "termination_evidence",
    }
)


def validate_v2_generation(payload: dict[str, Any]) -> None:
    """Strict actual-native envelope validation before any volatile projection.

    Does not manufacture fresh evidence or call a model. Source/prompt/answer
    exactness is checked separately against current retrieval and original Run.
    """
    from runtime.rag import generation_v2 as generation

    backend = generation.backend
    invalid = HTTPException(409, "RAG v2 generation evidence invalid")
    if type(payload) is not dict:
        raise invalid
    value = payload.get("generation")
    if (
        payload.get("schema") != generation.SCHEMA
        or payload.get("algorithm") != generation.ALGORITHM
        or type(value) is not dict
        or type(payload.get("matched")) is not bool
    ):
        raise invalid
    generated = payload["matched"]
    if type(payload.get("citations")) is not list or bool(payload["citations"]) is not generated or len(payload["citations"]) > 3:
        raise invalid
    expected_fields = V2_BASE_FIELDS | (V2_NATIVE_FIELDS if generated else frozenset())
    if "evaluation" in value:
        expected_fields = expected_fields | {"evaluation"}
    if set(value) != expected_fields:
        raise invalid
    for key in ("model_digest", "prompt_sha256", "source_binding_sha256", "answer_sha256"):
        if type(value.get(key)) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        value["policy"] != generation.POLICY
        or value["generation_contract"] != generation.POLICY
        or value["prompt_version"] != generation.PROMPT_VERSION
        or value["template_version"] != generation.TEMPLATE_VERSION
        or value["postprocessing_repair"] is not False
        or type(value["model_manifest"]) is not dict
        or value["model_manifest"].get("manifest_digest") != value["model_digest"]
        or value["citation_policy"] != "retrieved-number-membership-v1-not-semantic-faithfulness"
        or value["answer_sha256"] != payload.get("answer_sha256")
        or type(value["citation_refs"]) is not list
        or any(type(ref) is not int or not 1 <= ref <= len(payload["citations"]) for ref in value["citation_refs"])
        or value["citation_refs"] != sorted(set(value["citation_refs"]))
    ):
        raise invalid
    if "evaluation" in value:
        try:
            retrieval.EvaluationConfig.model_validate(value["evaluation"])
        except ValueError:
            raise invalid from None
    if any(type(value[key]) is not int or value[key] < 0 for key in ("input_tokens", "output_tokens")):
        raise invalid
    if not generated:
        if (
            value["status"] != "no_match"
            or value["finish_reason"] != "no_match"
            or value["input_tokens"] != 0
            or value["output_tokens"] != 0
            or value["citation_refs"]
        ):
            raise invalid
        return
    for key in (
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
    ):
        if type(value[key]) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        value["status"] != "generated"
        or value["finish_reason"] != "eos"
        or not value["citation_refs"]
        or value["fresh_inference"] is not True
        or value["native_schema_sampling"] is not True
        or value["protocol_projection"] != "strict-single-json-answer-field-v2"
        or value["sampling_adaptation_policy"] != backend.SAMPLING_ADAPTATION_POLICY
        or value["schema_sha256"] != backend.sha256(backend.canonical(backend.sampling_schema()))
        or value["sampling_schema_sha256"] != value["schema_sha256"]
        or value["validation_schema_sha256"] != backend.sha256(backend.canonical(backend.validation_schema()))
        or value["stdout_sha256"] != value["raw_output_sha256"]
        or type(value["preflight_input_tokens"]) is not int
        or value["preflight_input_tokens"] <= 0
        or value["preflight_input_tokens"] + backend.MAX_OUTPUT_TOKENS >= backend.CONTEXT_TOKENS
        or not 0 < value["input_tokens"] < backend.CONTEXT_TOKENS - backend.MAX_OUTPUT_TOKENS
        or not 0 < value["output_tokens"] < backend.MAX_OUTPUT_TOKENS
        or type(value["transport_end_marker_removed"]) is not bool
        or type(value["termination_evidence"]) is not str
        or (value["termination_evidence"], value["transport_end_marker_removed"])
        not in {("cli-eog-stdout-v2", True), ("cli-eog-stderr-v2", False)}
    ):
        raise invalid


V3_NATIVE_FIELDS = frozenset(
    {"sampling_format", "sampling_grammar_sha256", "citation_contract_sha256", "source_count", "allowed_citation_refs"}
)


def validate_v3_generation(payload: dict[str, Any]) -> None:
    """Strict actual-native envelope validation before any volatile projection.

    Does not manufacture fresh evidence or call a model. Source/prompt/answer
    exactness is checked separately against current retrieval and original Run.
    """
    from runtime.rag import generation_v3 as generation

    backend = generation.backend
    invalid = HTTPException(409, "RAG v3 generation evidence invalid")
    if type(payload) is not dict:
        raise invalid
    value = payload.get("generation")
    if (
        payload.get("schema") != generation.SCHEMA
        or payload.get("algorithm") != generation.ALGORITHM
        or type(value) is not dict
        or type(payload.get("matched")) is not bool
    ):
        raise invalid
    generated = payload["matched"]
    if type(payload.get("citations")) is not list or bool(payload["citations"]) is not generated or len(payload["citations"]) > 3:
        raise invalid
    expected_fields = V2_BASE_FIELDS | ((V2_NATIVE_FIELDS | V3_NATIVE_FIELDS) if generated else frozenset())
    if "evaluation" in value:
        expected_fields = expected_fields | {"evaluation"}
    if set(value) != expected_fields:
        raise invalid
    for key in ("model_digest", "prompt_sha256", "source_binding_sha256", "answer_sha256"):
        if type(value.get(key)) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        value["policy"] != generation.POLICY
        or value["generation_contract"] != generation.POLICY
        or value["prompt_version"] != generation.PROMPT_VERSION
        or value["template_version"] != generation.TEMPLATE_VERSION
        or value["postprocessing_repair"] is not False
        or type(value["model_manifest"]) is not dict
        or value["model_manifest"].get("manifest_digest") != value["model_digest"]
        or value["citation_policy"] != "retrieved-number-membership-v1-not-semantic-faithfulness"
        or value["answer_sha256"] != payload.get("answer_sha256")
        or type(value["citation_refs"]) is not list
        or any(type(ref) is not int or not 1 <= ref <= len(payload["citations"]) for ref in value["citation_refs"])
        or value["citation_refs"] != sorted(set(value["citation_refs"]))
    ):
        raise invalid
    if "evaluation" in value:
        try:
            retrieval.EvaluationConfig.model_validate(value["evaluation"])
        except ValueError:
            raise invalid from None
    if any(type(value[key]) is not int or value[key] < 0 for key in ("input_tokens", "output_tokens")):
        raise invalid
    if not generated:
        if (
            value["status"] != "no_match"
            or value["finish_reason"] != "no_match"
            or value["input_tokens"] != 0
            or value["output_tokens"] != 0
            or value["citation_refs"]
        ):
            raise invalid
        return
    for key in (
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
    ):
        if type(value[key]) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        type(value["source_count"]) is not int
        or value["source_count"] != len(payload["citations"])
        or type(value["allowed_citation_refs"]) is not list
        or any(type(ref) is not int for ref in value["allowed_citation_refs"])
        or value["allowed_citation_refs"] != list(range(1, len(payload["citations"]) + 1))
        or value["sampling_format"] != "gbnf-v1"
        or value["sampling_grammar_sha256"] != backend.sha256(backend.sampling_grammar(len(payload["citations"])))
        or value["citation_contract_sha256"] != backend.sha256(backend.canonical(backend.citation_contract(len(payload["citations"]))))
        or value["status"] != "generated"
        or value["finish_reason"] != "eos"
        or not value["citation_refs"]
        or value["fresh_inference"] is not True
        or value["native_schema_sampling"] is not True
        or value["protocol_projection"] != "strict-single-json-answer-field-v3"
        or value["sampling_adaptation_policy"] != backend.SAMPLING_ADAPTATION_POLICY
        or value["schema_sha256"] != backend.sha256(backend.sampling_grammar(len(payload["citations"])))
        or value["sampling_schema_sha256"] != value["schema_sha256"]
        or value["validation_schema_sha256"] != backend.sha256(backend.canonical(backend.validation_schema(len(payload["citations"]))))
        or value["stdout_sha256"] != value["raw_output_sha256"]
        or type(value["preflight_input_tokens"]) is not int
        or value["preflight_input_tokens"] <= 0
        or value["preflight_input_tokens"] + backend.MAX_OUTPUT_TOKENS >= backend.CONTEXT_TOKENS
        or not 0 < value["input_tokens"] < backend.CONTEXT_TOKENS - backend.MAX_OUTPUT_TOKENS
        or not 0 < value["output_tokens"] < backend.MAX_OUTPUT_TOKENS
        or type(value["transport_end_marker_removed"]) is not bool
        or type(value["termination_evidence"]) is not str
        or (value["termination_evidence"], value["transport_end_marker_removed"])
        not in {("cli-eog-stdout-v3", True), ("cli-eog-stderr-v3", False)}
    ):
        raise invalid


def validate_v4_generation(payload: dict[str, Any]) -> None:
    """Strict actual-native envelope validation before any volatile projection.

    Does not manufacture fresh evidence or call a model. Source/prompt/answer
    exactness is checked separately against current retrieval and original Run.
    """
    from runtime.rag import generation_v4 as generation

    backend = generation.backend
    invalid = HTTPException(409, "RAG v4 generation evidence invalid")
    if type(payload) is not dict:
        raise invalid
    value = payload.get("generation")
    if (
        payload.get("schema") != generation.SCHEMA
        or payload.get("algorithm") != generation.ALGORITHM
        or type(value) is not dict
        or type(payload.get("matched")) is not bool
    ):
        raise invalid
    generated = payload["matched"]
    if type(payload.get("citations")) is not list or bool(payload["citations"]) is not generated or len(payload["citations"]) > 3:
        raise invalid
    expected_fields = V2_BASE_FIELDS | ((V2_NATIVE_FIELDS | V3_NATIVE_FIELDS) if generated else frozenset())
    if "evaluation" in value:
        expected_fields = expected_fields | {"evaluation"}
    if set(value) != expected_fields:
        raise invalid
    for key in ("model_digest", "prompt_sha256", "source_binding_sha256", "answer_sha256"):
        if type(value.get(key)) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        value["policy"] != generation.POLICY
        or value["generation_contract"] != generation.POLICY
        or value["prompt_version"] != generation.PROMPT_VERSION
        or value["template_version"] != generation.TEMPLATE_VERSION
        or value["postprocessing_repair"] is not False
        or type(value["model_manifest"]) is not dict
        or value["model_manifest"].get("manifest_digest") != value["model_digest"]
        or value["citation_policy"] != "retrieved-number-membership-v1-not-semantic-faithfulness"
        or value["answer_sha256"] != payload.get("answer_sha256")
        or type(value["citation_refs"]) is not list
        or any(type(ref) is not int or not 1 <= ref <= len(payload["citations"]) for ref in value["citation_refs"])
        or value["citation_refs"] != sorted(set(value["citation_refs"]))
    ):
        raise invalid
    if "evaluation" in value:
        try:
            retrieval.EvaluationConfig.model_validate(value["evaluation"])
        except ValueError:
            raise invalid from None
    if any(type(value[key]) is not int or value[key] < 0 for key in ("input_tokens", "output_tokens")):
        raise invalid
    if not generated:
        if (
            value["status"] != "no_match"
            or value["finish_reason"] != "no_match"
            or value["input_tokens"] != 0
            or value["output_tokens"] != 0
            or value["citation_refs"]
        ):
            raise invalid
        return
    for key in (
        "stdout_sha256",
        "raw_output_sha256",
        "native_json_sha256",
        "schema_sha256",
        "sampling_schema_sha256",
        "validation_schema_sha256",
    ):
        if type(value[key]) is not str or not re.fullmatch("[a-f0-9]{64}", value[key]):
            raise invalid
    if (
        type(value["source_count"]) is not int
        or value["source_count"] != len(payload["citations"])
        or type(value["allowed_citation_refs"]) is not list
        or any(type(ref) is not int for ref in value["allowed_citation_refs"])
        or value["allowed_citation_refs"] != list(range(1, len(payload["citations"]) + 1))
        or value["sampling_format"] != "gbnf-v1"
        or value["sampling_grammar_sha256"] != backend.sha256(backend.sampling_grammar(len(payload["citations"])))
        or value["citation_contract_sha256"] != backend.sha256(backend.canonical(backend.citation_contract(len(payload["citations"]))))
        or value["status"] != "generated"
        or value["finish_reason"] != "eos"
        or not value["citation_refs"]
        or value["fresh_inference"] is not True
        or value["native_schema_sampling"] is not True
        or value["protocol_projection"] != "strict-single-json-answer-field-14b-v4"
        or value["sampling_adaptation_policy"] != backend.SAMPLING_ADAPTATION_POLICY
        or value["schema_sha256"] != backend.sha256(backend.sampling_grammar(len(payload["citations"])))
        or value["sampling_schema_sha256"] != value["schema_sha256"]
        or value["validation_schema_sha256"] != backend.sha256(backend.canonical(backend.validation_schema(len(payload["citations"]))))
        or value["stdout_sha256"] != value["raw_output_sha256"]
        or type(value["preflight_input_tokens"]) is not int
        or value["preflight_input_tokens"] <= 0
        or value["preflight_input_tokens"] + backend.MAX_OUTPUT_TOKENS >= backend.CONTEXT_TOKENS
        or not 0 < value["input_tokens"] < backend.CONTEXT_TOKENS - backend.MAX_OUTPUT_TOKENS
        or not 0 < value["output_tokens"] < backend.MAX_OUTPUT_TOKENS
        or type(value["transport_end_marker_removed"]) is not bool
        or type(value["termination_evidence"]) is not str
        or (value["termination_evidence"], value["transport_end_marker_removed"])
        not in {("cli-eog-stdout-v4", True), ("cli-eog-stderr-v4", False)}
    ):
        raise invalid


def validate_v2_run_evidence(
    payload: dict[str, Any], current: retrieval.RetrievalResult, query: str, system_prompt: str, answer: str
) -> None:
    """Bind the original actual answer to current source/policy without generating."""
    from runtime.rag import generation_policy, generation_v2

    validate_v2_generation(payload)
    reference = current.reference
    if generation_policy.module_for(reference) is not generation_v2:
        raise HTTPException(409, "RAG v2 execution policy changed")
    value = payload["generation"]

    def retrieved_fields(data):
        return {
            key: item
            for key, item in data.items()
            if key not in {"schema", "algorithm", "answer_sha256", "generation", "quality_evaluation"}
        }

    manifest = generation_policy.validate_reference(reference)
    config = reference.generation
    evaluation = config.evaluation.model_dump(mode="json") if config and config.evaluation else None
    if (
        retrieved_fields(payload) != retrieved_fields(current.payload())
        or value["model_manifest"] != manifest
        or config is None
        or value["model_digest"] != config.model_digest
        or value.get("evaluation") != evaluation
        or value["prompt_sha256"] != retrieval.digest(generation_policy.prompt_for(current, query, system_prompt))
        or value["source_binding_sha256"] != generation_v2.source_binding(current)
        or value["answer_sha256"] != retrieval.digest(answer)
        or (not current.citations and answer != current.answer)
    ):
        raise HTTPException(409, "RAG v2 source or answer evidence mismatch")
    if current.citations:
        try:
            generation_v2.backend.checked_text(answer)
            refs = generation_v2.citation_refs(answer, len(current.citations))
        except (ValueError, TypeError):
            raise HTTPException(409, "RAG v2 source or answer evidence mismatch") from None
        if (
            not answer.strip()
            or len(answer) > generation_v2.backend.MAX_ANSWER_CHARACTERS
            or value["citation_refs"] != refs
            or not re.search(r"[a-zA-Z0-9\u4e00-\u9fff]", generation_v2._CITATION.sub("", answer))
        ):
            raise HTTPException(409, "RAG v2 source or answer evidence mismatch")


def validate_v3_run_evidence(
    payload: dict[str, Any], current: retrieval.RetrievalResult, query: str, system_prompt: str, answer: str
) -> None:
    """Bind the original actual answer to current source/policy without generating."""
    from runtime.rag import generation_policy, generation_v3

    validate_v3_generation(payload)
    reference = current.reference
    if generation_policy.module_for(reference) is not generation_v3:
        raise HTTPException(409, "RAG v3 execution policy changed")
    value = payload["generation"]

    def retrieved_fields(data):
        return {
            key: item
            for key, item in data.items()
            if key not in {"schema", "algorithm", "answer_sha256", "generation", "quality_evaluation"}
        }

    manifest = generation_policy.validate_reference(reference)
    config = reference.generation
    evaluation = config.evaluation.model_dump(mode="json") if config and config.evaluation else None
    if (
        retrieved_fields(payload) != retrieved_fields(current.payload())
        or value["model_manifest"] != manifest
        or config is None
        or value["model_digest"] != config.model_digest
        or value.get("evaluation") != evaluation
        or value["prompt_sha256"] != retrieval.digest(generation_policy.prompt_for(current, query, system_prompt))
        or value["source_binding_sha256"] != generation_v3.source_binding(current)
        or value["answer_sha256"] != retrieval.digest(answer)
        or (not current.citations and answer != current.answer)
    ):
        raise HTTPException(409, "RAG v3 source or answer evidence mismatch")
    if current.citations:
        try:
            from jsonschema import Draft202012Validator
            from jsonschema.exceptions import ValidationError

            generation_v3.backend.checked_text(answer)
            try:
                Draft202012Validator(generation_v3.backend.validation_schema(len(current.citations))).validate({"answer": answer})
            except ValidationError:
                raise ValueError("V3 original answer violates its actual source-bound contract") from None
            refs = generation_v3.citation_refs(answer, len(current.citations))
        except (ValueError, TypeError):
            raise HTTPException(409, "RAG v3 source or answer evidence mismatch") from None
        if (
            "\x7f" in answer
            or not answer.strip()
            or len(answer) > generation_v3.backend.MAX_ANSWER_CHARACTERS
            or value["citation_refs"] != refs
            or not re.search(r"[a-zA-Z0-9\u4e00-\u9fff]", generation_v3._CITATION.sub("", answer))
        ):
            raise HTTPException(409, "RAG v3 source or answer evidence mismatch")


def validate_v4_run_evidence(
    payload: dict[str, Any], current: retrieval.RetrievalResult, query: str, system_prompt: str, answer: str
) -> None:
    """Bind the original actual answer to current source/policy without generating."""
    from runtime.rag import generation_policy, generation_v4

    validate_v4_generation(payload)
    reference = current.reference
    if generation_policy.module_for(reference) is not generation_v4:
        raise HTTPException(409, "RAG v4 execution policy changed")
    value = payload["generation"]

    def retrieved_fields(data):
        return {
            key: item
            for key, item in data.items()
            if key not in {"schema", "algorithm", "answer_sha256", "generation", "quality_evaluation"}
        }

    manifest = generation_policy.validate_reference(reference)
    config = reference.generation
    evaluation = config.evaluation.model_dump(mode="json") if config and config.evaluation else None
    if (
        retrieved_fields(payload) != retrieved_fields(current.payload())
        or value["model_manifest"] != manifest
        or config is None
        or value["model_digest"] != config.model_digest
        or value.get("evaluation") != evaluation
        or value["prompt_sha256"] != retrieval.digest(generation_policy.prompt_for(current, query, system_prompt))
        or value["source_binding_sha256"] != generation_v4.source_binding(current)
        or value["answer_sha256"] != retrieval.digest(answer)
        or (not current.citations and answer != current.answer)
    ):
        raise HTTPException(409, "RAG v4 source or answer evidence mismatch")
    if current.citations:
        try:
            from jsonschema import Draft202012Validator
            from jsonschema.exceptions import ValidationError

            generation_v4.backend.checked_text(answer)
            try:
                Draft202012Validator(generation_v4.backend.validation_schema(len(current.citations))).validate({"answer": answer})
            except ValidationError:
                raise ValueError("V4 original answer violates its actual source-bound contract") from None
            refs = generation_v4.citation_refs(answer, len(current.citations))
        except (ValueError, TypeError):
            raise HTTPException(409, "RAG v4 source or answer evidence mismatch") from None
        if (
            "\x7f" in answer
            or not answer.strip()
            or len(answer) > generation_v4.backend.MAX_ANSWER_CHARACTERS
            or value["citation_refs"] != refs
            or not re.search(r"[a-zA-Z0-9\u4e00-\u9fff]", generation_v4._CITATION.sub("", answer))
        ):
            raise HTTPException(409, "RAG v4 source or answer evidence mismatch")


def stable_evidence(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Bind source/model/prompt policy while allowing regenerated surface wording."""
    if isinstance(payload, dict) and payload.get("schema") == "local-generative-rag-v7":
        validate_v4_generation(payload)
        value = deepcopy(payload)
        value.pop("answer_sha256", None)
        assessment = value.get("quality_evaluation")
        if isinstance(assessment, dict):
            value["quality_evaluation"] = {key: assessment.get(key) for key in ("schema", "model_digest", "policy_digest")}
        for key in V2_OUTPUT_FIELDS:
            value["generation"].pop(key, None)
        return value
    if isinstance(payload, dict) and payload.get("schema") == "local-generative-rag-v6":
        validate_v3_generation(payload)
        value = deepcopy(payload)
        value.pop("answer_sha256", None)
        assessment = value.get("quality_evaluation")
        if isinstance(assessment, dict):
            value["quality_evaluation"] = {key: assessment.get(key) for key in ("schema", "model_digest", "policy_digest")}
        for key in V2_OUTPUT_FIELDS:
            value["generation"].pop(key, None)
        return value
    if isinstance(payload, dict) and payload.get("schema") == "local-generative-rag-v5":
        validate_v2_generation(payload)
        value = deepcopy(payload)
        value.pop("answer_sha256", None)
        assessment = value.get("quality_evaluation")
        if isinstance(assessment, dict):
            value["quality_evaluation"] = {key: assessment.get(key) for key in ("schema", "model_digest", "policy_digest")}
        for key in V2_OUTPUT_FIELDS:
            value["generation"].pop(key, None)
        return value
    if not isinstance(payload, dict) or payload.get("schema") != "local-generative-rag-v4":
        return payload
    value = deepcopy(payload)
    value.pop("answer_sha256", None)
    assessment = value.get("quality_evaluation")
    if isinstance(assessment, dict):
        value["quality_evaluation"] = {key: assessment.get(key) for key in ("schema", "model_digest", "policy_digest")}
    generation = value.get("generation")
    if isinstance(generation, dict):
        for key in ("answer_sha256", "output_tokens", "citation_refs"):
            generation.pop(key, None)
    return value


def generated_case_passes(actual: str, expected_answer: str) -> bool:
    """Bounded numeric regression plus citation labels; not semantic correctness.

    Callers separately verify authoritative sources and model output. At least
    one fact is required. Negation, relations and uncaptured prose need review.
    """
    expected_facts = numeric_facts(expected_answer)
    actual_refs = frozenset(re.findall(r"\[([1-3])\]", actual))
    expected_refs = frozenset(re.findall(r"\[([1-3])\]", expected_answer))
    return bool(expected_facts and actual_refs) and numeric_facts(actual) == expected_facts and actual_refs == expected_refs


def evaluation_config(agent: db.AgentVersion | None) -> dict[str, Any] | None:
    if agent is None:
        return None
    try:
        reference = retrieval.config_of(agent.config)
    except retrieval.RagError as exc:
        raise HTTPException(409, "invalid RAG evaluation configuration") from exc
    evaluation = getattr(reference.generation, "evaluation", None) if reference and reference.generation else None
    return evaluation.model_dump() if evaluation is not None else None


def assessment_policy(agent: db.AgentVersion | None) -> dict[str, Any] | None:
    config = evaluation_config(agent)
    if config is None:
        return None
    from runtime.rag import evaluation_policy

    try:
        return evaluation_policy.policy(config["model_digest"], config["policy_version"], config.get("policy_revision"))
    except (ValueError, OSError, TimeoutError) as exc:
        raise HTTPException(409, "local semantic evaluation model or policy unavailable") from exc


async def assess(
    agent: db.AgentVersion, query: str, answer: str, citations: list[dict[str, Any]], expected_answer: str | None = None
) -> dict[str, Any]:
    config = evaluation_config(agent)
    if config is None:
        raise HTTPException(409, "explicit semantic evaluation binding required")
    from runtime.rag import evaluation_policy

    try:
        return await asyncio.to_thread(
            evaluation_policy.evaluate,
            answer,
            citations,
            query,
            expected_answer,
            model_digest=config["model_digest"],
            policy_version=config["policy_version"],
            policy_revision=config.get("policy_revision"),
        )
    except (ValueError, OSError, TimeoutError) as exc:
        raise HTTPException(409, "local semantic evaluation unavailable") from exc


async def recheck(
    agent: db.AgentVersion, principal: Principal | None, query: str, *, tenant_id: str | None = None, subject: str | None = None
) -> None:
    """Fresh authorization and all model/index checks after semantic inference."""
    reference = retrieval.config_of(agent.config)
    if reference is None:
        raise HTTPException(409, "RAG evaluation reference unavailable")
    from runtime.rag.generation_policy import validate_reference
    from runtime.rag.ingestion import authorized_document, load_verified_document, stored_subject_allowed

    try:
        async with db.SessionLocal() as fresh:
            if principal is not None:
                current = await execution.current_principal(agent, principal.token, principal.subject)
                await authorized_document(fresh, current, reference.document_id, reference.version, reference.sha256)
            document, chunks = await load_verified_document(fresh, reference.document_id, reference.version, reference.sha256)
            if principal is None and not stored_subject_allowed(document, str(tenant_id), str(subject)):
                raise HTTPException(409, "RAG quality current owner authorization unavailable")
            retrieval.search_document(document, chunks, reference, query)
            validate_reference(reference)
            assessment_policy(agent)
    except retrieval.RagError as exc:
        raise HTTPException(409, "RAG semantic evaluation source unavailable") from exc
