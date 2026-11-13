"""Read-only factories for existing, currently authorized local synthetic RAG."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import select

from runtime.api.auth import Principal
from runtime.quality.common import digest
from runtime.rag import ingestion
from runtime.rag.models import RagChunk, RagDocument
from runtime.rag.retrieval import RagConfig, RagError

Mode = Literal["keyword", "neural_generation"]
GENERATION_POLICY_V2 = "bounded-cited-chat-json-v2"
PROFILE_ID_V2 = "local-neural-generation-json-v2"
GENERATION_POLICY_V3 = "bounded-cited-chat-json-v3"
PROFILE_ID_V3 = "local-neural-generation-json-v3"
GENERATION_POLICY_V4 = "bounded-cited-chat-json-14b-v4"
PROFILE_ID_V4 = "local-neural-generation-14b-json-v4"
_UNSET = object()
PROFILE_IDS = {"keyword": "local-synthetic-keyword-v1", "neural_generation": "local-neural-generation-v1"}


def human(principal: Principal) -> None:
    if principal.actor is not None and (
        not isinstance(principal.client_id, str) or not principal.client_id or principal.actor != f"app:{principal.client_id}"
    ):
        raise HTTPException(403, "RAG templates require the current terminal human")
    ingestion.current_human(principal)


def current_access(document: RagDocument, principal: Principal) -> None:
    # authorized_document awaits another populate_existing read after its first
    # ACL test. Evaluate the final refreshed row again, with no subsequent await.
    if not ingestion.allowed(document, principal):
        raise HTTPException(404, "RAG document unavailable")


def document_metadata(document: RagDocument) -> dict[str, Any]:
    if (
        not isinstance(document.filename, str)
        or not 5 <= len(document.filename) <= 128
        or re.fullmatch(r"[^/\\\x00-\x1f]+\.txt", document.filename) is None
        or document.version != "1"
    ):
        raise HTTPException(409, "RAG document metadata is invalid")
    if document.neural_index is not None:
        index = document.neural_index
        models = index.get("models") if type(index) is dict else None
        if (
            type(models) is not dict
            or type(document.neural_digest) is not str
            or re.fullmatch(r"[a-f0-9]{64}", document.neural_digest) is None
            or any(
                type(models.get(key)) is not str or re.fullmatch(r"[a-f0-9]{64}", models[key]) is None
                for key in ("embedding_digest", "reranker_digest")
            )
        ):
            raise HTTPException(409, "RAG neural metadata is invalid")
    value = ingestion.metadata(document)
    allowed = {
        "document_id",
        "version",
        "filename",
        "sha256",
        "content_sha256",
        "parser_version",
        "status",
        "synthetic",
        "chunk_count",
        "byte_length",
        "neural_index_digest",
        "embedding_manifest_digest",
        "reranker_manifest_digest",
    }
    return {key: item for key, item in value.items() if key in allowed}


async def catalog(session: Any, principal: Principal, limit: int = 5) -> dict[str, Any]:
    human(principal)
    if type(limit) is not int or not 1 <= limit <= 5:
        raise ValueError("RAG template catalog limit must be1..5")
    rows = list(
        (
            await session.scalars(
                select(RagDocument)
                .where(RagDocument.tenant_id == principal.tenant_id, RagDocument.active.is_(True))
                .order_by(RagDocument.created_at.desc(), RagDocument.document_id)
                .limit(200)
            )
        ).all()
    )
    items, unavailable = [], 0
    for row in rows:
        if not ingestion.allowed(row, principal):
            continue
        try:
            current = await ingestion.authorized_document(session, principal, row.document_id, row.version, row.index_digest)
            current_access(current, principal)
            items.append(document_metadata(current))
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                raise
            unavailable += 1
        if len(items) >= limit:
            break
    return {
        "protocol": "builder-rag-documents-v1",
        "items": items,
        "complete": False,
        "selection_is_authorization": False,
        "unavailable_count": unavailable,
    }


def neural_reference(
    document: RagDocument, chunks: list[RagChunk], reference: dict[str, Any], *, generation_policy: str | None = None,
    evaluation_policy: str = "cited-claims-nli-v1", evaluation_revision: int | None = None,
) -> tuple[dict[str, Any], str]:
    """Verify artifacts/index without querying, generating, writing or backfilling."""
    if evaluation_policy not in {"cited-claims-nli-v1", "cited-claims-nli-v2", "cited-scoped-atomic-nli-v1",
                                 "typed-record-canonical-nli-v1"} or (
        evaluation_policy != "cited-claims-nli-v1" and generation_policy != GENERATION_POLICY_V4
    ):
        raise RagError("RAG_EVALUATION_INPUT_INVALID", "explicit supported generation and evaluation policy required")
    if evaluation_revision is not None and (
        evaluation_policy != "cited-claims-nli-v2" or type(evaluation_revision) is not int or evaluation_revision != 2
    ):
        raise RagError("RAG_EVALUATION_INPUT_INVALID", "explicit semantic V2 revision2 required")
    from runtime.rag import evaluation_policy as assessment
    from runtime.rag import generation_policy as generation
    from runtime.rag import generative_model, neural_index, semantic_models

    if not document.neural_index or not document.neural_digest:
        raise RagError("RAG_NEURAL_INDEX_UNAVAILABLE", "explicit existing neural index required")
    models = neural_index.catalog()
    if not models.get("available"):
        raise RagError("RAG_NEURAL_MODELS_UNAVAILABLE", "local neural models unavailable")
    binding = neural_index.model_binding(models)
    neural_index.verify_index(document, chunks, document.neural_digest, binding)
    if generation_policy == GENERATION_POLICY_V4:
        from runtime.rag import generative_model14_v4
        generator = generative_model14_v4.model_catalog()
    else:
        generator = generative_model.model_catalog()
    evaluator = semantic_models.model_catalog()
    if not generator.get("available") or not evaluator.get("available"):
        raise RagError("RAG_GENERATION_OR_EVALUATION_UNAVAILABLE", "locked generation and evaluation artifacts/dependencies required")
    value = {
        **reference,
        "search": {"mode": "hybrid", "vector_index_digest": document.neural_digest, "rerank": True, "neural": binding},
        "generation": {
            "model_digest": generator["manifest_digest"],
            "evaluation": {"model_digest": evaluator["manifest_digest"], "policy_version": evaluation_policy},
        },
    }
    if generation_policy is not None:
        if generation_policy not in (GENERATION_POLICY_V2, GENERATION_POLICY_V3, GENERATION_POLICY_V4):
            raise RagError("RAG_GENERATION_INPUT_INVALID", "explicit supported generation policy required")
        value["generation"]["policy"] = generation_policy
    if evaluation_revision is not None:
        value["generation"]["evaluation"]["policy_revision"] = evaluation_revision
    parsed = RagConfig.model_validate(value)
    generation.validate_reference(parsed)
    policy = assessment.policy(evaluator["manifest_digest"], evaluation_policy, evaluation_revision)
    return parsed.model_dump(exclude_none=True), policy["policy_digest"]


async def create(
    session: Any, principal: Principal, document_id: str, version: str, sha256: str, mode: Mode, *,
    generation_policy: Any = _UNSET, evaluation_policy: Any = _UNSET, evaluation_revision: Any = _UNSET,
) -> dict[str, Any]:
    human(principal)
    v2 = generation_policy is not _UNSET
    quality_v2 = evaluation_policy is not _UNSET
    revision2 = evaluation_revision is not _UNSET
    if revision2 and (evaluation_policy != "cited-claims-nli-v2" or type(evaluation_revision) is not int or evaluation_revision != 2):
        raise HTTPException(422, "explicit semantic V2 revision2 required")
    if quality_v2 and (
        evaluation_policy not in {"cited-claims-nli-v2", "cited-scoped-atomic-nli-v1", "typed-record-canonical-nli-v1"}
        or generation_policy != GENERATION_POLICY_V4 or mode != "neural_generation"
    ):
        raise HTTPException(422, "explicit local14B V4 and semantic evaluation V2 required")
    if v2 and (generation_policy not in (GENERATION_POLICY_V2, GENERATION_POLICY_V3, GENERATION_POLICY_V4) or mode != "neural_generation"):
        raise HTTPException(422, "explicit supported neural generation policy required")
    if mode not in PROFILE_IDS:
        raise HTTPException(422, "explicit supported RAG template mode required")
    document = await ingestion.authorized_document(session, principal, document_id, version, sha256)
    current_access(document, principal)
    metadata = document_metadata(document)
    reference = RagConfig.model_validate({"document_id": document_id, "version": version, "sha256": sha256, "top_k": 3}).model_dump(
        exclude_none=True
    )
    checks: dict[str, Any] = {
        "document_integrity": True,
        "current_acl": True,
        "neural_index": False,
        "generation_model": False,
        "evaluation_model": False,
    }
    if mode == "neural_generation":
        chunks = list((await session.scalars(select(RagChunk).where(RagChunk.document_id == document_id).order_by(RagChunk.ordinal))).all())
        try:
            if revision2:
                reference, policy_digest = await asyncio.wait_for(
                    asyncio.to_thread(neural_reference, document, chunks, reference, generation_policy=generation_policy,
                                      evaluation_policy=evaluation_policy, evaluation_revision=evaluation_revision), 60
                )
            elif quality_v2:
                reference, policy_digest = await asyncio.wait_for(
                    asyncio.to_thread(neural_reference, document, chunks, reference,
                                      generation_policy=generation_policy, evaluation_policy=evaluation_policy), 60
                )
            elif v2:
                reference, policy_digest = await asyncio.wait_for(
                    asyncio.to_thread(neural_reference, document, chunks, reference, generation_policy=generation_policy), 60
                )
            else:
                reference, policy_digest = await asyncio.wait_for(asyncio.to_thread(neural_reference, document, chunks, reference), 60)
        except (ValueError, OSError, TimeoutError) as exc:
            code = getattr(exc, "code", "RAG_PROFILE_UNAVAILABLE")
            status = 409 if code == "RAG_NEURAL_INDEX_INVALID" else 503
            raise HTTPException(
                status,
                {
                    "code": code,
                    "message": ("Existing neural index and locked local models/evaluator required; "
                                "use the explicit original indexing flow, no fallback"),
                },
            ) from exc
        checks.update(neural_index=True, generation_model=True, evaluation_model=True, evaluation_policy_digest=policy_digest)
    # Slow artifact/index verification never substitutes for current permission.
    current = await ingestion.authorized_document(session, principal, document_id, version, sha256)
    current_access(current, principal)
    if mode == "neural_generation" and (
        current.neural_digest != reference["search"]["vector_index_digest"] or digest(current.neural_index) != current.neural_digest
    ):
        raise HTTPException(409, "RAG neural index changed while preparing template")
    metadata = document_metadata(current)
    profile_id = ({GENERATION_POLICY_V2: PROFILE_ID_V2, GENERATION_POLICY_V3: PROFILE_ID_V3,
                   GENERATION_POLICY_V4: PROFILE_ID_V4}[generation_policy] if v2 else PROFILE_IDS[mode])
    quality_suffix = ({"cited-claims-nli-v2": "-quality-v2", "cited-scoped-atomic-nli-v1": "-quality-record-v1",
                       "typed-record-canonical-nli-v1": "-quality-typed-v1"}[evaluation_policy]
                      if quality_v2 else "")
    return {
        "protocol": "builder-rag-profile-v1",
        "profile": {
            "profile_id": profile_id + quality_suffix + ("-r2" if revision2 else ""),
            "mode": mode,
            "document": metadata,
            "model_alias": "default-chat",
            "harness": "mock",
            "config": {"data_class": "public", "tools": [], "synthetic_rag": reference},
        },
        "selection_is_authorization": False,
        "checks": checks,
    }
