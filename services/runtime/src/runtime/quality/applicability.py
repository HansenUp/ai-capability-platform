"""Owned single-case applicability from actual Run/capture/report records.

Read-only: never build a report, call an evaluator/generator, persist, or accept
browser source hashes. report_result is a server-only same-request argument.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from copy import deepcopy
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, select

from runtime.api.auth import Principal
from runtime.quality import common, datasets, regression, source_contracts
from runtime.rag import faithfulness, ingestion, quality_applicability, retrieval
from runtime.state import db

PROTOCOL = "owned-quality-applicability-v1"
WALL_SECONDS = 25
MAX_EVENTS = 2000


class Unavailable(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise Unavailable(code)


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _same(left, right) -> bool:
    return common.digest(left) == common.digest(right)


def _event_view(events):
    return [{"seq": e.seq, "type": e.type, "payload": deepcopy(e.payload)} for e in events]


def _stamp(records):
    fields = [
        ("tenant_id", "subject", "agent_id", "agent_version", "binding", "revision", "dataset_id", "status"),
        ("tenant_id", "subject", "agent_id", "state", "revision", "dataset_digest", "frozen_cases"),
        (
            "tenant_id",
            "subject",
            "agent_id",
            "source_run_id",
            "source_digest",
            "preview_digest",
            "source_binding",
            "input",
            "expected_output",
            "redaction_policy_version",
        ),
        ("regression_id", "case_id", "run_id", "binding_digest", "state"),
        ("run_id", "tenant_id", "subject", "agent_id", "agent_version", "session_id", "state", "last_seq"),
        ("messages", "fingerprint"),
        (
            "revision",
            "status",
            "tenant_id",
            "agent_id",
            "version",
            "system_prompt",
            "model_alias",
            "harness",
            "config",
            "harness_version",
            "model_resolved",
            "skills_digest",
            "skills_lock",
            "tools_schema_version",
            "retrieval_config",
            "rollout_percent",
            "rollout_allowlist",
        ),
        (
            "document_id",
            "tenant_id",
            "version",
            "index_digest",
            "content_sha256",
            "active",
            "subjects",
            "groups",
            "roles",
            "vector_digest",
            "neural_digest",
            "content",
            "vector_index",
            "neural_index",
            "parser_version",
            "owner",
            "filename",
        ),
    ]
    return common.digest([{name: deepcopy(getattr(record, name)) for name in names} for record, names in zip(records, fields, strict=True)])


async def _final_read(session, principal, records):
    """One final fresh SQL for source/ownership; no await between checks/return."""
    from runtime.api import agent_access
    from runtime.api.quality_capture import QualityCapture
    from runtime.rag.models import RagDocument

    row, dataset, capture, child, run, stored, agent, document = records
    expected = _stamp(records)
    stmt = (
        select(
            regression.QualityRegression,
            datasets.QualityDataset,
            QualityCapture,
            regression.QualityRegressionChild,
            db.Run,
            db.RunInput,
            db.AgentVersion,
            RagDocument,
            agent_access.AgentAccess,
        )
        .select_from(regression.QualityRegression)
        .join(datasets.QualityDataset, datasets.QualityDataset.dataset_id == regression.QualityRegression.dataset_id)
        .join(QualityCapture, QualityCapture.capture_id == capture.capture_id)
        .join(
            regression.QualityRegressionChild, regression.QualityRegressionChild.regression_id == regression.QualityRegression.regression_id
        )
        .join(db.Run, db.Run.run_id == regression.QualityRegressionChild.run_id)
        .join(db.RunInput, db.RunInput.run_id == db.Run.run_id)
        .join(db.AgentVersion, db.AgentVersion.id == agent.id)
        .join(RagDocument, RagDocument.document_id == document.document_id)
        .outerjoin(
            agent_access.AgentAccess,
            and_(
                agent_access.AgentAccess.tenant_id == db.AgentVersion.tenant_id,
                agent_access.AgentAccess.agent_id == db.AgentVersion.agent_id,
            ),
        )
        .where(
            regression.QualityRegression.regression_id == row.regression_id,
            regression.QualityRegression.tenant_id == principal.tenant_id,
            regression.QualityRegression.subject == principal.subject,
            regression.QualityRegressionChild.case_id == child.case_id,
        )
        .execution_options(populate_existing=True)
    )
    fresh = (await session.execute(stmt)).one_or_none()
    if fresh is None or not ingestion.allowed(fresh[7], principal):
        raise HTTPException(404, "quality diagnostic source unavailable")
    access = fresh[8]
    if agent_access.enabled() and access is not None and (access.groups or access.roles or access.allowlist):
        identities = {principal.subject, principal.subject.removeprefix("human:")}
        if not (
            identities.intersection(access.allowlist)
            or principal.roles.intersection(access.roles)
            or principal.groups.intersection(access.groups)
        ):
            raise HTTPException(404, "quality diagnostic target unavailable")
    _require(_stamp(fresh[:8]) == expected, "SOURCE_CHANGED_DURING_DIAGNOSIS")


async def _load(session, row_id: str, principal: Principal) -> dict[str, Any]:
    from runtime.api.quality_capture import QualityCapture
    from runtime.rag.models import RagChunk

    row = await regression.owned(session, row_id, principal)
    binding = deepcopy(row.binding)
    _require(type(binding) is dict, "REGRESSION_BINDING_INVALID")
    agent = await common.authorize_agent(session, principal, row.agent_id, row.agent_version)
    _require(
        binding.get("config_digest") == common.config_digest(agent) and binding.get("snapshot_digest") == common.snapshot_digest(agent),
        "CURRENT_SNAPSHOT_CHANGED",
    )
    _require(
        all(
            binding.get(k) == v
            for k, v in {
                "tenant_id": row.tenant_id,
                "owner": row.subject,
                "agent_id": row.agent_id,
                "agent_version": row.agent_version,
                "dataset_id": row.dataset_id,
                "evaluator_version": datasets.EVALUATOR_VERSION,
                "execution_policy_digest": common.digest(regression.POLICY),
            }.items()
        ),
        "REGRESSION_BINDING_INVALID",
    )
    dataset = await session.get(datasets.QualityDataset, row.dataset_id, populate_existing=True)
    _require(
        dataset is not None
        and dataset.state == "frozen"
        and dataset.tenant_id == row.tenant_id
        and dataset.subject == row.subject
        and dataset.agent_id == row.agent_id,
        "FROZEN_DATASET_UNAVAILABLE",
    )
    cases = deepcopy(dataset.frozen_cases)
    _require(type(cases) is list and len(cases) == 1 and type(cases[0]) is dict, "SINGLE_CASE_REQUIRED")
    _require(
        dataset.revision == binding.get("dataset_revision")
        and dataset.dataset_digest == binding.get("dataset_digest")
        and datasets.frozen_digest(dataset, cases) == dataset.dataset_digest,
        "FROZEN_DATASET_CHANGED",
    )
    case = cases[0]
    _require(type(case.get("capture_id")) is str and case.get("case_id") == case["capture_id"], "CAPTURE_BINDING_INVALID")
    capture = await session.get(QualityCapture, case["capture_id"], populate_existing=True)
    _require(
        capture is not None and capture.tenant_id == row.tenant_id and capture.subject == row.subject and capture.agent_id == row.agent_id,
        "CAPTURE_UNAVAILABLE",
    )
    _require(
        capture.source_digest == case.get("source_digest")
        and capture.preview_digest == case.get("capture_digest")
        and capture.input == case.get("input")
        and capture.expected_output == case.get("expected_output")
        and capture.redaction_policy_version == case.get("redaction_policy_version")
        and _same(capture.source_binding.get("rag_evidence"), case.get("rag_evidence")),
        "CAPTURE_CHANGED",
    )
    _require(type(case.get("input")) is str and type(case.get("expected_output")) is str, "CASE_TEXT_UNAVAILABLE")
    reference = retrieval.config_of(agent.config)
    _require(
        reference is not None and reference.generation is not None and reference.generation.evaluation is not None,
        "SEMANTIC_RAG_BINDING_REQUIRED",
    )
    # Current ACL and immutable source integrity, not just the captured hash.
    document = await ingestion.authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
    _require(
        reference.search is not None
        and reference.search.neural is not None
        and type(document.neural_index) is dict
        and document.neural_digest == reference.search.vector_index_digest
        and common.digest(document.neural_index) == document.neural_digest
        and document.neural_index.get("document_id") == reference.document_id
        and document.neural_index.get("version") == reference.version
        and document.neural_index.get("source_digest") == reference.sha256
        and _same(document.neural_index.get("models"), reference.search.neural.model_dump(mode="json")),
        "CURRENT_INDEX_PIN_CHANGED",
    )
    source_agent_digest = common.config_digest(agent)
    evaluation = reference.generation.evaluation.model_dump(mode="json")
    for evidence in [case.get("rag_evidence")]:
        _require(
            type(evidence) is dict
            and evidence.get("document_id") == reference.document_id
            and evidence.get("version") == reference.version
            and evidence.get("sha256") == reference.sha256,
            "RAG_SOURCE_PIN_CHANGED",
        )
        _require(
            evidence.get("generation", {}).get("model_digest") == reference.generation.model_digest
            and _same(evidence.get("generation", {}).get("evaluation"), evaluation),
            "EVALUATION_PIN_CHANGED",
        )
    children = list(
        (
            await session.scalars(
                select(regression.QualityRegressionChild).where(regression.QualityRegressionChild.regression_id == row_id)
            )
        ).all()
    )
    _require(
        len(children) == 1
        and children[0].case_id == case["case_id"]
        and children[0].binding_digest == regression.case_binding(row, case["case_id"]),
        "CHILD_BINDING_INVALID",
    )
    child = children[0]
    run = await session.get(db.Run, child.run_id, populate_existing=True)
    _require(
        run is not None
        and run.state == "completed"
        and run.tenant_id == row.tenant_id
        and run.subject == row.subject
        and run.agent_id == row.agent_id
        and run.agent_version == row.agent_version
        and run.session_id == row_id,
        "CHILD_RUN_UNAVAILABLE",
    )
    stored = await session.get(db.RunInput, child.run_id, populate_existing=True)
    from runtime.run.invariant import message_hash

    _require(
        stored is not None
        and stored.messages == [{"role": "user", "content": case["input"]}]
        and stored.fingerprint == message_hash(stored.messages),
        "CHILD_INPUT_CHANGED",
    )
    query = stored.messages[0]["content"]
    events = list(
        (
            await session.scalars(
                select(db.RunEventRow).where(db.RunEventRow.run_id == child.run_id).order_by(db.RunEventRow.seq).limit(MAX_EVENTS + 1)
            )
        ).all()
    )
    _require(
        bool(events) and len(events) <= MAX_EVENTS and len(events) == run.last_seq and all(e.seq == i for i, e in enumerate(events, 1)),
        "CHILD_EVENTS_INCOMPLETE",
    )
    created = events[0].payload
    _require(
        events[0].type == "run.created"
        and sum(e.type == "run.created" for e in events) == 1
        and created.get("rollout") == "quality:" + child.binding_digest
        and created.get("initial_messages_hash") == stored.fingerprint
        and all(
            created.get(k) == v for k, v in {"agent_id": row.agent_id, "agent_version": row.agent_version, "subject": row.subject}.items()
        )
        and created.get("quality_source", {}).get("config_digest") == binding["config_digest"]
        and created.get("quality_source", {}).get("snapshot_digest") == binding["snapshot_digest"],
        "CHILD_PROVENANCE_CHANGED",
    )
    _require(
        not any(
            e.type.startswith(("tool.", "approval.", "input."))
            or e.type in {"run.error", "context.compacted"}
            or e.payload.get("data_class", "public") != "public"
            or e.payload.get("taint")
            for e in events
        ),
        "UNSUPPORTED_CHILD_CONTEXT",
    )
    responses = [e for e in events if e.type == "model.response"]
    retrieved = [e for e in events if e.type.startswith("rag.")]
    _require(
        len(responses) == 1
        and type(responses[0].payload.get("text")) is str
        and not responses[0].payload.get("thinking")
        and not responses[0].payload.get("reasoning")
        and len(retrieved) == 1
        and retrieved[0].type == "rag.retrieved"
        and retrieved[0].seq < responses[0].seq,
        "CHILD_TEXT_UNAVAILABLE",
    )
    payload = retrieved[0].payload
    _require(
        payload.get("query_sha256") == retrieval.digest(query)
        and payload.get("document_id") == reference.document_id
        and payload.get("version") == reference.version
        and payload.get("sha256") == reference.sha256,
        "CHILD_RAG_PIN_CHANGED",
    )
    generation = payload.get("generation")
    _require(
        type(generation) is dict
        and generation.get("model_digest") == reference.generation.model_digest
        and _same(generation.get("evaluation"), evaluation),
        "EVALUATION_PIN_CHANGED",
    )
    answer = responses[0].payload["text"]
    _require(
        payload.get("answer_sha256") == retrieval.digest(answer) and generation.get("answer_sha256") == retrieval.digest(answer),
        "CHILD_ANSWER_CHANGED",
    )
    citations = payload.get("citations")
    _require(type(citations) is list and len(citations) <= 3, "CHILD_SOURCE_UNAVAILABLE")
    chunks = list((await session.scalars(select(RagChunk).where(RagChunk.document_id == reference.document_id))).all())
    by_chunk = {c.chunk_id: c for c in chunks}
    for citation in citations:
        _require(type(citation) is dict and citation.get("chunk_id") in by_chunk, "CHILD_SOURCE_CHANGED")
        actual = by_chunk[citation["chunk_id"]]
        _require(
            _same(
                {
                    key: citation.get(key)
                    for key in ("document_id", "version", "index_digest", "chunk_id", "ordinal", "start", "end", "text", "chunk_sha256")
                },
                {
                    "document_id": reference.document_id,
                    "version": reference.version,
                    "index_digest": reference.sha256,
                    "chunk_id": actual.chunk_id,
                    "ordinal": actual.ordinal,
                    "start": actual.start,
                    "end": actual.end,
                    "text": actual.text,
                    "chunk_sha256": actual.sha256,
                },
            ),
            "CHILD_SOURCE_CHANGED",
        )
    # Recompute original capture HMAC from authoritative records; never call
    # current_rag_capture/validate_run/expected/report/evidence (these infer).
    await source_contracts.original_source(session, capture.source_run_id, capture.source_digest, query, row.tenant_id, row.subject)
    source_run = await session.get(db.Run, capture.source_run_id, populate_existing=True)
    _require(
        source_run is not None and source_run.agent_id == row.agent_id and source_run.agent_version == row.agent_version,
        "CAPTURE_SOURCE_CHANGED",
    )
    original_agent = await common.authorize_run_agent(session, principal, source_run)
    _require(common.config_digest(original_agent) == source_agent_digest, "CAPTURE_CONFIG_CHANGED")
    current = await ingestion.authorized_document(session, principal, reference.document_id, reference.version, reference.sha256)
    doc_stamp = {
        k: getattr(current, k)
        for k in (
            "document_id",
            "version",
            "index_digest",
            "content_sha256",
            "active",
            "subjects",
            "groups",
            "roles",
            "vector_digest",
            "neural_digest",
        )
    }
    await _final_read(session, principal, (row, dataset, capture, child, run, stored, agent, current))

    return {
        "regression_id": row_id,
        "case_id": case["case_id"],
        "dataset_digest": dataset.dataset_digest,
        "dataset_revision": dataset.revision,
        "regression_revision": row.revision,
        "regression_status": row.status,
        "binding": binding,
        "capture_id": capture.capture_id,
        "source_digest": capture.source_digest,
        "captured_source_run_id": capture.source_run_id,
        "run_id": child.run_id,
        "run_last_seq": run.last_seq,
        "run_events_digest": common.digest(_event_view(events)),
        "query": query,
        "answer": answer,
        "expected_answer": capture.expected_output,
        "evaluation": evaluation,
        "snapshot_digest": common.snapshot_digest(agent),
        "config_digest": source_agent_digest,
        "document_stamp": deepcopy(doc_stamp),
        "agent_id": row.agent_id,
        "agent_version": row.agent_version,
        "tenant_id": row.tenant_id,
        "subject": row.subject,
    }


async def _build(session, row, principal: Principal, *, report_result=None) -> dict[str, Any]:
    """Same-request server report only; never an HTTP body or model parameter."""
    common.human(principal)
    if principal.actor is not None and (
        type(principal.client_id) is not str or not principal.client_id or principal.actor != "app:" + principal.client_id
    ):
        raise HTTPException(403, "delegated diagnostic identity unavailable")
    row_id = row.regression_id
    # Ownership is mandatory even on unavailable diagnostics: never echo a
    # server report after a different human/tenant requests it.
    await regression.owned(session, row_id, principal)
    report = deepcopy(report_result)
    envelope = {
        "protocol": PROTOCOL,
        "report": report,
        "diagnosis": None,
        "server_source_binding": None,
        "unavailable_reason": None,
        "executes_actions": False,
        "release_authorized": False,
    }
    try:
        async with asyncio.timeout(WALL_SECONDS):
            _require(type(report) is dict, "CURRENT_SERVER_REPORT_REQUIRED")
            _require(
                len(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()) <= 524288,
                "REPORT_OUTSIDE_BOUND",
            )
            _require(type(report.get("selected_count")) is int and report["selected_count"] == 1, "SINGLE_CASE_REQUIRED")
            first = await _load(session, row_id, principal)
            # This diagnostic describes the historical v1 parser only. The
            # authoritative report remains available for explicitly new policies.
            _require(first["evaluation"]["policy_version"] == "cited-claims-nli-v1", "V1_DIAGNOSIS_NOT_APPLICABLE_TO_SELECTED_POLICY")
            _require(
                report.get("source") == "runtime-quality-v1"
                and report.get("report_id") == "quality:" + row_id
                and report.get("regression_id") == row_id
                and _same(report.get("binding"), first["binding"]),
                "CURRENT_REPORT_BINDING_CHANGED",
            )
            semantic = report.get("quality_evaluation")
            _require(
                type(semantic) is dict
                and semantic.get("schema") == "rag-faithfulness-report-v1"
                and type(semantic.get("cases")) is list
                and len(semantic["cases"]) == 1,
                "CURRENT_CASE_EVALUATION_UNAVAILABLE",
            )
            selected = semantic["cases"][0]
            _require(
                type(selected) is dict
                and selected.get("case_id") == first["case_id"]
                and selected.get("run_id") == first["run_id"]
                and type(selected.get("quality_evaluation")) is dict,
                "CURRENT_CASE_EVALUATION_UNAVAILABLE",
            )
            # Policy construction verifies current locked model assets but does
            # no ONNX session, generation or semantic evaluation.
            current_policy = await asyncio.to_thread(
                faithfulness.policy, first["evaluation"]["model_digest"], first["evaluation"]["policy_version"]
            )
            _require(
                _same(report.get("policy", {}).get("faithfulness"), current_policy)
                and first["binding"].get("policy_digest") == common.digest(report["policy"]),
                "CURRENT_POLICY_CHANGED",
            )
            second = await _load(session, row_id, principal)
            _require(_same(first, second), "SOURCE_CHANGED_DURING_DIAGNOSIS")

            def bound(value):
                return quality_applicability.QualityBinding(
                    tenant_id=value["tenant_id"],
                    subject=value["subject"],
                    agent_id=value["agent_id"],
                    agent_version=value["agent_version"],
                    source_run_id=value["run_id"],
                    source_digest=value["source_digest"],
                    snapshot_digest=value["snapshot_digest"],
                    evaluation_model_digest=value["evaluation"]["model_digest"],
                    evaluation_policy_digest=current_policy["policy_digest"],
                    regression_id=row_id,
                    report_digest=common.digest(report),
                )

            diagnosis = quality_applicability.explain_result(
                selected["quality_evaluation"],
                source_binding=bound(first),
                current_binding=bound(second),
                query=second["query"],
                answer=second["answer"],
                expected_answer=second["expected_answer"],
            )
            canonical_report = canonical(report)
            canonical_evaluation = canonical(selected["quality_evaluation"])
            _require(
                len(canonical_report.encode()) <= 524288 and len(canonical_evaluation.encode()) <= 262144,
                "DIAGNOSTIC_CANONICAL_OUTSIDE_BOUND",
            )
            _require(
                hashlib.sha256(canonical_report.encode()).hexdigest() == bound(second).report_digest
                and hashlib.sha256(canonical_evaluation.encode()).hexdigest() == diagnosis.evaluation_digest,
                "DIAGNOSTIC_CANONICAL_BINDING_INVALID",
            )
            envelope.update(
                diagnosis=diagnosis.model_dump(mode="json"),
                server_source_binding=bound(second).model_dump(mode="json"),
                canonical_values={"report": canonical_report, "evaluation": canonical_evaluation},
                source_context={
                    "case_id": second["case_id"],
                    "capture_id": second["capture_id"],
                    "captured_source_run_id": second["captured_source_run_id"],
                    "diagnosis_is_authorization": False,
                },
            )

    except Unavailable as exc:
        envelope["unavailable_reason"] = exc.code
    except HTTPException as exc:
        if exc.status_code in {401, 403, 404}:
            raise
        envelope["unavailable_reason"] = "CURRENT_SOURCE_UNAVAILABLE"
    except TimeoutError:
        envelope["unavailable_reason"] = "DIAGNOSIS_TIMEOUT"
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        envelope["unavailable_reason"] = "DIAGNOSTIC_BINDING_INVALID"
    return envelope


async def build(session, row, principal: Principal, *, report_result=None):
    try:
        async with asyncio.timeout(WALL_SECONDS):
            return await _build(session, row, principal, report_result=report_result)
    except TimeoutError:
        raise HTTPException(503, "quality applicability source check timed out") from None
