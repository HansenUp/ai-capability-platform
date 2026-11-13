"""Explicit profile v2 signed API boundary; synthetic source, no generation or ONNX."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from test_builder_rag_profiles_runtime import selection
from test_r2_rag_ingestion import headers, upload  # noqa: F401
from test_r2_rag_ingestion import setup as setup

from runtime.api import builder_rag_profiles as profile_api
from runtime.execution import builder_rag_profile as factory
from runtime.quality.common import digest
from runtime.rag import faithfulness, generation_policy, generation_v2, generative_model, neural_index, semantic_models
from runtime.rag.models import RagDocument
from runtime.state import db

POLICY = "bounded-cited-chat-json-v2"


@pytest.fixture
def ragsetup(setup):
    setup[0].app.include_router(profile_api.router)
    return setup


async def source_with_index(ragsetup):
    doc = upload(ragsetup)[0].json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, doc["document_id"])
        row.neural_index = {"models": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64}}
        row.neural_digest = digest(row.neural_index)
        await session.commit()
    return doc


def verified_reference(document, chunks, reference, *, generation_policy=None):
    # Contract mock: does not assert that these models or this index actually ran.
    value = {
        **deepcopy(reference),
        "search": {
            "mode": "hybrid",
            "rerank": True,
            "vector_index_digest": document.neural_digest,
            "neural": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64},
        },
        "generation": {"model_digest": "d" * 64, "evaluation": {"model_digest": "e" * 64, "policy_version": "cited-claims-nli-v1"}},
    }
    if generation_policy is not None:
        value["generation"]["policy"] = generation_policy
    return value, "f" * 64


@pytest.mark.anyio
@pytest.mark.parametrize("policy,profile_id", [(POLICY, "local-neural-generation-json-v2"), ("bounded-cited-chat-json-v3", "local-neural-generation-json-v3"), ("bounded-cited-chat-json-14b-v4", "local-neural-generation-14b-json-v4")])
async def test_explicit_v2_profile_same_current_index_and_no_run_or_agent(ragsetup, monkeypatch, policy, profile_id):
    http, _, _ = ragsetup
    doc = await source_with_index(ragsetup)
    async with db.SessionLocal() as session:
        before_agents = await session.scalar(select(func.count()).select_from(db.AgentVersion))
        before_runs = await session.scalar(select(func.count()).select_from(db.Run))
    seen = []

    def verified(*args, **kwargs):
        seen.append(kwargs)
        return verified_reference(*args, **kwargs)

    monkeypatch.setattr(factory, "neural_reference", verified)
    old = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation"))
    new = http.post(
        "/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation") | {"generation_policy": policy}
    )
    assert old.status_code == new.status_code == 200
    old, new = old.json()["profile"], new.json()["profile"]
    assert old["profile_id"] == "local-neural-generation-v1"
    assert new["profile_id"] == profile_id
    assert seen == [{}, {"generation_policy": policy}]
    reference = new["config"]["synthetic_rag"]
    assert reference["generation"].pop("policy") == policy
    assert reference == old["config"]["synthetic_rag"]
    assert reference["generation"]["evaluation"]["policy_version"] == "cited-claims-nli-v1"
    assert new["mode"] == "neural_generation" and new["harness"] == "mock" and new["model_alias"] == "default-chat"
    async with db.SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(db.Run)) == before_runs
        assert await session.scalar(select(func.count()).select_from(db.AgentVersion)) == before_agents


@pytest.mark.parametrize(
    "mode,policy", [("keyword", POLICY), ("neural_generation", None), ("neural_generation", "unknown"), ("neural_generation", False)]
)
def test_bad_explicit_policy_never_reaches_factory(ragsetup, monkeypatch, mode, policy):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()

    async def forbidden(*args, **kwargs):
        pytest.fail("Invalid explicit request cannot reach factory")

    monkeypatch.setattr(factory, "create", forbidden)
    response = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, mode) | {"generation_policy": policy})
    assert response.status_code == 422


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["active", "index", "version"])
async def test_v2_slow_verification_rechecks_current_source(ragsetup, monkeypatch, change):
    http, _, _ = ragsetup
    doc = await source_with_index(ragsetup)
    monkeypatch.setattr(factory, "neural_reference", verified_reference)
    original = factory.ingestion.authorized_document
    calls = 0

    async def moved(session, principal, *args):
        nonlocal calls
        calls += 1
        if calls == 2:
            async with db.SessionLocal() as fresh:
                row = await fresh.get(RagDocument, doc["document_id"])
                if change == "active":
                    row.active = False
                if change == "index":
                    row.neural_index = {**row.neural_index, "changed": True}
                if change == "version":
                    row.version = "2"
                await fresh.commit()
        return await original(session, principal, *args)

    monkeypatch.setattr(factory.ingestion, "authorized_document", moved)
    response = http.post(
        "/v1/builder/rag/profiles", headers=headers(ragsetup), json=selection(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code in {404, 409}
    assert "profile" not in response.json()


@pytest.mark.parametrize("who", ["bob", "foreign_tenant"])
def test_v2_source_current_human_and_tenant_not_expanded(ragsetup, who):
    http, _, _ = ragsetup
    doc = upload(ragsetup)[0].json()
    actor = headers(ragsetup, "bob") if who == "bob" else headers(ragsetup, tenant="foreign")
    response = http.post(
        "/v1/builder/rag/profiles", headers=actor, json=selection(doc, "neural_generation") | {"generation_policy": POLICY}
    )
    assert response.status_code == 404


def test_neural_reference_uses_explicit_v2_validator_and_same_evaluator(monkeypatch):
    calls = []
    monkeypatch.setattr(
        neural_index,
        "catalog",
        lambda: {"available": True, "embedding": {"manifest_digest": "b" * 64}, "reranker": {"manifest_digest": "c" * 64}},
    )
    monkeypatch.setattr(neural_index, "verify_index", lambda *args: calls.append("index_verified"))
    monkeypatch.setattr(generative_model, "model_catalog", lambda: {"available": True, "manifest_digest": "d" * 64})
    monkeypatch.setattr(semantic_models, "model_catalog", lambda: {"available": True, "manifest_digest": "e" * 64})
    monkeypatch.setattr(generation_v2, "validate_reference", lambda ref: calls.append(ref.generation.policy))
    monkeypatch.setattr(faithfulness, "policy", lambda model, policy: {"policy_digest": "f" * 64})
    document = SimpleNamespace(neural_index={"models": {}}, neural_digest="a" * 64)
    value, evaluation = factory.neural_reference(
        document,
        [],
        {"document_id": "44a16b6c-72c3-49c6-a199-0cfb34ad86b6", "version": "1", "sha256": "a" * 64, "top_k": 3},
        generation_policy=POLICY,
    )
    assert calls == ["index_verified", POLICY]
    assert value["generation"]["policy"] == POLICY and evaluation == "f" * 64
    assert generation_policy.module_for(factory.RagConfig.model_validate(value)) is generation_v2
