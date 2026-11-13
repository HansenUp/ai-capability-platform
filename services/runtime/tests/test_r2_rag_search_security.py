"""Independent signed-HTTP checks at vector validation, publication and content reads.

Agent rows below are fixture setup. Actual answer Runs use the production HTTP
runner; direct SQL edits are labeled fault injection, never business completion.
"""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from test_r2_rag_retrieval import source  # noqa: F401 -- real RSA/JWKS identity and private database

from ai_contract import RunEventType
from runtime.api import messages
from runtime.main import app
from runtime.quality.common import digest
from runtime.rag import vectors
from runtime.rag.models import RagDocument
from runtime.state import db


def headers(principal):
    return {"Authorization": "Bearer " + principal.token}


async def indexed_source(source):  # noqa: F811 -- shared fixture value passed by test
    document, principal, config, provider = source
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.post(f"/v1/rag/documents/{document.document_id}/vector-index", headers=headers(principal))
    assert response.status_code == 200, response.text
    vector_digest = response.json()["vector_index_digest"]
    config = deepcopy(config)
    config["synthetic_rag"]["search"] = {"mode": "hybrid", "vector_index_digest": vector_digest, "rerank": True}
    return document, principal, config, provider


async def agent_fixture(principal, config, status="published"):
    agent_id = "search-security-" + uuid4().hex[:10]
    async with db.SessionLocal() as session:
        session.add(
            db.AgentVersion(
                agent_id=agent_id,
                version="1",
                tenant_id=principal.tenant_id,
                harness="mock",
                model_alias="mock",
                system_prompt="本地合成摘录。",
                config=config,
                status=status,
                rollout_percent=0,
                rollout_allowlist=[principal.subject],
            )
        )
        await session.commit()
    return agent_id


async def actual_run(principal, config):
    agent_id = await agent_fixture(principal, config)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        answer = await http.post(
            "/v1/messages",
            headers=headers(principal),
            json={"agent_id": agent_id, "agent_version": "1", "messages": [{"role": "user", "content": "费用申领多久"}], "stream": False},
        )
        assert answer.status_code == 200, answer.text
        run_id = answer.json()["run_id"]
        events = await http.get(f"/v1/runs/{run_id}/events", headers=headers(principal))
        assert events.status_code == 200, events.text
        retrieved = [row for row in events.json() if row["type"] == "rag.retrieved"]
        assert len(retrieved) == 1 and retrieved[0]["payload"]["schema"] == "local-synthetic-rag-search-v2"
    return run_id


async def corrupt(document_id, kind):
    """Fault injection can alter both manifest and its claimed stored digest."""
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, document_id)
        index = deepcopy(row.vector_index)
        if kind == "coordinate":
            index["chunks"][0]["vector"][0] += 0.2
        elif kind == "model":
            index["embedding_model"] = "forged-model"
        elif kind == "lexicon":
            index["lexicon_digest"] = "f" * 64
        elif kind == "boolean":
            index["chunks"][0]["vector"][0] = True
        elif kind == "nan":
            index["chunks"][0]["vector"][0] = float("nan")
        row.vector_index = index
        if kind != "nan":
            row.vector_digest = digest(index)
        await session.commit()
        return row.vector_digest


@pytest.mark.parametrize("kind", ["coordinate", "model", "lexicon", "boolean", "nan"])
async def test_forged_vector_and_matching_claimed_digest_rejected_by_http(source, kind):  # noqa: F811
    document, principal, config, _ = await indexed_source(source)
    config["synthetic_rag"]["search"]["vector_index_digest"] = await corrupt(document.document_id, kind)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        for path, body in [("validate", {"config": config}), ("search", {"config": config, "query": "报销"})]:
            response = await http.post("/v1/rag/" + path, headers=headers(principal), json=body)
            assert response.status_code == 409, response.text
            assert "citations" not in response.text and "vector_index" not in response.text


async def test_invalid_search_is_never_silently_downgraded_but_legacy_still_works(source):  # noqa: F811
    _, principal, config, _ = source  # Old keyword document intentionally has no numeric index.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        valid = await http.post("/v1/rag/validate", headers=headers(principal), json={"config": config})
        assert valid.status_code == 200 and valid.json()["reference"] == config["synthetic_rag"]
        for invalid in [
            None,
            {"mode": "unknown", "vector_index_digest": "f" * 64, "rerank": False},
            {"mode": "vector", "vector_index_digest": "f" * 64, "rerank": "false"},
        ]:
            bad = deepcopy(config)
            bad["synthetic_rag"]["search"] = invalid
            response = await http.post("/v1/rag/search", headers=headers(principal), json={"config": bad, "query": "报销"})
            assert response.status_code == 409, response.text
            assert "answer" not in response.text


async def test_current_acl_precedes_any_numeric_ranking(source, monkeypatch):  # noqa: F811
    document, principal, config, _ = await indexed_source(source)
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, document.document_id)
        row.subjects = []
        await session.commit()
    calls = []

    def unexpected(*_args):
        calls.append(True)
        raise AssertionError("unauthorized ranking")

    monkeypatch.setattr(vectors, "rank", unexpected)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.post("/v1/rag/search", headers=headers(principal), json={"config": config, "query": "报销"})
    assert response.status_code == 404, response.text
    assert calls == []


async def test_actual_completed_search_run_content_denied_after_vector_corruption(source):  # noqa: F811
    document, principal, config, _ = await indexed_source(source)
    run_id = await actual_run(principal, config)
    await corrupt(document.document_id, "coordinate")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        for suffix in ["events", "stream", "inspector"]:
            response = await http.get(f"/v1/runs/{run_id}/{suffix}", headers=headers(principal))
            assert response.status_code == 404, response.text
            assert "rag.retrieved" not in response.text


async def test_loaded_search_stream_revalidates_vector_before_next_content_frame(source):  # noqa: F811
    document, principal, config, _ = await indexed_source(source)
    run_id = await actual_run(principal, config)
    stream = messages.tail_run(run_id, principal=principal)
    assert (await anext(stream)).type == RunEventType.RUN_CREATED
    await corrupt(document.document_id, "coordinate")
    remaining = [row async for row in stream]
    assert not any(getattr(row, "type", None) in {RunEventType.RAG_RETRIEVED, RunEventType.MODEL_RESPONSE} for row in remaining)
    await stream.aclose()


async def test_admin_publication_cannot_accept_corrupted_numeric_index(source):  # noqa: F811
    document, principal, config, provider = await indexed_source(source)
    agent_id = await agent_fixture(principal, config, "draft")
    await corrupt(document.document_id, "coordinate")
    token = provider.token({"sub": "alice", "tenant": principal.tenant_id, "realm_access": {"roles": ["platform-admin"]}})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://security.test") as http:
        response = await http.post(
            f"/admin/agents/{agent_id}/versions/1/publish?tenant_id={principal.tenant_id}",
            headers={"Authorization": "Bearer " + token},
            json={"rollout_percent": 0, "rollout_allowlist": [principal.subject]},
        )
    assert response.status_code == 409, response.text
    assert "RAG_VECTOR_INDEX_INVALID" in response.text
    async with db.SessionLocal() as session:
        from sqlalchemy import select

        agent = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == agent_id))
        assert agent.status == "draft"
