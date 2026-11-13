"""RAG quality requires current authorized index + complete retrieved evidence."""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_r2_rag_retrieval import source  # noqa: F401 -- shared signed-JWT fixture

from runtime.api import auth, quality_capture
from runtime.api.auth import Principal, current_principal
from runtime.quality import common, datasets
from runtime.rag import ingestion, quality, retrieval
from runtime.rag.models import RagChunk, RagDocument
from runtime.run.invariant import message_hash
from runtime.state import db

OWNER = Principal("human:rag-quality", tenant_id="rag-quality", auth_method="user", token="synthetic-only")  # noqa: S106


@pytest.fixture
async def context(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/rag-quality.db")
    async with engine.begin() as connection:
        await connection.run_sync(db.Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "SessionLocal", sessions)
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(auth, "settings", replace(auth.settings, auth_required=True, runtime_env="dev"))
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    document_id = str(uuid4())
    content = "本地合成测试：蓝鲸项目的测试负责人是合成人员甲。"
    chunks = ingestion.chunk_text(content)
    async with sessions() as session:
        document = RagDocument(
            document_id=document_id,
            tenant_id=OWNER.tenant_id,
            owner=OWNER.subject,
            version="1",
            filename="synthetic.txt",
            content=content,
            content_sha256=ingestion.sha(content),
            index_digest=ingestion.index_digest(content, chunks),
            subjects=[OWNER.subject],
            groups=[],
            roles=[],
            request_id=str(uuid4()),
            request_digest="a" * 64,
        )
        session.add(document)
        session.add_all([RagChunk(document_id=document_id, chunk_id=f"{document_id}:{chunk['ordinal']}", **chunk) for chunk in chunks])
        agent = db.AgentVersion(
            agent_id="rag-quality-agent",
            version="1",
            tenant_id=OWNER.tenant_id,
            harness="mock",
            model_alias="mock",
            system_prompt="synthetic",
            config={
                "tools": [],
                "synthetic_rag": {"document_id": document_id, "version": "1", "sha256": document.index_digest, "top_k": 1},
            },
            revision=1,
        )
        session.add(agent)
        await session.flush()
        result = retrieval.search_document(
            document, list((await session.scalars(select(RagChunk))).all()), retrieval.config_of(agent.config), "蓝鲸负责人"
        )
        inputs = [{"role": "user", "content": "蓝鲸负责人"}]
        session.add(
            db.Run(
                run_id="run_rag_quality",
                tenant_id=OWNER.tenant_id,
                subject=OWNER.subject,
                agent_id=agent.agent_id,
                agent_version="1",
                model_alias="mock",
                state="completed",
                last_seq=4,
            )
        )
        session.add(db.RunInput(run_id="run_rag_quality", messages=inputs, fingerprint=message_hash(inputs)))
        rows = [
            (
                "run.created",
                {
                    "quality_source": common.source_binding(agent),
                    "agent_id": agent.agent_id,
                    "agent_version": "1",
                    "subject": OWNER.subject,
                    "model_alias": "mock",
                    "initial_messages_hash": message_hash(inputs),
                },
            ),
            ("rag.retrieved", result.payload()),
            ("model.response", {"text": result.answer}),
            ("run.state_changed", {"to": "completed"}),
        ]
        session.add_all(
            [db.RunEventRow(run_id="run_rag_quality", seq=i, type=kind, payload=payload) for i, (kind, payload) in enumerate(rows, 1)]
        )
        await session.commit()
    app = FastAPI()
    app.include_router(quality_capture.router)
    app.dependency_overrides[current_principal] = lambda: OWNER
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rag.test") as http:
        yield http, sessions, document_id
    await engine.dispose()


BODY = {"run_id": "run_rag_quality", "fields": ["input", "output"], "expected_last_seq": 4}


async def test_capture_and_frozen_case_keep_source_hashes_without_corpus(context):
    http, sessions, _ = context
    preview = await http.post("/v1/quality/captures/preview", json=BODY)
    assert preview.status_code == 200, preview.text
    evidence = preview.json()["rag_evidence"]
    assert evidence["matched"] is True
    assert "text" not in evidence["citations"][0]
    assert "filename" not in evidence["citations"][0]
    confirmed = await http.post(
        "/v1/quality/captures",
        json=BODY | {"request_id": str(uuid4()), "preview_digest": preview.json()["preview_digest"], "consent": True},
    )
    assert confirmed.status_code == 200, confirmed.text
    async with sessions() as session:
        cases = await datasets.captures(session, OWNER, "rag-quality-agent", [confirmed.json()["capture_id"]])
        assert cases[0]["rag_evidence"] == evidence
        assert "text" not in str(cases[0]["rag_evidence"])


@pytest.mark.parametrize("fault", ["citation", "query", "missing", "extra", "answer", "chunk", "revoke", "inactive", "profile", "order"])
async def test_preview_rejects_invalid_or_revoked_evidence(context, fault, monkeypatch):
    http, sessions, document_id = context
    async with sessions() as session:
        event = await session.get(db.RunEventRow, ("run_rag_quality", 2))
        document = await session.get(RagDocument, document_id)
        if fault == "citation":
            event.payload = event.payload | {"citations": []}
        elif fault == "query":
            event.payload = event.payload | {"query_sha256": "0" * 64}
        elif fault == "missing":
            event.type = "other.event"
        elif fault == "extra":
            event.payload = event.payload | {"untrusted": True}
        elif fault == "answer":
            answer = await session.get(db.RunEventRow, ("run_rag_quality", 3))
            answer.payload = {"text": "copied plausible answer"}
        elif fault == "chunk":
            chunk = await session.get(RagChunk, document_id + ":0")
            chunk.text = "modified corpus"
        elif fault == "revoke":
            document.subjects = []
        elif fault == "inactive":
            document.active = False
        elif fault == "order":
            answer = await session.get(db.RunEventRow, ("run_rag_quality", 3))
            event.type, answer.type = answer.type, event.type
            event.payload, answer.payload = answer.payload, event.payload
        elif fault == "profile":
            monkeypatch.delenv("RUNTIME_SYNTHETIC_RAG")
        await session.commit()
    response = await http.post("/v1/quality/captures/preview", json=BODY)
    assert response.status_code in {404, 409}, response.text


async def test_confirmed_receipt_and_freeze_reauthorize_after_revoke(context):
    http, sessions, document_id = context
    preview = (await http.post("/v1/quality/captures/preview", json=BODY)).json()
    command = BODY | {"request_id": str(uuid4()), "preview_digest": preview["preview_digest"], "consent": True}
    confirmed = (await http.post("/v1/quality/captures", json=command)).json()
    async with sessions() as session:
        document = await session.get(RagDocument, document_id)
        document.subjects = []
        await session.commit()
    assert (await http.post("/v1/quality/captures", json=command)).status_code == 404
    assert (await http.get("/v1/quality/captures/by-request/" + command["request_id"])).status_code == 404
    async with sessions() as session:
        with pytest.raises(HTTPException):
            await datasets.captures(session, OWNER, "rag-quality-agent", [confirmed["capture_id"]])


async def test_service_release_eligibility_requires_explicit_subject_not_role(context):
    _, sessions, document_id = context
    async with sessions() as session:
        agent = await session.scalar(select(db.AgentVersion))
        result = await quality.expected(session, agent, None, "蓝鲸负责人", tenant_id=OWNER.tenant_id, subject=OWNER.subject)
        assert result.citations
        document = await session.get(RagDocument, document_id)
        document.subjects = []
        document.roles = ["admin"]
        await session.commit()
        with pytest.raises(HTTPException):
            await quality.expected(session, agent, None, "蓝鲸负责人", tenant_id=OWNER.tenant_id, subject=OWNER.subject)


async def test_non_rag_agent_cannot_smuggle_retrieval_evidence(context):
    _, sessions, _ = context
    async with sessions() as session:
        agent = await session.scalar(select(db.AgentVersion))
        agent.config = {"tools": []}
        events = list((await session.scalars(select(db.RunEventRow).order_by(db.RunEventRow.seq))).all())
        with pytest.raises(HTTPException):
            await quality.validate_run(session, agent, OWNER, "蓝鲸负责人", events)


async def test_real_rag_capture_regression_report_and_revoke(source, monkeypatch):  # noqa: F811 -- pytest fixture
    from runtime.api import quality_regressions
    from runtime.loop import runner
    from runtime.quality import regression, report

    document, principal, config, _ = source
    monkeypatch.setenv("QUALITY_MIN_ITEMS", "1")
    monkeypatch.setenv("QUALITY_MIN_PASS_RATE", "1")
    agent_id = "rag-regression-" + uuid4().hex[:12]
    async with db.SessionLocal() as session:
        agent = db.AgentVersion(
            agent_id=agent_id,
            version="1",
            tenant_id=principal.tenant_id,
            harness="mock",
            model_alias="mock",
            system_prompt="synthetic",
            config=config,
            status="published",
            rollout_percent=0,
            rollout_allowlist=[principal.subject],
        )
        session.add(agent)
        await session.flush()
        inputs = [{"role": "user", "content": "\u706b\u661f\u8fd0\u8f93"}]
        run_id = "run_" + uuid4().hex[:20]
        await runner.persist_run(session, agent, principal.subject, "source", initial_messages=inputs, run_id=run_id, durable=False)
        session.add(db.RunInput(run_id=run_id, messages=inputs, fingerprint=message_hash(inputs)))
        await session.commit()
    async for _ in runner.drive(run_id, agent, principal.subject, inputs, credential=principal.token):
        pass
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        assert run.state == "completed"
        preview_body = quality_capture.PreviewBody(run_id=run_id, fields=["input", "output"], expected_last_seq=run.last_seq)
        preview, _ = await quality_capture.preview_in(session, preview_body, principal)
    command = quality_capture.ConfirmBody(
        **preview_body.model_dump(),
        request_id=str(uuid4()),
        preview_digest=preview["preview_digest"],
        consent=True,
    )
    capture = await quality_capture.confirm(command, principal)
    async with db.SessionLocal() as session:
        cases = await datasets.captures(session, principal, agent_id, [capture["capture_id"]])
        dataset = datasets.QualityDataset(
            dataset_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            subject=principal.subject,
            agent_id=agent_id,
            name="synthetic RAG",
            state="frozen",
            revision=2,
            capture_ids=[capture["capture_id"]],
            frozen_cases=cases,
        )
        dataset.dataset_digest = datasets.frozen_digest(dataset, cases)
        session.add(dataset)
        await session.commit()
    result = await quality_regressions.start(
        quality_regressions.Start(
            request_id=str(uuid4()),
            dataset_id=dataset.dataset_id,
            agent_id=agent_id,
            agent_version="1",
            expected_config_digest=common.config_digest(agent),
            consent=True,
        ),
        principal,
    )
    assert result["status"] == "COMPLETED", result
    assert result["summary"]["passed_count"] == 1, result
    child_run_id = result["children"][0]["run_id"]
    assert child_run_id != run_id
    async with db.SessionLocal() as session:
        row = await session.get(regression.QualityRegression, result["regression_id"])
        actual = await report.build(session, row, principal=principal)
        assert actual["publish_eligible"], actual
        assert await report.check_release(session, agent, actual["report_id"]) is None
        event = await session.scalar(
            select(db.RunEventRow).where(db.RunEventRow.run_id == child_run_id, db.RunEventRow.type == "rag.retrieved")
        )
        original = event.payload
        event.payload = original | {"citations": []}
        await session.commit()
        assert not (await report.build(session, row, principal=principal))["publish_eligible"]
        event.payload = original
        await session.commit()
        stored = await session.get(RagDocument, document.document_id)
        stored.subjects = []
        await session.commit()
        assert not (await report.build(session, row, principal=principal))["publish_eligible"]
        assert await report.check_release(session, agent, actual["report_id"]) is not None
