"""Read-only diagnostic binding over synthetic actual SQLite records, 0 inference.

This fixture creates synthetic ledger records, not a model/Run execution proof.
Actual dataset/capture HMAC/child evidence/ACL loaders run unchanged. Only local
asset-policy identity is supplied as a pure fixture, never NLI/model evaluation.
"""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.api.quality_capture import POLICY as CAPTURE_POLICY
from runtime.api.quality_capture import QualityCapture
from runtime.loop.toolbroker import hmac_json
from runtime.quality import applicability as module
from runtime.quality import common, datasets, regression
from runtime.rag import faithfulness, ingestion, retrieval
from runtime.rag.models import RagChunk, RagDocument
from runtime.run.invariant import message_hash
from runtime.state import db


@pytest.fixture
async def source(monkeypatch):
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(auth, "settings", replace(auth.settings, auth_required=True, runtime_env="dev"))
    principal = Principal(
        subject="human:diagnostic-owner", tenant_id="diagnostic-tenant", auth_method="user", token="unit-context-" + uuid4().hex
    )
    policy = {"schema": faithfulness.SCHEMA, "version": faithfulness.POLICY_VERSION, "model_digest": "f" * 64, "policy_digest": "1" * 64}
    monkeypatch.setattr(faithfulness, "policy", lambda *_args: deepcopy(policy))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("No evaluation/generation in read-only applicability")

    monkeypatch.setattr(faithfulness, "evaluate", forbidden)
    from runtime.rag import generative_model, generative_model_v2

    monkeypatch.setattr(generative_model, "generate", forbidden)
    monkeypatch.setattr(generative_model_v2, "generate", forbidden)
    agent_id = "diag-" + uuid4().hex[:12]
    document_id = str(uuid4())
    dataset_id = str(uuid4())
    reg_id = str(uuid4())
    capture_id = str(uuid4())
    source_run = "run_" + uuid4().hex[:20]
    child_run = "run_" + uuid4().hex[:20]
    query = "合成设备保修多久？"
    expected = "合成设备保修三十个月。[1]"
    answer = expected * 9
    content = "合成设备保修三十个月。"
    chunks = ingestion.chunk_text(content)
    index = ingestion.index_digest(content, chunks)
    neural = {
        "document_id": document_id,
        "version": "1",
        "source_digest": index,
        "models": {"embedding_digest": "c" * 64, "reranker_digest": "d" * 64},
        "fixture_only": True,
    }
    neural_digest = common.digest(neural)
    ref = {
        "document_id": document_id,
        "version": "1",
        "sha256": index,
        "search": {"mode": "hybrid", "vector_index_digest": neural_digest, "rerank": True, "neural": neural["models"]},
        "generation": {"model_digest": "e" * 64, "evaluation": {"model_digest": "f" * 64, "policy_version": faithfulness.POLICY_VERSION}},
    }
    async with db.SessionLocal() as session:
        document = RagDocument(
            document_id=document_id,
            tenant_id=principal.tenant_id,
            owner=principal.subject,
            version="1",
            filename="unit.txt",
            content=content,
            content_sha256=ingestion.sha(content),
            index_digest=index,
            parser_version=ingestion.PARSER_VERSION,
            active=True,
            subjects=[principal.subject],
            groups=[],
            roles=[],
            neural_index=neural,
            neural_digest=neural_digest,
            request_id=str(uuid4()),
            request_digest="a" * 64,
        )
        agent = db.AgentVersion(
            agent_id=agent_id,
            version="1",
            tenant_id=principal.tenant_id,
            status="published",
            model_alias="default-chat",
            harness="mock",
            system_prompt="Synthetic",
            config={"data_class": "public", "tools": [], "synthetic_rag": ref},
            rollout_percent=100,
            rollout_allowlist=[],
        )
        session.add_all([document, agent])
        await session.flush()
        indexed_chunks = [RagChunk(document_id=document_id, chunk_id=f"{document_id}:{c['ordinal']}", **c) for c in chunks]
        session.add_all(indexed_chunks)
        keyword_ref = retrieval.RagConfig.model_validate({"document_id": document_id, "version": "1", "sha256": index})
        actual_citations = retrieval.search_document(document, indexed_chunks, keyword_ref, query).citations
        assert actual_citations and "chunk_sha256" in actual_citations[0] and "sha256" not in actual_citations[0]

        quality_source = common.source_binding(agent)

        def rag_payload(text):
            return {
                "schema": "local-generative-rag-v4",
                "algorithm": "pretrained-hybrid-neural-rerank-local-generation-v1",
                "document_id": document_id,
                "version": "1",
                "sha256": index,
                "query_sha256": retrieval.digest(query),
                "answer_sha256": retrieval.digest(text),
                "matched": True,
                "citations": deepcopy(actual_citations),
                "generation": {
                    "model_digest": "e" * 64,
                    "evaluation": ref["generation"]["evaluation"],
                    "answer_sha256": retrieval.digest(text),
                },
            }

        def events(run_id, text, rollout):
            values = [
                (
                    "run.created",
                    {
                        "agent_id": agent_id,
                        "agent_version": "1",
                        "subject": principal.subject,
                        "rollout": rollout,
                        "initial_messages_hash": message_hash([{"role": "user", "content": query}]),
                        "quality_source": quality_source,
                    },
                ),
                ("rag.retrieved", rag_payload(text)),
                ("model.response", {"text": text}),
            ]
            return [db.RunEventRow(run_id=run_id, seq=n, type=kind, payload=payload) for n, (kind, payload) in enumerate(values, 1)]

        original_events = events(source_run, expected, "candidate")
        source_hmac = hmac_json(
            {
                "protocol": "quality-capture-source-v1",
                "run_id": source_run,
                "input": [{"role": "user", "content": query}],
                "events": [{"seq": e.seq, "type": e.type, "payload": e.payload} for e in original_events],
            }
        )
        from runtime.rag.quality import metadata

        rag_evidence = metadata(rag_payload(expected))
        capture = QualityCapture(
            capture_id=capture_id,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=agent_id,
            source_run_id=source_run,
            source_binding=quality_source | {"rag_evidence": rag_evidence},
            source_digest=source_hmac,
            preview_digest="8" * 64,
            redaction_policy_version=CAPTURE_POLICY,
            fields=["input", "output"],
            input=query,
            expected_output=expected,
            request_id=str(uuid4()),
            request_digest="9" * 64,
        )
        case = {
            "case_id": capture_id,
            "capture_id": capture_id,
            "capture_digest": capture.preview_digest,
            "source_digest": source_hmac,
            "input": query,
            "expected_output": expected,
            "redaction_policy_version": CAPTURE_POLICY,
            "rag_evidence": rag_evidence,
        }
        dataset = datasets.QualityDataset(
            dataset_id=dataset_id,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=agent_id,
            name="synthetic",
            state="frozen",
            revision=1,
            capture_ids=[capture_id],
            frozen_cases=[case],
        )
        dataset.dataset_digest = datasets.frozen_digest(dataset, [case])
        rules = {"faithfulness": policy}
        binding = {
            "tenant_id": principal.tenant_id,
            "owner": principal.subject,
            "agent_id": agent_id,
            "agent_version": "1",
            "dataset_id": dataset_id,
            "dataset_revision": 1,
            "dataset_digest": dataset.dataset_digest,
            "evaluator_version": datasets.EVALUATOR_VERSION,
            "execution_policy_digest": common.digest(regression.POLICY),
            "config_digest": common.config_digest(agent),
            "snapshot_digest": common.snapshot_digest(agent),
            "policy_digest": common.digest(rules),
        }
        parent = regression.QualityRegression(
            regression_id=reg_id,
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=agent_id,
            agent_version="1",
            dataset_id=dataset_id,
            request_id=str(uuid4()),
            request_digest="7" * 64,
            status="COMPLETED",
            binding=binding,
        )
        child = regression.QualityRegressionChild(
            regression_id=reg_id,
            case_id=capture_id,
            run_id=child_run,
            state="completed",
            binding_digest=regression.case_binding(parent, capture_id),
        )
        child_events = events(child_run, answer, "quality:" + child.binding_digest)
        for rid, sid, rows in [(source_run, "original", original_events), (child_run, reg_id, child_events)]:
            session.add(
                db.Run(
                    run_id=rid,
                    tenant_id=principal.tenant_id,
                    agent_id=agent_id,
                    agent_version="1",
                    model_alias="default-chat",
                    subject=principal.subject,
                    session_id=sid,
                    state="completed",
                    last_seq=3,
                )
            )
            session.add(
                db.RunInput(
                    run_id=rid,
                    messages=[{"role": "user", "content": query}],
                    fingerprint=message_hash([{"role": "user", "content": query}]),
                )
            )
            session.add_all(rows)
        session.add_all([capture, dataset, parent, child])
        await session.commit()
    evaluation = {
        "schema": faithfulness.SCHEMA,
        "model_digest": "f" * 64,
        "policy_digest": "1" * 64,
        "status": "unknown",
        "passed": False,
        "answer_sha256": retrieval.digest(answer),
        "query_sha256": retrieval.digest(query),
        "reference_sha256": retrieval.digest(expected),
        "reason_codes": ["CLAIMS_OUTSIDE_BOUND"],
        "scores": {"faithfulness": 0.0, "semantic_relevance": 1e-08},
    }
    report = {
        "source": "runtime-quality-v1",
        "report_id": "quality:" + reg_id,
        "regression_id": reg_id,
        "binding": binding,
        "selected_count": 1,
        "policy": rules,
        "publish_eligible": False,
        "quality_evaluation": {
            "schema": "rag-faithfulness-report-v1",
            "cases": [{"case_id": capture_id, "run_id": child_run, "quality_evaluation": evaluation}],
        },
    }
    return SimpleNamespace(
        principal=principal,
        row=parent,
        report=report,
        capture_id=capture_id,
        document_id=document_id,
        child_run=child_run,
        source_run=source_run,
        query=query,
        answer=answer,
    )


async def inspect(source, report=None):
    async with db.SessionLocal() as session:
        return await module.build(session, source.row, source.principal, report_result=source.report if report is None else report)


@pytest.mark.asyncio
async def test_same_request_raw_report_and_exact_binding_from_real_db_hmac_chain(source):
    before = deepcopy(source.report)
    value = await inspect(source)
    assert value["unavailable_reason"] is None, value
    assert value["report"] == before and source.report == before
    diagnosis = value["diagnosis"]
    assert diagnosis["answer_claim_count"] == 9 and diagnosis["status"] == "unsupported" and diagnosis["evaluation_status"] == "unknown"
    assert value["server_source_binding"] == diagnosis["binding"]
    assert diagnosis["binding_digest"] == common.digest(value["server_source_binding"])
    assert diagnosis["binding"]["report_digest"] == common.digest(before)
    assert diagnosis["binding"]["source_run_id"] == source.child_run
    assert value["source_context"]["captured_source_run_id"] == source.source_run
    assert diagnosis["release_authorized"] is False and diagnosis["passed"] is False
    assert source.query not in str(value["server_source_binding"]) and source.answer not in str(value["server_source_binding"])


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("subject", "human:other"), ("tenant_id", "other-tenant")])
async def test_cross_owner_or_tenant_never_echoes_server_report(source, field, value):
    async with db.SessionLocal() as session:
        with pytest.raises(HTTPException) as error:
            await module.build(session, source.row, replace(source.principal, **{field: value}), report_result=source.report)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_original_capture_hmac_change_returns_unavailable_without_new_evaluation(source):
    async with db.SessionLocal() as session:
        event = await session.get(db.RunEventRow, (source.source_run, 3))
        event.payload = {"text": "mutated original"}
        await session.commit()
    result = await inspect(source)
    assert result["diagnosis"] is None and result["server_source_binding"] is None
    assert result["unavailable_reason"] == "CURRENT_SOURCE_UNAVAILABLE" and result["report"] == source.report


@pytest.mark.asyncio
async def test_report_eval_wrong_actual_answer_hash_is_not_rebound_or_repaired(source):
    report = deepcopy(source.report)
    report["quality_evaluation"]["cases"][0]["quality_evaluation"]["answer_sha256"] = "0" * 64
    result = await inspect(source, report)
    assert result["diagnosis"] is None and result["unavailable_reason"] == "DIAGNOSTIC_BINDING_INVALID"


@pytest.mark.asyncio
async def test_missing_current_server_report_does_not_fake_historical_evaluation(source):
    async with db.SessionLocal() as session:
        result = await module.build(session, source.row, source.principal)
    assert result["report"] is None and result["diagnosis"] is None and result["unavailable_reason"] == "CURRENT_SERVER_REPORT_REQUIRED"


@pytest.mark.asyncio
async def test_actual_acl_revocation_blocks_report_echo(source):
    async with db.SessionLocal() as session:
        doc = await session.get(RagDocument, source.document_id)
        doc.subjects = []
        await session.commit()
    with pytest.raises(HTTPException) as error:
        await inspect(source)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_child_input_must_be_actual_frozen_input_not_caller_text(source):
    async with db.SessionLocal() as session:
        child = await session.get(db.RunInput, source.child_run)
        child.messages = [{"role": "user", "content": "different actual question"}]
        await session.commit()
    result = await inspect(source)
    assert result["diagnosis"] is None and result["unavailable_reason"] == "CHILD_INPUT_CHANGED"


@pytest.mark.asyncio
async def test_acl_removed_by_second_connection_at_last_read_never_echoes_report(source, monkeypatch):
    actual = module._final_read
    seen = []

    async def boundary(session, principal, records):
        seen.append(True)
        if len(seen) == 2:
            async with db.SessionLocal() as other:
                doc = await other.get(RagDocument, source.document_id)
                doc.active = False
                await other.commit()
        return await actual(session, principal, records)

    monkeypatch.setattr(module, "_final_read", boundary)
    with pytest.raises(HTTPException) as error:
        await inspect(source)
    assert error.value.status_code == 404 and len(seen) == 2


@pytest.mark.asyncio
async def test_actual_target_assignment_revoked_at_last_sql_is_not_old_orm_authority(source, monkeypatch):
    from runtime.api import agent_access

    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")
    async with db.SessionLocal() as session:
        session.add(
            agent_access.AgentAccess(
                tenant_id=source.principal.tenant_id,
                agent_id=source.row.agent_id,
                groups=[],
                roles=[],
                allowlist=[source.principal.subject],
            )
        )
        await session.commit()
    actual = module._final_read
    seen = []

    async def boundary(session, principal, records):
        seen.append(True)
        if len(seen) == 2:
            async with db.SessionLocal() as other:
                access = await other.scalar(
                    select(agent_access.AgentAccess).where(agent_access.AgentAccess.agent_id == source.row.agent_id)
                )
                access.allowlist = ["human:unrelated"]
                await other.commit()
        return await actual(session, principal, records)

    monkeypatch.setattr(module, "_final_read", boundary)
    with pytest.raises(HTTPException) as error:
        await inspect(source)
    assert error.value.status_code == 404 and len(seen) == 2


@pytest.mark.asyncio
async def test_missing_or_multicase_current_evaluation_is_explicitly_unavailable(source):
    report = deepcopy(source.report)
    report["quality_evaluation"]["cases"][0]["quality_evaluation"] = None
    unavailable = await inspect(source, report)
    assert unavailable["unavailable_reason"] == "CURRENT_CASE_EVALUATION_UNAVAILABLE" and unavailable["report"] == report
    report = deepcopy(source.report)
    report["selected_count"] = True
    unavailable = await inspect(source, report)
    assert unavailable["unavailable_reason"] == "SINGLE_CASE_REQUIRED" and unavailable["diagnosis"] is None


@pytest.mark.asyncio
async def test_actual_retrieval_chunk_sha_field_is_checked_not_invented_fixture_alias(source):
    async with db.SessionLocal() as session:
        row = await session.get(db.RunEventRow, (source.child_run, 2))
        payload = deepcopy(row.payload)
        payload["citations"][0]["chunk_sha256"] = "0" * 64
        row.payload = payload
        await session.commit()
    value = await inspect(source)
    assert value["diagnosis"] is None and value["unavailable_reason"] == "CHILD_SOURCE_CHANGED"


@pytest.mark.asyncio
async def test_python_float_canonical_texts_hash_exact_rawreport_and_actual_evaluation(source):
    import hashlib
    import json

    value = await inspect(source)
    assert value["unavailable_reason"] is None
    texts = value["canonical_values"]
    assert "0.0" in texts["report"] and "1e-08" in texts["report"]
    assert "0.0" in texts["evaluation"] and "1e-08" in texts["evaluation"]
    assert json.loads(texts["report"]) == source.report
    assert json.loads(texts["evaluation"]) == source.report["quality_evaluation"]["cases"][0]["quality_evaluation"]
    assert hashlib.sha256(texts["report"].encode()).hexdigest() == value["server_source_binding"]["report_digest"]
    assert hashlib.sha256(texts["evaluation"].encode()).hexdigest() == value["diagnosis"]["evaluation_digest"]
    assert value["server_source_binding"] == value["diagnosis"]["binding"]
