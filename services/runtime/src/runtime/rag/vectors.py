"""Deterministic 256-dimensional numeric vectors for local synthetic retrieval.

Signed feature hashing and a fixed, disclosed synthetic concept dictionary are
an offline baseline; this is not a pretrained semantic embedding model.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any

from runtime.quality.common import digest

MODEL = "synthetic-feature-hash256-concepts-v1"
DIMENSIONS = 256
PROTOCOL = "synthetic-vector-index-v1"
CONCEPT_ALIASES: dict[str, tuple[str, ...]] = {
    "warranty": ("保修", "质保", "warranty"),
    "duration": ("期限", "时长", "多久", "duration"),
    "vehicle": ("汽车", "车辆", "轿车", "car", "vehicle"),
    "refund": ("退款", "退费", "返款", "refund"),
    "shipping": ("配送", "运输", "送货", "shipping", "delivery"),
    "leave": ("请假", "休假", "假期", "leave", "vacation"),
    "reimbursement": ("报销", "费用申领", "reimbursement"),
}
_WORD = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")


class VectorIndexError(ValueError):
    def __init__(self, message: str, code: str = "RAG_VECTOR_INDEX_INVALID") -> None:
        super().__init__(message)
        self.code = code


def concepts(text: str) -> set[str]:
    lower = text.lower()
    words = set(re.findall(r"[a-z0-9]+", lower))
    return {
        name for name, aliases in CONCEPT_ALIASES.items() if any(alias in words if alias.isascii() else alias in lower for alias in aliases)
    }


def features(text: str) -> dict[str, float]:
    counts: Counter[str] = Counter()
    for word in _WORD.findall(text.lower()):
        if "\u4e00" <= word[0] <= "\u9fff":
            counts.update("lex:" + word[i : i + 2] for i in range(len(word) - 1)) if len(word) > 1 else counts.update(["lex:" + word])
        else:
            counts.update(["lex:" + word])
    result = {key: float(min(count, 3)) for key, count in counts.items()}
    result.update({"concept:" + name: 8.0 for name in concepts(text)})
    return result


def embed(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for feature, weight in sorted(features(text).items()):
        hashed = hashlib.sha256((MODEL + "\0" + feature).encode()).digest()
        vector[int.from_bytes(hashed[:4], "big") % DIMENSIONS] += weight if hashed[4] & 1 else -weight
    norm = math.sqrt(sum(value * value for value in vector))
    return [round(value / norm, 12) for value in vector] if norm else vector


def _value(chunk: Any, key: str) -> Any:
    return chunk[key] if isinstance(chunk, dict) else getattr(chunk, key)


def build_index(document_id: str, version: str, source_digest: str, chunks: list[Any]) -> dict[str, Any]:
    """Build immutable vectors bound to the complete authoritative chunk inventory."""
    if not chunks or len(chunks) > 147:
        raise VectorIndexError("bounded nonempty chunk inventory required")
    return {
        "protocol": PROTOCOL,
        "embedding_model": MODEL,
        "dimensions": DIMENSIONS,
        "lexicon_digest": digest(CONCEPT_ALIASES),
        "document_id": document_id,
        "version": version,
        "source_digest": source_digest,
        "chunks": [
            {
                "chunk_id": f"{document_id}:{_value(chunk, 'ordinal')}",
                "ordinal": _value(chunk, "ordinal"),
                "chunk_sha256": _value(chunk, "sha256"),
                "vector": embed(_value(chunk, "text")),
            }
            for chunk in chunks
        ],
    }


def verify_index(document: Any, chunks: list[Any], expected_digest: str | None = None) -> dict[str, Any]:
    index = document.vector_index
    actual_digest = document.vector_digest
    if index is None and actual_digest is None:
        raise VectorIndexError("local vector index is not built", "RAG_VECTOR_INDEX_UNAVAILABLE")
    try:
        expected = build_index(document.document_id, document.version, document.index_digest, chunks)
        # JSON equality alone considers bool == int and NaN can behave unexpectedly.
        if (
            digest(index) != digest(expected)
            or actual_digest != digest(expected)
            or (expected_digest is not None and expected_digest != actual_digest)
        ):
            raise VectorIndexError("vector index integrity mismatch")
    except (TypeError, KeyError, ValueError, OverflowError) as exc:
        raise VectorIndexError("vector index integrity mismatch") from exc
    return expected


def rank(index: dict[str, Any], query: str) -> list[dict[str, Any]]:
    """Exact cosine search of a verified bounded index; no ANN or keyword score renaming."""
    query_vector = embed(query)
    qnorm = math.sqrt(sum(value * value for value in query_vector))
    result: list[dict[str, Any]] = []
    for chunk in index["chunks"]:
        vector = chunk["vector"]
        norm = math.sqrt(sum(value * value for value in vector))
        score = round(sum(a * b for a, b in zip(query_vector, vector, strict=True)) / (norm * qnorm), 12) if norm and qnorm else 0.0
        if score > 0:
            result.append({"chunk_id": chunk["chunk_id"], "ordinal": chunk["ordinal"], "score": min(score, 1.0)})
    return sorted(result, key=lambda row: (-row["score"], row["ordinal"]))


async def verify_for_reference(session: Any, document: Any, expected_digest: str) -> dict[str, Any]:
    """Internal integrity-only helper; caller must have authorized this document."""
    from sqlalchemy import select

    from runtime.rag.models import RagChunk

    chunks = list(
        (await session.scalars(select(RagChunk).where(RagChunk.document_id == document.document_id).order_by(RagChunk.ordinal))).all()
    )
    return verify_index(document, chunks, expected_digest)
