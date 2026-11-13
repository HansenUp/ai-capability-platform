"""Independent actual-model failures; SQL/file edits are private fault injection only.

Real model output is never replaced by a canned successful answer. The generated
text modified in the citation rejection test is deliberately invalid fault data.
"""
from __future__ import annotations

import json
import os
import shutil
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_r2_rag_retrieval import source  # noqa: F401 -- signed identities and isolated migrated DB
from test_r2_rag_search_security import agent_fixture

from runtime.main import app
from runtime.rag import execution, quality, retrieval
from runtime.rag import generative_model as model
from runtime.rag.models import RagDocument
from runtime.state import db

QUERY = "这台设备的保修期是多久？"
PROMPT = "资料[1]：设备保修30个月。问题：保修多久？只输出简短答案，必须标明[1]引用。"


@pytest.fixture
def actual_models(monkeypatch):
    monkeypatch.setenv("RUNTIME_RAG_NEURAL", "1")
    monkeypatch.setenv("RUNTIME_RAG_GENERATIVE", "1")
    spec = model.model_catalog()
    if not spec["available"]:
        if os.environ.get("RUNTIME_RAG_REQUIRE_GENERATIVE") == "1":
            pytest.fail("required actual local generative model unavailable")
        pytest.skip("explicit local generative model required")
    return spec


def headers(principal):
    return {"Authorization": "Bearer " + principal.token}


async def setup_agent(source, config_extra=None):  # noqa: F811 -- shared fixture value
    _, principal, _, _ = source
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        uploaded = await http.post("/v1/rag/documents", json={
            "request_id": str(uuid4()), "filename": "synthetic-security.txt", "synthetic": True,
            "content": "设备保修期限为30个月。保修期间出现故障，可以申请免费维修。此为本地合成保修资料。",
        })
        assert uploaded.status_code == 201, uploaded.text
        doc = uploaded.json()
        built = await http.post("/v1/rag/documents/" + doc["document_id"] + "/neural-index")
        assert built.status_code == 200, built.text
        doc = built.json()
    config = {"tools": [], "synthetic_rag": {
        "document_id": doc["document_id"], "version": "1", "sha256": doc["sha256"], "top_k": 1,
        "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": doc["neural_index_digest"],
                   "neural": {"embedding_digest": doc["embedding_manifest_digest"], "reranker_digest": doc["reranker_manifest_digest"]}},
        "generation": {"model_digest": model.public_manifest()["manifest_digest"]},
    }, **(config_extra or {})}
    ident = await agent_fixture(principal, config)
    return principal, doc, config, ident


async def message(principal, ident):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        return await http.post("/v1/messages", json={"agent_id": ident, "agent_version": "1", "stream": False,
                                                     "messages": [{"role": "user", "content": QUERY}]})


async def stored_events(ident):
    async with db.SessionLocal() as session:
        run = await session.scalar(select(db.Run).where(db.Run.agent_id == ident))
        assert run is not None
        events = list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == run.run_id))).all())
        return run, events


def test_warm_cache_still_rejects_missing_installation(actual_models, monkeypatch, tmp_path):
    answer = model.generate(PROMPT, actual_models["manifest_digest"])
    assert answer["input_tokens"] > 0 and answer["output_tokens"] > 0
    monkeypatch.setenv("RUNTIME_RAG_GENERATIVE_ROOT", str(tmp_path / "missing"))
    with pytest.raises(model.GenerativeModelError):
        model.generate(PROMPT, actual_models["manifest_digest"])
    assert not model.model_catalog()["available"]


@pytest.mark.parametrize("artifact", ["weight", "executable", "tokenizer_executable"])
def test_warm_cache_rejects_same_size_artifact_tamper(actual_models, monkeypatch, tmp_path, artifact):
    original = model._root()
    copied = tmp_path / "private-fault-model"
    try:
        for name in actual_models["files"]:
            target = copied / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original / name, target)
            target.chmod(0o700 if name.startswith("engine/") else 0o600)
        monkeypatch.setenv("RUNTIME_RAG_GENERATIVE_ROOT", str(copied))
        assert model.generate(PROMPT, actual_models["manifest_digest"])["output_tokens"] > 0
        path = copied / actual_models[artifact]
        with path.open("r+b") as stream:
            first = stream.read(1)
            stream.seek(0)
            stream.write(bytes([first[0] ^ 1]))
        with pytest.raises(model.GenerativeModelError) as error:
            model.generate(PROMPT, actual_models["manifest_digest"])
        assert error.value.code == "RAG_GENERATIVE_MODEL_INVALID"
        assert not model.model_catalog()["available"]
    finally:
        shutil.rmtree(copied, ignore_errors=True)


async def test_malformed_lock_is_controlled_and_catalog_has_no_local_paths(source, actual_models, monkeypatch, tmp_path):  # noqa: F811
    _, principal, _, _ = source
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        valid = await http.get("/v1/rag/generative-model")
        assert valid.status_code == 200, valid.text
        assert valid.json()["protocol"] == "local-generative-rag-model-v1"
        assert valid.json()["available"]
        assert str(model._root()) not in valid.text and principal.token not in valid.text
        fake_source = tmp_path / "source"
        (fake_source / "docs/models").mkdir(parents=True)
        malformed = deepcopy(actual_models)
        malformed.pop("revision")
        (fake_source / "docs/models/rag-generative-model.json").write_text(json.dumps(malformed))
        monkeypatch.setattr(model, "_source_root", lambda: fake_source)
        rejected = await http.get("/v1/rag/generative-model")
        assert rejected.status_code == 503, rejected.text
        assert str(fake_source) not in rejected.text


async def test_invalid_config_and_unauthorized_source_never_reach_generation(source, actual_models, monkeypatch):  # noqa: F811
    principal, doc, config, _ = await setup_agent(source)
    calls = []

    async def unexpected(*args, **kwargs):
        calls.append(1)
        raise AssertionError("generation must follow configuration and ACL checks")

    monkeypatch.setattr(model, "generate_async", unexpected)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        invalid = deepcopy(config)
        invalid["synthetic_rag"]["generation"] = None
        response = await http.post("/v1/rag/search", json={"config": invalid, "query": QUERY})
        assert response.status_code == 409
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            document.subjects = []
            await session.commit()
        denied = await http.post("/v1/rag/search", json={"config": config, "query": QUERY})
        assert denied.status_code in {403, 404}, denied.text
    assert not calls


async def test_actual_prompt_budget_rejection_precedes_generation(source, actual_models, monkeypatch):  # noqa: F811
    principal, _, _, ident = await setup_agent(source, {"context_metering": {"limits": {"retrieval": 1}}})
    calls = []

    async def unexpected(*args, **kwargs):
        calls.append(1)
        raise AssertionError("a denied budget may not generate")

    monkeypatch.setattr(model, "generate_async", unexpected)
    await message(principal, ident)
    run, events = await stored_events(ident)
    assert str(run.state) == "failed"
    assert any(event.payload.get("code") == "CONTEXT_INPUT_BUDGET_EXCEEDED" for event in events)
    assert not calls
    assert not any(event.type in {"rag.retrieved", "model.response"} for event in events)


async def test_revocation_during_actual_generation_exposes_no_answer(source, actual_models, monkeypatch):  # noqa: F811
    principal, doc, _, ident = await setup_agent(source)
    actual = model.generate_async
    calls = []

    async def revoke_after_actual_model(*args, **kwargs):
        answer = await actual(*args, **kwargs)
        calls.append(answer["output_tokens"])
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            document.subjects = []
            await session.commit()
        return answer

    monkeypatch.setattr(model, "generate_async", revoke_after_actual_model)
    await message(principal, ident)
    run, events = await stored_events(ident)
    assert calls and calls[0] > 0
    assert str(run.state) == "failed"
    assert not any(event.type in {"rag.retrieved", "model.response"} for event in events)
    assert any(event.payload.get("code") == "RAG_SOURCE_UNAVAILABLE" for event in events)


async def test_quality_rechecks_revocation_after_actual_generation(source, actual_models, monkeypatch):  # noqa: F811
    principal, doc, _, ident = await setup_agent(source)
    actual = model.generate_async

    async def revoke_after_actual_model(*args, **kwargs):
        answer = await actual(*args, **kwargs)
        async with db.SessionLocal() as other:
            document = await other.get(RagDocument, doc["document_id"])
            document.subjects = []
            await other.commit()
        return answer

    monkeypatch.setattr(model, "generate_async", revoke_after_actual_model)
    from fastapi import HTTPException
    async with db.SessionLocal() as session:
        agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == ident, db.AgentVersion.version == "1"))
        with pytest.raises(HTTPException):
            await quality.expected(session, agent, principal, QUERY)


@pytest.mark.parametrize("fault_text,code", [
    ("设备保修30个月。[99]", "RAG_GENERATION_CITATION_INVALID"),
    ("[1]", "RAG_GENERATION_OUTPUT_INVALID"),
])
async def test_actual_generation_bad_citation_never_falls_back_to_extract(source, actual_models, monkeypatch, fault_text, code):  # noqa: F811
    principal, _, _, ident = await setup_agent(source)
    actual = model.generate_async

    async def invalid_citation(*args, **kwargs):
        generated = await actual(*args, **kwargs)
        # Deliberate fault injection after actual inference, never a success fixture.
        return generated | {"text": fault_text}

    monkeypatch.setattr(model, "generate_async", invalid_citation)
    await message(principal, ident)
    run, events = await stored_events(ident)
    assert str(run.state) == "failed"
    assert not any(event.type in {"rag.retrieved", "model.response"} for event in events)
    assert any(event.payload.get("code") == code for event in events)


async def test_completed_run_content_and_publish_validation_reject_missing_generator(source, actual_models, monkeypatch, tmp_path):  # noqa: F811
    principal, _, _, ident = await setup_agent(source)
    response = await message(principal, ident)
    assert response.status_code == 200, response.text
    run, events = await stored_events(ident)
    assert str(run.state) == "completed"
    assert any(event.type == "rag.retrieved" and event.payload["schema"] == "local-generative-rag-v4" for event in events)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        followed = await http.get(f"/v1/runs/{run.run_id}/stream")
        assert followed.status_code == 200 and "model.response" in followed.text, followed.text
        assert '"stop_reason":"end_turn"' in followed.text.replace(" ", ""), followed.text
    monkeypatch.setenv("RUNTIME_RAG_GENERATIVE_ROOT", str(tmp_path / "missing-generator"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        denied = await http.get(f"/v1/runs/{run.run_id}/events")
        assert denied.status_code == 404, denied.text
    async with db.SessionLocal() as session:
        agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == ident, db.AgentVersion.version == "1"))
        with pytest.raises(retrieval.RagError, match="unavailable"):
            await execution.validate(agent, principal.token, principal.subject)


async def test_search_rechecks_revocation_before_returning_actual_answer(source, actual_models, monkeypatch):  # noqa: F811
    principal, doc, config, _ = await setup_agent(source)
    actual = model.generate_async
    generated_tokens = []

    async def revoke_after_actual_model(*args, **kwargs):
        generated = await actual(*args, **kwargs)
        generated_tokens.append(generated["output_tokens"])
        async with db.SessionLocal() as session:
            document = await session.get(RagDocument, doc["document_id"])
            document.subjects = []
            await session.commit()
        return generated

    monkeypatch.setattr(model, "generate_async", revoke_after_actual_model)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://security.test", headers=headers(principal)
    ) as http:
        denied = await http.post("/v1/rag/search", json={"config": config, "query": QUERY})
        assert generated_tokens and generated_tokens[0] > 0
        assert denied.status_code in {403, 404}, denied.text
        assert "answer" not in denied.json() and "citations" not in denied.json()
