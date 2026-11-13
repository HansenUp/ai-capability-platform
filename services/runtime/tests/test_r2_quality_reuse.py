"""Frozen baseline reuse across candidate versions without weakening release checks."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from runtime.api import auth
from runtime.api.auth import Principal
from runtime.quality import datasets, reuse
from runtime.rag import generation, retrieval
from runtime.rag import quality as rag_quality
from runtime.state import db

OWNER = Principal(subject="human:alice", tenant_id="reuse-tests", auth_method="user", token=uuid4().hex)


@pytest.fixture(autouse=True)
def signed_mode(monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(auth.settings, auth_required=True, runtime_env="dev"))


def result():
    ref = retrieval.RagConfig(
        document_id=str(uuid4()),
        version="1",
        sha256="a" * 64,
        search={
            "mode": "hybrid",
            "vector_index_digest": "c" * 64,
            "rerank": True,
            "neural": {"embedding_digest": "d" * 64, "reranker_digest": "e" * 64},
        },
        generation={"model_digest": "b" * 64},
    )
    return retrieval.RetrievalResult(ref, retrieval.digest("question"), [], "no match")


def captured(value, persona="persona"):
    payload = value.payload() | {
        "schema": generation.SCHEMA,
        "algorithm": generation.ALGORITHM,
        "generation": {
            "model_digest": value.reference.generation.model_digest,
            "prompt_version": generation.PROMPT_VERSION,
            "prompt_sha256": retrieval.digest(generation.prompt_for(value, "question", persona)),
        },
    }
    return {"case_id": "case", "input": "question", "expected_output": "baseline", "rag_evidence": rag_quality.metadata(payload)}


def test_new_version_same_prompt_and_models_reuses_baseline():
    value = result()
    assert reuse.compare_case(captured(value), value, "persona", None) == []


@pytest.mark.parametrize(
    "change,reason",
    [
        ("model", "GENERATION_MODEL_CHANGED"),
        ("prompt", "GENERATION_PROMPT_CHANGED"),
        ("source", "RAG_SOURCE_OR_RETRIEVAL_CHANGED"),
        ("evaluation", "EVALUATION_MODEL_OR_POLICY_CHANGED"),
    ],
)
def test_changed_frozen_binding_requires_recapture(change, reason):
    value = result()
    case = captured(value)
    if change == "model":
        case["rag_evidence"]["generation"]["model_digest"] = "c" * 64
    elif change == "prompt":
        case["rag_evidence"]["generation"]["prompt_sha256"] = "d" * 64
    elif change == "source":
        case["rag_evidence"]["sha256"] = "e" * 64
    else:
        case["rag_evidence"]["generation"]["evaluation"] = {"model_digest": "f" * 64}
    assert reason in reuse.compare_case(case, value, "persona", None)


def test_profile_transition_never_silently_reuses():
    value = result()
    assert reuse.compare_case({"input": "question"}, value, "", None) == ["EXECUTION_PROFILE_CHANGED"]
    assert reuse.compare_case(captured(value), None, "", None) == ["EXECUTION_PROFILE_CHANGED"]


def test_semantic_policy_uses_embedded_digest_not_hash_of_digest_container():
    value = result()
    value = deepcopy(value)
    value.reference.generation.evaluation = retrieval.EvaluationConfig(model_digest="f" * 64, policy_version="cited-claims-nli-v1")
    case = captured(value)
    case["rag_evidence"]["generation"]["evaluation"] = value.reference.generation.evaluation.model_dump()
    case["rag_evidence"]["quality_evaluation"] = {"policy_digest": "pinned"}
    assert reuse.compare_case(case, value, "persona", {"policy_digest": "pinned"}) == []
    assert reuse.compare_case(case, value, "persona", {"policy_digest": "changed"}) == ["EVALUATION_MODEL_OR_POLICY_CHANGED"]


async def seed():
    identifier = str(uuid4())
    agent_id = "reuse-" + uuid4().hex[:10]
    cases = [{"case_id": "case", "input": "hello", "expected_output": "baseline"}]
    async with db.SessionLocal() as session:
        for version in ["1", "2"]:
            session.add(
                db.AgentVersion(
                    agent_id=agent_id,
                    version=version,
                    tenant_id=OWNER.tenant_id,
                    model_alias="mock",
                    harness="mock",
                    system_prompt="changed" if version == "2" else "old",
                    config={"tools": [], "skills": []},
                    status="published",
                )
            )
        row = datasets.QualityDataset(
            dataset_id=identifier,
            tenant_id=OWNER.tenant_id,
            subject=OWNER.subject,
            agent_id=agent_id,
            name="baseline",
            state="frozen",
            revision=2,
            capture_ids=[],
            frozen_cases=cases,
        )
        row.dataset_digest = datasets.frozen_digest(row, cases)
        session.add(row)
        await session.commit()
    return identifier


def test_existing_frozen_dataset_can_preflight_new_version_without_mutation(client):
    async def run():
        identifier = await seed()
        async with db.SessionLocal() as session:
            before = await session.get(datasets.QualityDataset, identifier)
            digest = before.dataset_digest
            revision = before.revision
            response = await reuse.inspect(session, identifier, "2", OWNER)
            assert response["compatible"] is True and response["status"] == "ready"
            assert response["next_action"] == "run_regression" and response["agent_version"] == "2"
            await session.refresh(before)
            assert before.dataset_digest == digest and before.revision == revision
            assert "expected_output" not in str(response) and "baseline" not in str(response)

    asyncio.run(run())


def test_foreign_owner_and_tenant_cannot_preflight(client):
    async def run():
        identifier = await seed()
        for principal in [
            Principal(subject="human:bob", tenant_id=OWNER.tenant_id, auth_method="user", token=uuid4().hex),
            Principal(subject=OWNER.subject, tenant_id="foreign", auth_method="user", token=uuid4().hex),
        ]:
            async with db.SessionLocal() as session:
                with pytest.raises(HTTPException) as error:
                    await reuse.inspect(session, identifier, "2", principal)
                assert error.value.status_code == 404

    asyncio.run(run())


@pytest.mark.parametrize("mode", ["tampered", "draft", "malformed", "nonfinite", "duplicate"])
def test_invalid_or_unfrozen_baseline_is_never_ready(client, mode):
    async def run():
        identifier = await seed()
        async with db.SessionLocal() as session:
            row = await session.get(datasets.QualityDataset, identifier)
            if mode == "tampered":
                row.dataset_digest = "0" * 64
            elif mode == "draft":
                row.state = "draft"
            elif mode == "malformed":
                row.frozen_cases = [None]
            elif mode == "nonfinite":
                row.frozen_cases = [row.frozen_cases[0] | {"rag_evidence": {"score": float("nan")}}]
            else:
                row.frozen_cases = row.frozen_cases * 2
                row.dataset_digest = datasets.frozen_digest(row, row.frozen_cases)
            await session.commit()
            response = await reuse.inspect(session, identifier, "2", OWNER)
            assert response["compatible"] is False and response["status"] == "unavailable"

    asyncio.run(run())


def test_unsupported_candidate_reports_unavailable_without_leaking_detail(client, monkeypatch):
    async def run():
        identifier = await seed()

        def reject(agent):
            raise HTTPException(409, "/private/model-path")

        monkeypatch.setattr(reuse.regression, "bounded", reject)
        async with db.SessionLocal() as session:
            response = await reuse.inspect(session, identifier, "2", OWNER)
            assert response["status"] == "unavailable" and "/private" not in str(response)

    asyncio.run(run())


def test_authorization_failure_is_not_swallowed(client, monkeypatch):
    async def run():
        identifier = await seed()

        def reject(agent):
            raise HTTPException(401, "expired")

        monkeypatch.setattr(reuse.regression, "bounded", reject)
        async with db.SessionLocal() as session:
            with pytest.raises(HTTPException) as error:
                await reuse.inspect(session, identifier, "2", OWNER)
            assert error.value.status_code == 401

    asyncio.run(run())
