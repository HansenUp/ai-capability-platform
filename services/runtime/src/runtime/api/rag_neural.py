"""Explicit current-human pretrained model metadata and immutable index build."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult

from runtime.api.auth import Principal, current_principal
from runtime.quality.common import digest
from runtime.quality.routes import QualityRoute
from runtime.rag import neural_index
from runtime.rag.ingestion import authorized_document, current_human, metadata
from runtime.rag.models import RagChunk, RagDocument
from runtime.state import db

router = APIRouter(prefix="/v1/rag", tags=["Local pretrained RAG"], route_class=QualityRoute)


@router.get("/models")
async def models(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    try:
        return {"protocol": "local-pretrained-rag-models-v1", **neural_index.catalog()}
    except neural_index.NeuralIndexError as exc:
        raise HTTPException(503, f"{exc.code}: pretrained models unavailable") from exc


@router.get("/generative-model")
async def generative_model(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    from runtime.rag.generative_model import model_catalog

    try:
        return {**model_catalog(), "protocol": "local-generative-rag-model-v1"}
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "local generative model metadata unavailable") from exc


@router.get("/evaluation-model")
async def evaluation_model(principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    from runtime.rag.faithfulness import policy
    from runtime.rag.semantic_models import model_catalog

    try:
        catalog = model_catalog()
        return {**catalog, "protocol": "local-rag-evaluation-model-v1",
                "policy": policy(catalog["manifest_digest"], "cited-claims-nli-v1")}
    except (ValueError, OSError, KeyError) as exc:
        raise HTTPException(503, "local evaluation model or policy unavailable") from exc


@router.post("/documents/{document_id}/neural-index")
async def build(document_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    current_human(principal)
    async with db.SessionLocal() as session:
        # Check ACL and owner before inspecting model availability or invoking inference.
        document = await authorized_document(session, principal, str(document_id))
        if document.owner != principal.subject:
            raise HTTPException(404, "RAG document unavailable")
        try:
            neural_index.enabled()
            chunks = list(
                (await session.scalars(select(RagChunk).where(RagChunk.document_id == str(document_id)).order_by(RagChunk.ordinal))).all()
            )
            if document.neural_index is not None or document.neural_digest is not None:
                if document.neural_index is None or document.neural_digest is None:
                    raise neural_index.NeuralIndexError("RAG_NEURAL_INDEX_INVALID", "partial pretrained index")
                neural_index.verify_index(document, chunks, document.neural_digest, document.neural_index.get("models"))
                return metadata(document)
            index = neural_index.build_index(document, chunks)
            result = await session.execute(
                update(RagDocument)
                .where(RagDocument.document_id == str(document_id), RagDocument.neural_index.is_(None), RagDocument.neural_digest.is_(None))
                .values(neural_index=index, neural_digest=digest(index))
            )
            if cast(CursorResult[Any], result).rowcount != 1:
                raise HTTPException(409, "pretrained index changed; read current document")
            session.add(
                db.Audit(
                    actor=principal.subject,
                    act=principal.actor,
                    tenant_id=principal.tenant_id,
                    auth_method=principal.auth_method,
                    action="rag.document.neural-index",
                    object=f"rag:{document_id}",
                    result="indexed",
                    detail={"neural_index_digest": digest(index), "models": index["models"]},
                )
            )
            await session.commit()
            await session.refresh(document)
            return metadata(document)
        except neural_index.NeuralIndexError as exc:
            raise HTTPException(409, f"{exc.code}: pretrained index not accepted") from exc
