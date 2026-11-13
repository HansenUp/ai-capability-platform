"""Immutable real pretrained ONNX embeddings and neural cross-encoder ranking.

Inference is CPU-only and offline. Model manifests and numerical stage evidence
are bound to the fixed Agent reference; legacy synthetic indexes are untouched.
"""

from __future__ import annotations

import math
import os
from typing import Any

from sqlalchemy import select

from runtime.api import auth
from runtime.quality.common import digest
from runtime.rag import ranking
from runtime.rag.retrieval import RagError, RetrievalResult
from runtime.rag.retrieval import digest as text_digest
from runtime.state import db

PROTOCOL = "local-pretrained-vector-index-v1"
SCHEMA = "local-pretrained-rag-v3"
ALGORITHM = "pretrained-onnx-cosine-rrf-neural-rerank-v1"
MIN_SIMILARITY = 0.3
MAX_CHUNKS = 16


class NeuralIndexError(RagError):
    pass


def enabled() -> None:
    if (
        os.environ.get("RUNTIME_RAG_NEURAL") != "1"
        or auth.settings.runtime_env != "dev"
        or db.engine.url.get_backend_name() != "sqlite"
        or not auth.settings.auth_required
    ):
        raise NeuralIndexError("RAG_NEURAL_PROFILE_UNAVAILABLE", "local pretrained RAG profile unavailable")


def catalog() -> dict[str, Any]:
    enabled()
    from runtime.rag import neural_models

    try:
        return neural_models.model_catalog()
    except neural_models.NeuralModelError as exc:
        raise NeuralIndexError(exc.code, "local pretrained model manifests unavailable") from exc


def model_binding(value: dict[str, Any]) -> dict[str, str]:
    return {"embedding_digest": value["embedding"]["manifest_digest"], "reranker_digest": value["reranker"]["manifest_digest"]}


def _assert_models(models: Any) -> dict[str, Any]:
    enabled()
    from runtime.rag import neural_models

    try:
        binding = models.model_dump() if hasattr(models, "model_dump") else models
        # Catalog checks current artifact bytes; compare both requested manifests.
        value = neural_models.model_catalog()
        if not value.get("available") or model_binding(value) != binding:
            raise NeuralIndexError("RAG_NEURAL_MODELS_INVALID", "model manifest binding mismatch")
        return value
    except neural_models.NeuralModelError as exc:
        raise NeuralIndexError(exc.code, "local pretrained model verification failed") from exc
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NeuralIndexError):
            raise
        raise NeuralIndexError("RAG_NEURAL_MODELS_INVALID", "model manifest binding invalid") from exc


def _embed(texts: list[str]) -> list[list[float]]:
    from runtime.rag import neural_models

    try:
        values = neural_models.embed_texts(texts)
    except neural_models.NeuralModelError as exc:
        raise NeuralIndexError(exc.code, "pretrained embedding inference failed") from exc
    if len(values) != len(texts):
        raise NeuralIndexError("RAG_NEURAL_INFERENCE_FAILED", "embedding result count mismatch")
    return values


def _value(chunk: Any, name: str) -> Any:
    return chunk[name] if isinstance(chunk, dict) else getattr(chunk, name)


def build_index(document: Any, chunks: list[Any], models: Any | None = None) -> dict[str, Any]:
    enabled()
    value = catalog() if models is None else _assert_models(models)
    if not value.get("available"):
        raise NeuralIndexError("RAG_NEURAL_MODELS_UNAVAILABLE", "local pretrained models not installed")
    binding = model_binding(value)
    if not chunks or len(chunks) > MAX_CHUNKS:
        raise NeuralIndexError("RAG_NEURAL_INDEX_LIMIT", "pretrained local index requires 1..16 chunks")
    vectors = _embed([_value(chunk, "text") for chunk in chunks])
    dimensions = value["embedding"]["dimensions"]
    for vector in vectors:
        if len(vector) != dimensions or not all(type(v) in (int, float) and math.isfinite(v) for v in vector):
            raise NeuralIndexError("RAG_NEURAL_INFERENCE_FAILED", "embedding dimensions or values invalid")
    return {
        "protocol": PROTOCOL,
        "document_id": document.document_id,
        "version": document.version,
        "source_digest": document.index_digest,
        "models": binding,
        "model_manifests": value,
        "chunks": [
            {
                "chunk_id": f"{document.document_id}:{_value(chunk, 'ordinal')}",
                "ordinal": _value(chunk, "ordinal"),
                "chunk_sha256": _value(chunk, "sha256"),
                "vector": vector,
            }
            for chunk, vector in zip(chunks, vectors, strict=True)
        ],
    }


def verify_index(document: Any, chunks: list[Any], expected_digest: str, models: Any) -> dict[str, Any]:
    if document.neural_index is None or document.neural_digest is None:
        raise NeuralIndexError("RAG_NEURAL_INDEX_UNAVAILABLE", "pretrained index is not built")
    try:
        expected = build_index(document, chunks, models)
        expected_sha = digest(expected)
        if digest(document.neural_index) != expected_sha or document.neural_digest != expected_sha or expected_digest != expected_sha:
            raise ValueError("mismatch")
        return expected
    except NeuralIndexError:
        raise
    except (TypeError, KeyError, ValueError, OverflowError) as exc:
        raise NeuralIndexError("RAG_NEURAL_INDEX_INVALID", "pretrained index integrity mismatch") from exc


async def verify_for_reference(session: Any, document: Any, expected_digest: str, models: Any) -> dict[str, Any]:
    from runtime.rag.models import RagChunk

    chunks = list(
        (await session.scalars(select(RagChunk).where(RagChunk.document_id == document.document_id).order_by(RagChunk.ordinal))).all()
    )
    return verify_index(document, chunks, expected_digest, models)


def _ordered(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(type(row["score"]) not in (int, float) or not math.isfinite(row["score"]) for row in values):
        raise NeuralIndexError("RAG_NEURAL_INFERENCE_FAILED", "neural score is not finite")
    ordered = sorted(values, key=lambda row: (-row["score"], row["ordinal"]))[: ranking.CANDIDATE_LIMIT]
    return [
        {"chunk_id": row["chunk_id"], "ordinal": row["ordinal"], "score": round(float(row["score"]), 8), "rank": rank}
        for rank, row in enumerate(ordered, 1)
    ]


def search_neural(document: Any, chunks: list[Any], reference: Any, query: str) -> RetrievalResult:
    from runtime.rag import neural_models
    from runtime.rag.retrieval import NO_MATCH

    search = reference.search
    index = verify_index(document, chunks, search.vector_index_digest, search.neural)
    query_vector = _embed([query])[0]
    norm = math.sqrt(sum(v * v for v in query_vector))
    scores = []
    for row in index["chunks"]:
        vector = row["vector"]
        vnorm = math.sqrt(sum(v * v for v in vector))
        score = sum(a * b for a, b in zip(query_vector, vector, strict=True)) / (norm * vnorm) if norm and vnorm else 0.0
        if score >= MIN_SIMILARITY:
            scores.append({"chunk_id": row["chunk_id"], "ordinal": row["ordinal"], "score": score})
    vector_stage = _ordered(scores)
    lexical = ranking.bm25(chunks, query) if search.mode == "hybrid" else []
    fusion = ranking.fuse(lexical, vector_stage) if search.mode == "hybrid" else []
    candidates = fusion if search.mode == "hybrid" else vector_stage
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    reranked: list[dict[str, Any]] = []
    if search.rerank and candidates:
        try:
            logits = neural_models.rerank_pairs(query, [by_id[row["chunk_id"]].text for row in candidates])
        except neural_models.NeuralModelError as exc:
            raise NeuralIndexError(exc.code, "neural reranker inference failed") from exc
        if len(logits) != len(candidates):
            raise NeuralIndexError("RAG_NEURAL_INFERENCE_FAILED", "neural reranker result count mismatch")
        reranked = _ordered([{**row, "score": score} for row, score in zip(candidates, logits, strict=True)])
    final = reranked if search.rerank else candidates
    citations = []
    for row in final[: reference.top_k]:
        chunk = by_id[row["chunk_id"]]
        citations.append(
            {
                "document_id": document.document_id,
                "filename": document.filename,
                "version": document.version,
                "index_digest": document.index_digest,
                "chunk_id": chunk.chunk_id,
                "ordinal": chunk.ordinal,
                "chunk_sha256": chunk.sha256,
                "start": chunk.start,
                "end": chunk.end,
                "text": chunk.text,
            }
        )
    descriptor = {
        "version": "pretrained-rag-ranking-v3",
        "search": search.model_dump(exclude_none=True),
        "model_manifests": index["model_manifests"],
        "vector": {"algorithm": "cosine", "min_similarity": MIN_SIMILARITY},
        "bm25": {"k1": ranking.BM25_K1, "b": ranking.BM25_B, "tokenizer": ranking.TOKENIZER},
        "fusion": {"algorithm": "rrf", "k": ranking.RRF_K},
        "reranker": "onnx-cross-encoder-raw-logit",
        "candidate_limit": ranking.CANDIDATE_LIMIT,
    }
    answer = "根据本地合成文档：\n" + "\n".join(f"[{i}] {row['text']}" for i, row in enumerate(citations, 1)) if citations else NO_MATCH
    return RetrievalResult(
        reference,
        text_digest(query),
        citations,
        answer,
        {
            "schema": SCHEMA,
            "algorithm": ALGORITHM,
            "search": search.model_dump(exclude_none=True),
            "pipeline": descriptor,
            "pipeline_digest": digest(descriptor),
            "stages": {"bm25": lexical, "vector": vector_stage, "fusion": fusion, "rerank": reranked},
        },
    )
