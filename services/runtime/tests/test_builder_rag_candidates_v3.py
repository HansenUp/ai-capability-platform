"""Unregistered V10 four-generation candidate service: closed selector and real signed SQLite ACL."""

from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import Depends, HTTPException
from test_builder_rag_profiles_v2_runtime import verified_reference
from test_r2_rag_ingestion import headers, upload  # noqa: F401
from test_r2_rag_ingestion import setup as setup

from runtime.api.auth import Principal, current_principal
from runtime.execution import builder_rag_candidates_v3 as candidate
from runtime.execution import builder_rag_profile as factory
from runtime.quality.common import digest
from runtime.rag.models import RagDocument
from runtime.state import db


def document(filename="source.txt"):
    return {
        "document_id": str(uuid4()),
        "version": "1",
        "sha256": "a" * 64,
        "filename": filename,
        "neural_index_digest": "b" * 64,
        "embedding_manifest_digest": "c" * 64,
        "reranker_manifest_digest": "d" * 64,
    }


def profile(doc, mode, generation):
    ref = {key: doc[key] for key in ("document_id", "version", "sha256")} | {"top_k": 3}
    ident = factory.PROFILE_IDS[mode]
    if mode == "neural_generation":
        ref.update(
            search={
                "mode": "hybrid",
                "rerank": True,
                "vector_index_digest": doc["neural_index_digest"],
                "neural": {"embedding_digest": doc["embedding_manifest_digest"], "reranker_digest": doc["reranker_manifest_digest"]},
            },
            generation={"model_digest": "e" * 64, "evaluation": {"model_digest": "f" * 64, "policy_version": "cited-claims-nli-v1"}},
        )
        if generation in {"structured_v2", "structured_v3", "structured_14b_v4"}:
            ident = {
                "structured_v2": factory.PROFILE_ID_V2,
                "structured_v3": factory.PROFILE_ID_V3,
                "structured_14b_v4": factory.PROFILE_ID_V4,
            }[generation]
            ref["generation"]["policy"] = {
                "structured_v2": factory.GENERATION_POLICY_V2,
                "structured_v3": factory.GENERATION_POLICY_V3,
                "structured_14b_v4": factory.GENERATION_POLICY_V4,
            }[generation]
            if generation == "structured_14b_v4":
                ref["generation"]["model_digest"] = "7431da2cfb5c92e288a2193b52e90cdd9443eb363b7aee8cf719bd6a2c9bd676"
    return {
        "profile_id": ident,
        "mode": mode,
        "document": deepcopy(doc),
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {"data_class": "public", "tools": [], "synthetic_rag": ref},
    }


@pytest.fixture
def mocked(monkeypatch):
    docs, calls = [document()], []
    monkeypatch.setattr(factory, "human", lambda _: None)

    async def catalog(*args):
        assert args[-1] == 5
        return {"items": deepcopy(docs)}

    async def create(session, principal, did, version, sha, mode, **kwargs):
        calls.append({"document_id": did, "mode": mode, **kwargs})
        doc = next(item for item in docs if item["document_id"] == did)
        selected = {
            factory.GENERATION_POLICY_V2: "structured_v2",
            factory.GENERATION_POLICY_V3: "structured_v3",
            factory.GENERATION_POLICY_V4: "structured_14b_v4",
        }.get(kwargs.get("generation_policy"), "legacy")
        value = profile(doc, mode, selected)
        return {"protocol": "builder-rag-profile-v1", "profile": value, "selection_is_authorization": False}

    monkeypatch.setattr(factory, "catalog", catalog)
    monkeypatch.setattr(factory, "create", create)
    return docs, calls


@pytest.mark.parametrize("generation", ["legacy", "structured_v2", "structured_v3", "structured_14b_v4"])
async def test_only_actual_nn_factory_receives_explicit_policy(mocked, generation):
    docs, calls = mocked
    result = await candidate.collect(None, None, generation=generation, query=docs[0]["filename"])
    assert len(result["items"]) == 2 and result["complete"] is False and result["selection_is_authorization"] is False
    assert calls[0]["mode"] == calls[2]["mode"] == "keyword"
    assert "generation_policy" not in calls[0] and "generation_policy" not in calls[2]
    assert (
        calls[1].get("generation_policy")
        == (
            {
                "legacy": None,
                "structured_v2": factory.GENERATION_POLICY_V2,
                "structured_v3": factory.GENERATION_POLICY_V3,
                "structured_14b_v4": factory.GENERATION_POLICY_V4,
            }[generation]
        )
    )
    assert [item["profile_ref"] for item in result["items"]] == [candidate.legacy.profile_ref(item["profile"]) for item in result["items"]]


@pytest.mark.parametrize(
    "generation,query",
    [
        (None, "source.txt"),
        (False, "source.txt"),
        ("unknown", "source.txt"),
        ("structured_v2", ""),
        ("legacy", "  "),
        ("legacy", "a" * 2001),
    ],
)
async def test_invalid_selection_has_no_catalog_or_template_calls(mocked, generation, query):
    _, calls = mocked
    with pytest.raises(HTTPException) as exc:
        await candidate.collect(None, None, generation=generation, query=query)
    assert exc.value.status_code == 422 and calls == []


async def test_exact_filename_selects_nonlatest_and_ambiguous_stops_before_templates(mocked):
    docs, calls = mocked
    docs.append(document("other.txt"))
    value = await candidate.collect(None, None, generation="structured_v2", query="Please use other.txt")
    assert value["document"]["filename"] == "other.txt"
    calls.clear()
    with pytest.raises(HTTPException) as exc:
        await candidate.collect(None, None, generation="legacy", query="source.txt other.txt")
    assert exc.value.detail == {"code": "RAG_CANDIDATES_AMBIGUOUS"} and calls == []


@pytest.mark.parametrize("status", [401, 403, 404, 503])
async def test_auth_errors_hard_stop_and_missing_model_never_becomes_legacy_nn(mocked, monkeypatch, status):
    docs, _ = mocked
    original = factory.create

    async def refused(*args, **kwargs):
        if args[-1] == "neural_generation":
            raise HTTPException(status, "fixed source refusal")
        return await original(*args, **kwargs)

    monkeypatch.setattr(factory, "create", refused)
    if status in {401, 403, 404}:
        with pytest.raises(HTTPException) as exc:
            await candidate.collect(None, None, generation="structured_v2", query="source.txt")
        assert exc.value.status_code == status
    else:
        value = await candidate.collect(None, None, generation="structured_v2", query="source.txt")
        assert [x["profile"]["mode"] for x in value["items"]] == ["keyword"]
        assert value["unavailable"] == [{"mode": "neural_generation", "code": "RAG_TEMPLATE_UNAVAILABLE"}]


async def test_source_generation_mismatch_is_not_repaired(mocked, monkeypatch):
    original = factory.create

    async def wrong(*args, **kwargs):
        return await original(*args)  # Simulate a source ignoring the explicit selector.

    monkeypatch.setattr(factory, "create", wrong)
    with pytest.raises(HTTPException) as exc:
        await candidate.collect(None, None, generation="structured_v2", query="source.txt")
    assert exc.value.status_code == 502


@pytest.mark.anyio
async def test_signed_sqlite_last_acl_revoke_discards_prior_profiles(setup, monkeypatch):
    http, _, _ = setup
    doc = upload(setup)[0].json()
    async with db.SessionLocal() as session:
        row = await session.get(RagDocument, doc["document_id"])
        row.neural_index = {"models": {"embedding_digest": "b" * 64, "reranker_digest": "c" * 64}}
        row.neural_digest = digest(row.neural_index)
        await session.commit()
    monkeypatch.setattr(factory, "neural_reference", verified_reference)
    original = factory.create

    async def revoke_after_nn(*args, **kwargs):
        value = await original(*args, **kwargs)
        if args[-1] == "neural_generation":
            async with db.SessionLocal() as fresh:
                row = await fresh.get(RagDocument, doc["document_id"])
                row.active = False
                await fresh.commit()
        return value

    monkeypatch.setattr(factory, "create", revoke_after_nn)

    async def test_only_endpoint(principal: Principal = Depends(current_principal)):
        async with db.SessionLocal() as session:
            return await candidate.collect(session, principal, generation="structured_v2", query=doc["filename"])

    http.app.add_api_route("/__test/candidate-v2", test_only_endpoint)
    response = http.get("/__test/candidate-v2", headers=headers(setup))
    assert response.status_code == 404 and "items" not in response.json()


@pytest.mark.parametrize(
    "requested,supplied",
    [("structured_v3", "structured_v2"), ("structured_v2", "structured_v3"), ("legacy", "structured_v3"), ("structured_v3", "legacy")],
)
def test_generation_profile_id_and_policy_must_both_match_actual_request(requested, supplied):
    doc = document()
    with pytest.raises(HTTPException) as exc:
        candidate.validate_profile(profile(doc, "neural_generation", supplied), doc, "neural_generation", requested)
    assert exc.value.status_code == 502
