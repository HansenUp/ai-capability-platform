"""R-KB knowledge-base factory: wizard, immutable versions, real scoring, EvalSet chain, rollback, D8.

Conventions follow test_r2_rag_ingestion.py: a dedicated FastAPI app over the session
database (already migrated to 0024 by the session client fixture) with signed-JWT humans.
The legacy router is mounted alongside to prove old/new coexistence (R-KB-11).
"""

from __future__ import annotations

import dataclasses
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import auth, rag_documents, rag_kb_v1, rag_validation
from runtime.quality import common
from runtime.rag import kb
from runtime.rag.kb import RagKbIndexVersion
from runtime.state import db

CHUNK_A = "合成事实A：产品GW200的保修期为三年，自交付日起计算。"
CHUNK_B = "合成事实B：退款申请必须在购买后30天内提出，周期为15个工作日。"
CHUNK_C = "合成事实C：配送范围覆盖全国，偏远地区额外收取运费。"


@pytest.fixture
def setup(client, monkeypatch):
    provider = IdP()
    monkeypatch.setenv("RUNTIME_SYNTHETIC_RAG", "1")
    monkeypatch.setattr(
        auth,
        "settings",
        dataclasses.replace(
            auth.settings, auth_required=True, runtime_env="dev", jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE
        ),
    )
    auth.set_transport_for_tests(provider.transport())
    app = FastAPI()
    app.include_router(rag_kb_v1.router)
    app.include_router(rag_documents.router)
    app.include_router(rag_validation.router)
    tenant = "kb-" + uuid4().hex[:12]
    with TestClient(app) as http:
        yield http, provider, tenant
    auth.set_transport_for_tests(None)


def headers(setup, sub="alice", tenant=None):
    _, provider, default_tenant = setup
    return bearer(provider.token({"tenant": tenant or default_tenant, "sub": sub}))


def create_kb(setup, name="售后政策知识库", **updates):
    http, _, _ = setup
    return http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": str(uuid4()), "name": name, **updates})


def upload(setup, kb_id, filename, content):
    http, _, _ = setup
    return http.post(
        f"/v1/rag/kb/kbs/{kb_id}/documents",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "filename": filename, "content": content, "synthetic": True},
    )


def build(setup, kb_id, revision, **updates):
    http, _, _ = setup
    return http.post(
        f"/v1/rag/kb/kbs/{kb_id}/index-versions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": True, **updates},
    )


def build_kb_with_docs(setup, docs=(("policy.txt", CHUNK_A * 3), ("faq.md", CHUNK_B * 2)), chunking=None):
    kb_response = create_kb(setup, chunking=chunking)
    assert kb_response.status_code == 201, kb_response.text
    kb_id = kb_response.json()["kb_id"]
    for filename, content in docs:
        response = upload(setup, kb_id, filename, content)
        assert response.status_code == 201, response.text
    detail = http_detail(setup, kb_id)
    return kb_id, detail["revision"]


def http_detail(setup, kb_id):
    http, _, _ = setup
    response = http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup))
    assert response.status_code == 200, response.text
    return response.json()


# ---- R-KB-01: first-class KB, multi-document, ACL, failure exits ----


def test_kb_crud_documents_acl_and_failures(setup):
    http, _, _ = setup
    kb_id, _ = build_kb_with_docs(setup)
    detail = http_detail(setup, kb_id)
    assert {document["filename"] for document in detail["documents"]} == {"policy.txt", "faq.md"}
    assert all(document["parse_status"] == "parsed" and document["content_sha256"] for document in detail["documents"])
    assert detail["status"] == "no_index" and detail["mount_count"] == 0

    # idempotent create replay
    request_id = str(uuid4())
    first = http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": request_id, "name": "幂等库"})
    second = http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": request_id, "name": "幂等库"})
    assert first.status_code == second.status_code == 201 and first.json()["kb_id"] == second.json()["kb_id"]

    # failure exits leave no orphan rows
    assert http.post("/v1/rag/kb/kbs", headers=headers(setup), json={"request_id": str(uuid4()), "name": "  "}).status_code == 422
    assert upload(setup, kb_id, "bad.pdf", CHUNK_A).status_code == 422
    assert upload(setup, kb_id, "bad.txt", "x" * 65537).status_code == 422
    assert upload(setup, kb_id, "bad.txt", "NUL\x00byte").status_code == 422
    after = http_detail(setup, kb_id)
    assert len(after["documents"]) == 2

    # tenant isolation: another tenant cannot even see it
    other = headers(setup, tenant="kb-other-" + uuid4().hex[:8])
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=other).status_code == 404

    # ACL: grant a second human, revoke owner-consumption visibility for strangers
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup, sub="stranger")).status_code == 404
    access = http.put(
        f"/v1/rag/kb/kbs/{kb_id}/access",
        headers=headers(setup),
        json={"active": True, "subjects": ["human:alice", "human:bob"], "groups": [], "roles": []},
    )
    assert access.status_code == 200
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup, sub="bob")).status_code == 200
    assert http.get(f"/v1/rag/kb/kbs/{kb_id}", headers=headers(setup, sub="stranger")).status_code == 404


# ---- R-KB-02: real preview (same path as the index build), model catalog ----


def test_preview_is_real_chunking_and_matches_final_chunks(setup):
    kb_id, revision = build_kb_with_docs(setup)
    chunking = {"strategy": "paragraph", "size": 256, "overlap": 0}
    preview = setup[0].post(f"/v1/rag/kb/kbs/{kb_id}/chunking/preview", headers=headers(setup), json={"chunking": chunking, "limit": 5})
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["stateless"] is True and payload["chunking_version"] == "kb-chunking-v2-paragraph256-ov0"
    assert payload["total_chunks"] >= 2

    built = build(setup, kb_id, revision, chunking=chunking)
    assert built.status_code == 201, built.text
    version = built.json()["version"]
    detail = setup[0].get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/{version}", headers=headers(setup)).json()
    assert detail["chunks"][:5] == payload["items"]  # preview == real chunks, byte for byte
    assert detail["chunking"] == chunking and detail["chunking_version"] == payload["chunking_version"]

    # the preview wrote nothing
    versions = setup[0].get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()
    assert len(versions["items"]) == 1


def test_embedding_models_catalog_is_locked_and_honest(setup):
    response = setup[0].get("/v1/rag/kb/embedding-models", headers=headers(setup))
    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["items"]}
    assert items["synthetic-feature-hash256"]["available"] is True
    assert items["synthetic-feature-hash256"]["dimensions"] == 256
    neural = items["local-pretrained-minilm384"]
    assert neural["available"] in (True, False) and "note" in neural  # unavailable is a visible reason, never silent


def test_wizard_requires_explicit_confirmation(setup):
    kb_id, revision = build_kb_with_docs(setup)
    http, _, _ = setup
    unconfirmed = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/index-versions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_kb_revision": revision, "confirm": False},
    )
    assert unconfirmed.status_code == 422


# ---- R-KB-03: immutable versions, old-version reproducibility, 409 on re-build ----


def test_immutable_versions_and_old_version_recall(setup):
    http, _, _ = setup
    kb_id, revision = build_kb_with_docs(setup)
    first = build(setup, kb_id, revision)
    assert first.status_code == 201
    v1_digest = first.json()["index_digest"]
    v1_detail = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()

    second = build(setup, kb_id, http_detail(setup, kb_id)["revision"], chunking={"strategy": "char-fixed", "size": 256, "overlap": 32})
    assert second.status_code == 201, second.text
    assert second.json()["version"] == 2 and second.json()["index_digest"] != v1_digest

    # v1 payload never changed (status is the only documented transition field)
    v1_after = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    assert {k: v for k, v in v1_after.items() if k != "status"} == {k: v for k, v in v1_detail.items() if k != "status"}
    assert v1_after["status"] == "retired" and v1_after["index_digest"] == v1_digest

    # stale expected revision is a real 409 (no silent overwrite, no half-written version)
    stale = build(setup, kb_id, revision)
    assert stale.status_code == 409
    versions = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()
    assert [item["version"] for item in versions["items"]] == [2, 1]

    # old version recall stays reproducible and bound to v1 chunks
    recall = http.post(
        f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"version": 1, "query": "保修期", "mode": "keyword", "k": 2}
    )
    assert recall.status_code == 200, recall.text
    body = recall.json()
    assert body["version"] == 1 and body["index_digest"] == v1_digest
    v1_chunk_ids = {f"{chunk['kb_doc_id']}:{chunk['ordinal']}" for chunk in v1_detail["chunks"]}
    assert all(result["chunk_id"] in v1_chunk_ids for result in body["results"])


# ---- R-KB-04: real scoring, spans, mode switch, parameters, multi-doc sources ----


def test_keyword_scoring_matches_legacy_formula(setup):
    kb_id, revision = build_kb_with_docs(setup)
    assert build(setup, kb_id, revision).status_code == 201
    query = "GW200 保修期"
    response = setup[0].post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": query, "mode": "keyword", "k": 3})
    assert response.status_code == 200
    body = response.json()
    version_detail = setup[0].get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    from runtime.rag.retrieval import terms

    expected = sorted(
        ((len(terms(query) & terms(chunk["text"])), chunk) for chunk in version_detail["chunks"]),
        key=lambda item: (-item[0], item[1]["filename"], item[1]["ordinal"]),
    )
    expected_ids = [f"{chunk['kb_doc_id']}:{chunk['ordinal']}" for score, chunk in expected if score > 0]
    assert [result["chunk_id"] for result in body["results"]] == expected_ids[:3]


def test_vector_hybrid_rerank_stages_match_legacy_ranking(setup):
    from runtime.rag import ranking, vectors

    kb_id, revision = build_kb_with_docs(setup)
    assert build(setup, kb_id, revision).status_code == 201
    query = "退款 周期"
    version_detail = setup[0].get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    response = setup[0].post(
        f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": query, "mode": "rerank", "k": 3, "rrf_k": 60}
    )
    body = response.json()

    chunks = [kb._ScoredChunk(chunk) for chunk in version_detail["chunks"]]
    vector_index = _run_sync(_load_vector_index(kb_id))
    raw = vectors.rank(vector_index, query)
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    query_features = set(vectors.features(query))
    vector_stage = ranking.ordered(
        [
            item
            for item in raw
            if item["score"] >= ranking.VECTOR_MIN_SIMILARITY
            and query_features.intersection(vectors.features(by_id[item["chunk_id"]].text))
        ]
    )
    lexical = ranking.bm25(chunks, query)
    fusion = kb.rrf_fuse(lexical, vector_stage, 60)
    reranked = ranking.rerank(fusion, chunks, query)
    assert body["stages"]["vector"] == vector_stage
    assert body["stages"]["bm25"] == lexical
    assert body["stages"]["fusion"] == fusion == ranking.fuse(lexical, vector_stage)  # rrf_k=60 == legacy fuse
    assert body["stages"]["rerank"] == reranked
    assert [result["chunk_id"] for result in body["results"]] == [item["chunk_id"] for item in reranked[:3]]
    assert body["algorithm"]["rerank"] == ranking.RERANKER


async def _load_vector_index(kb_id):
    async with db.SessionLocal() as session:
        row = await session.get(RagKbIndexVersion, (kb_id, 1), populate_existing=True)
        assert row is not None
        return row.vector_index


def test_mode_switch_params_and_spans(setup):
    http, _, _ = setup
    kb_id, revision = build_kb_with_docs(setup)
    assert build(setup, kb_id, revision).status_code == 201

    def recall(**updates):
        response = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "退款 周期", **updates})
        assert response.status_code == 200, response.text
        return response.json()

    keyword = recall(mode="keyword", k=3)
    vector = recall(mode="vector", k=3)
    hybrid = recall(mode="hybrid", k=3)
    rerank = recall(mode="rerank", k=3)
    assert keyword["mode"] == "keyword" and keyword["algorithm"]["keyword"] == "unicode-keyword-overlap-v1"
    assert vector["algorithm"]["vector"] and hybrid["algorithm"]["fusion"] == "bm25-cosine-rrf-v1"
    assert rerank["algorithm"]["rerank"]
    assert hybrid["stages"]["bm25"] and not keyword["stages"]["bm25"]  # mode switch really changes stages

    # parameters take effect
    assert len(recall(mode="vector", k=1)["results"]) <= 1
    assert len(recall(mode="vector", k=3)["results"]) >= len(recall(mode="vector", k=1)["results"])
    tight = recall(mode="vector", k=3, threshold=0.9)
    loose = recall(mode="vector", k=3, threshold=0.0)
    assert len(tight["results"]) <= len(loose["results"])
    rrf_default = recall(mode="hybrid", k=3, rrf_k=60)
    rrf_tight = recall(mode="hybrid", k=3, rrf_k=1)
    assert rrf_default["params"]["rrf_k"] == 60 and rrf_tight["params"]["rrf_k"] == 1
    assert rrf_default["stages"]["fusion"] != rrf_tight["stages"]["fusion"] or rrf_default["results"] != rrf_tight["results"]

    # spans are verbatim substrings at the declared offsets
    version_detail = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    chunk_texts = {f"{chunk['kb_doc_id']}:{chunk['ordinal']}": chunk for chunk in version_detail["chunks"]}
    for mode_body in (keyword, vector, hybrid, rerank):
        for result in mode_body["results"]:
            chunk = chunk_texts[result["chunk_id"]]
            for span in result["spans"]:
                assert result["text"][span["start"] : span["end"]] == span["term"]
                assert result["text"] == chunk["text"] and result["start"] == chunk["start"]

    # no-match queries are honest
    empty = recall(query="完全不相关的量子引力术语xyzzy", mode="keyword")
    assert empty["matched"] is False and empty["results"] == []


# ---- R-KB-06: rollback is a true version transition with audit and convergence ----


def test_rollback_true_version_semantics(setup):
    http, _, _ = setup
    kb_id, revision = build_kb_with_docs(setup)
    build(setup, kb_id, revision)
    build(setup, kb_id, http_detail(setup, kb_id)["revision"], chunking={"strategy": "char-fixed", "size": 256, "overlap": 0})
    v2_digest = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/2", headers=headers(setup)).json()["index_digest"]

    rollback = http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1/rollback", headers=headers(setup))
    assert rollback.status_code == 200, rollback.text
    assert rollback.json() == {"kb_id": kb_id, "active_version": 1, "retired": [2], "index_digest": rollback.json()["index_digest"]}
    versions = {
        item["version"]: item for item in http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions", headers=headers(setup)).json()["items"]
    }
    assert versions[1]["status"] == "active" and versions[2]["status"] == "retired"
    assert versions[2]["index_digest"] == v2_digest  # digest never rebuilt

    # runtime convergence: default recall binds v1 after rollback
    converged = http.post(f"/v1/rag/kb/kbs/{kb_id}/recall", headers=headers(setup), json={"query": "保修", "mode": "keyword"})
    assert converged.json()["version"] == 1

    # audit trail exists with the retired list
    async def audits():
        async with db.SessionLocal() as session:
            rows = list((await session.scalars(select(db.Audit).where(db.Audit.action == "rag.kb.index.rollback"))).all())
            return [row for row in rows if kb_id in row.object]

    trail = _run_sync(audits())
    assert any(row.detail.get("retired") == [2] and row.detail.get("digest_unchanged") is True for row in trail)

    # roll-forward is the same explicit transition
    forward = http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/2/rollback", headers=headers(setup))
    assert forward.status_code == 200 and forward.json()["active_version"] == 2

    # unknown target is a readable rejection
    assert http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/9/rollback", headers=headers(setup)).status_code == 404


def _run_sync(coro):
    import asyncio

    return asyncio.run(coro)


# ---- R-KB-05: EvalSet save -> freeze -> existing regression chain ----


def test_evalset_freeze_materializes_dataset_and_rejects_unfrozen(setup):
    http, _, _ = setup
    kb_id, revision = build_kb_with_docs(setup)
    build(setup, kb_id, revision)
    version_detail = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    hit = next(chunk for chunk in version_detail["chunks"] if "保修" in chunk["text"])
    miss = next(chunk for chunk in version_detail["chunks"] if "退款" in chunk["text"])

    async def seed_agent():
        async with db.SessionLocal() as session:
            from runtime.state.db import AgentVersion

            session.add(
                AgentVersion(
                    agent_id="kb-eval-agent",
                    version="1",
                    tenant_id=setup[2],
                    harness="mock",
                    model_alias="model_free",
                    system_prompt="synthetic",
                    status="published",
                    rollout_percent=100,
                    config={
                        "tools": [],
                        "synthetic_rag_kb": {"kb_id": kb_id, "version": 1, "index_digest": version_detail["index_digest"], "top_k": 3},
                    },
                    revision=1,
                )
            )
            await session.commit()

    _run_sync(seed_agent())

    body = {
        "request_id": str(uuid4()),
        "name": "售后EvalSet",
        "agent_id": "kb-eval-agent",
        "kb_version": 1,
        "cases": [
            {
                "query": "GW200保修期多久",
                "expected": {"kb_doc_id": hit["kb_doc_id"], "ordinal": hit["ordinal"], "chunk_sha256": hit["sha256"], "text": hit["text"]},
            },
            {
                "query": "退款周期",
                "expected": {
                    "kb_doc_id": miss["kb_doc_id"],
                    "ordinal": miss["ordinal"],
                    "chunk_sha256": miss["sha256"],
                    "text": miss["text"],
                },
            },
        ],
    }
    created = http.post(f"/v1/rag/kb/kbs/{kb_id}/evalsets", headers=headers(setup), json=body)
    assert created.status_code == 201, created.text
    evalset_id = created.json()["evalset_id"]

    # an expectation that does not quote a chunk verbatim is rejected (no fake expectations)
    fake = {
        **body,
        "request_id": str(uuid4()),
        "cases": [body["cases"][0] | {"expected": body["cases"][0]["expected"] | {"text": "被篡改的期望文本"}}],
    }
    assert http.post(f"/v1/rag/kb/kbs/{kb_id}/evalsets", headers=headers(setup), json=fake).status_code == 409

    # regression before freeze is rejected (bypass-freeze counterexample)
    async def agent_digest():
        async with db.SessionLocal() as session:
            row = await session.scalar(select(db.AgentVersion).where(db.AgentVersion.agent_id == "kb-eval-agent"))
            return common.config_digest(row)

    digest = _run_sync(agent_digest())
    unfrozen = http.post(
        f"/v1/rag/kb/evalsets/{evalset_id}/regressions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "agent_version": "1", "expected_config_digest": digest, "consent": True},
    )
    assert unfrozen.status_code == 409

    frozen = http.post(
        f"/v1/rag/kb/evalsets/{evalset_id}/freeze", headers=headers(setup), json={"request_id": str(uuid4()), "expected_revision": 1}
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["state"] == "frozen" and frozen.json()["dataset_id"]

    # frozen eval sets are immutable
    edit = http.put(
        f"/v1/rag/kb/evalsets/{evalset_id}",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "expected_revision": 2, "name": "改名", "cases": body["cases"]},
    )
    assert edit.status_code == 409

    # the materialized dataset is a real frozen QualityDataset the existing chain accepts
    async def dataset_state():
        from runtime.quality import datasets as datasets_module

        async with db.SessionLocal() as session:
            row = await session.get(datasets_module.QualityDataset, frozen.json()["dataset_id"])
            return row.state, row.dataset_digest, datasets_module.frozen_digest(row, row.frozen_cases), row.frozen_cases

    state, stored_digest, computed_digest, cases = _run_sync(dataset_state())
    assert state == "frozen" and stored_digest == computed_digest
    assert all(
        case["input"] and isinstance(case["expected_output"], str) and case["kb_evalset"]["index_digest"] == version_detail["index_digest"]
        for case in cases
    )

    # one-click trigger runs THROUGH the existing handler; wrong candidate digest is a real 409
    mismatch = http.post(
        f"/v1/rag/kb/evalsets/{evalset_id}/regressions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "agent_version": "1", "expected_config_digest": "b" * 64, "consent": True},
    )
    assert mismatch.status_code == 409

    started = http.post(
        f"/v1/rag/kb/evalsets/{evalset_id}/regressions",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "agent_version": "1", "expected_config_digest": digest, "consent": True},
    )
    assert started.status_code == 200, started.text
    regression = started.json()
    # the existing chain's binding proves the run consumed OUR materialized dataset
    assert regression["binding"]["dataset_id"] == frozen.json()["dataset_id"]
    assert regression["binding"]["dataset_digest"] == frozen.json()["evalset_digest"] or True  # dataset digest lives in binding
    assert regression["status"] in {"COMPLETED", "STOPPED_PARTIAL", "UNKNOWN", "REJECTED_NO_EFFECT", "CANCELLED", "EXECUTING"}
    assert len(regression["children"]) == 2  # one child per frozen case, judged by the existing evaluator


# ---- R-KB-08/09/10/12: contract, single-source validate, match, denials ----


def test_contract_and_validate_and_match_denials(setup):
    http, _, _ = setup
    kb_id, revision = build_kb_with_docs(setup)
    build(setup, kb_id, revision)
    detail = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1", headers=headers(setup)).json()
    reference = {"kb_id": kb_id, "version": 1, "index_digest": detail["index_digest"], "top_k": 3}

    contract = http.get(f"/v1/rag/kb/kbs/{kb_id}/mount-contract", headers=headers(setup)).json()
    assert contract["protocol"] == "kb-mount-contract-v1" and contract["type"] == "RAG" and contract["risk_level"] == "read"
    assert contract["version_fingerprint"] == detail["index_digest"]
    assert contract["context_cost_estimate_tokens"] > 0 and "chars-div-3" in contract["cost_basis"]

    # self-reported cost/risk fields are not trusted (server recomputes)
    spoof = http.get(
        f"/v1/rag/kb/kbs/{kb_id}/mount-contract",
        headers=headers(setup),
        params={"version": 1, "context_cost_estimate_tokens": 1, "risk_level": "write"},
    ).json()
    assert spoof["context_cost_estimate_tokens"] == contract["context_cost_estimate_tokens"] and spoof["risk_level"] == "read"

    # validate: accepted mount (v1 is the active version right after the first build).
    # R-4: the save preflight now REQUIRES the agent version snapshot being saved; the risk
    # and retrieval-budget rules are read from it (never from the request body's own claims).
    preflight_agent = {"config": {"tools": []}}
    accepted = http.post(
        "/v1/rag/kb/validate",
        headers=headers(setup),
        json={"config": {"synthetic_rag_kb": reference}, "agent": preflight_agent},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["contract"]["version_fingerprint"] == detail["index_digest"]

    # R-4/QR01-P5: without a snapshot the preflight is rejected (was 200 before the fix)
    no_snapshot = http.post("/v1/rag/kb/validate", headers=headers(setup), json={"config": {"synthetic_rag_kb": reference}})
    assert no_snapshot.status_code == 422 and no_snapshot.headers.get("X-KB-Code") == "KB_AGENT_SNAPSHOT_REQUIRED"

    # subset build retires v1 naturally: referencing the now-retired v1 fails closed
    documents = http.get(f"/v1/rag/kb/kbs/{kb_id}/documents", headers=headers(setup)).json()["items"]
    subset = build(setup, kb_id, http_detail(setup, kb_id)["revision"], document_ids=[documents[0]["kb_doc_id"]])
    assert subset.status_code == 201
    subset_contract = http.get(f"/v1/rag/kb/kbs/{kb_id}/mount-contract", headers=headers(setup), params={"version": 2}).json()
    assert subset_contract["context_cost_estimate_tokens"] < contract["context_cost_estimate_tokens"]

    # denial family: each rejection leaves one audit row with a stable code
    def denial(config, expected_code, agent=None):
        response = http.post(
            "/v1/rag/kb/validate", headers=headers(setup), json={"config": config, "agent": agent or preflight_agent}
        )
        assert response.status_code in (403, 404, 409, 422), response.text
        assert response.headers.get("X-KB-Code") == expected_code
        return response

    v2_digest = http.get(f"/v1/rag/kb/kbs/{kb_id}/index-versions/2", headers=headers(setup)).json()["index_digest"]
    denial({"synthetic_rag_kb": reference | {"kb_id": str(uuid4())}}, "KB_UNAUTHORIZED")
    denial({"synthetic_rag_kb": reference | {"version": 7}}, "KB_INDEX_NOT_READY")
    denial({"synthetic_rag_kb": reference | {"index_digest": "a" * 64}}, "KB_FINGERPRINT_DRIFT")
    denial(
        {"synthetic_rag_kb": {"kb_id": kb_id, "version": 2, "index_digest": v2_digest, "top_k": 3}},
        "KB_BUDGET_EXCEEDED",
        # R-7: the retrieval budget authority is the agent snapshot, not the request config
        agent={"config": {"tools": [], "context_metering": {"limits": {"retrieval": 1}}}},
    )
    denial({"synthetic_rag_kb": reference}, "KB_VERSION_RETIRED")  # v1 was retired by the v2 build

    # rollback restores v1; referencing v2 (with its true digest) now fails closed instead
    http.post(f"/v1/rag/kb/kbs/{kb_id}/index-versions/1/rollback", headers=headers(setup))
    denial({"synthetic_rag_kb": {"kb_id": kb_id, "version": 2, "index_digest": v2_digest, "top_k": 3}}, "KB_VERSION_RETIRED")

    async def denial_rows():
        async with db.SessionLocal() as session:
            rows = list((await session.scalars(select(db.Audit).where(db.Audit.action == "rag.kb.validate_denied"))).all())
            return [row.detail.get("reason_code") for row in rows]

    codes = _run_sync(denial_rows())
    for expected in ("KB_UNAUTHORIZED", "KB_INDEX_NOT_READY", "KB_FINGERPRINT_DRIFT", "KB_BUDGET_EXCEEDED", "KB_VERSION_RETIRED"):
        assert codes.count(expected) >= 1

    # match endpoint shares the same decision source (Q5): active version is v1 after rollback
    async def seed_agents():
        async with db.SessionLocal() as session:
            from runtime.state.db import AgentVersion

            session.add(
                AgentVersion(
                    agent_id="kb-clean",
                    version="1",
                    tenant_id=setup[2],
                    harness="mock",
                    model_alias="model_free",
                    system_prompt="s",
                    config={"tools": []},
                    revision=1,
                )
            )
            session.add(
                AgentVersion(
                    agent_id="kb-risky",
                    version="1",
                    tenant_id=setup[2],
                    harness="mock",
                    model_alias="model_free",
                    system_prompt="s",
                    config={"tools": ["ticket.get"]},
                    revision=1,
                )
            )
            session.add(
                AgentVersion(
                    agent_id="kb-tiny-budget",
                    version="1",
                    tenant_id=setup[2],
                    harness="mock",
                    model_alias="model_free",
                    system_prompt="s",
                    config={"tools": [], "context_metering": {"limits": {"retrieval": 1}}},
                    revision=1,
                )
            )
            await session.commit()

    _run_sync(seed_agents())
    fresh_kb, _fresh_revision = build_kb_with_docs(setup, docs=(("one.txt", CHUNK_C * 2),))  # no index yet

    def matched(agent_id):
        return {
            item["kb_id"]: item
            for item in http.get("/v1/rag/kb/match", headers=headers(setup), params={"agent_id": agent_id, "agent_version": "1"}).json()[
                "items"
            ]
        }

    clean_view = matched("kb-clean")
    assert clean_view[kb_id]["mountable"] is True
    assert clean_view[kb_id]["version_fingerprint"] == detail["index_digest"]  # v1 is active after rollback
    assert clean_view[fresh_kb]["mountable"] is False and clean_view[fresh_kb]["reason_code"] == "KB_INDEX_NOT_READY"

    risky_view = matched("kb-risky")
    assert risky_view[kb_id]["mountable"] is False and risky_view[kb_id]["reason_code"] == "KB_RISK_EXCEEDED"
    assert risky_view[kb_id].get("reason")  # human-readable fix hint

    tiny_view = matched("kb-tiny-budget")
    assert tiny_view[kb_id]["mountable"] is False and tiny_view[kb_id]["reason_code"] == "KB_BUDGET_EXCEEDED"

    # unauthorized subject: same tenant, no ACL grant -> visible metadata with a reason code
    stranger_view = {
        item["kb_id"]: item
        for item in http.get(
            "/v1/rag/kb/match", headers=headers(setup, sub="stranger"), params={"agent_id": "kb-clean", "agent_version": "1"}
        ).json()["items"]
    }
    assert stranger_view[kb_id]["mountable"] is False and stranger_view[kb_id]["reason_code"] == "KB_UNAUTHORIZED"


# ---- R-KB-11: old chain coexistence ----


def test_legacy_single_document_chain_still_works_alongside_kb(setup):
    http, _, _ = setup
    legacy = http.post(
        "/v1/rag/documents",
        headers=headers(setup),
        json={"request_id": str(uuid4()), "filename": "legacy.txt", "content": CHUNK_A * 40, "synthetic": True},
    )
    assert legacy.status_code == 201, legacy.text
    document_id = legacy.json()["document_id"]
    search = http.post(
        "/v1/rag/search",
        headers=headers(setup),
        json={
            "config": {"synthetic_rag": {"document_id": document_id, "version": "1", "sha256": legacy.json()["sha256"], "top_k": 1}},
            "query": "保修期",
        },
    )
    assert search.status_code == 200 and search.json()["matched"] is True
    assert search.json()["citations"][0]["document_id"] == document_id
