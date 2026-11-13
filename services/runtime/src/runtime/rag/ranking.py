"""Deterministic lexical/fusion/rerank stages for bounded synthetic retrieval.

BM25 uses k1=1.2,b=0.75 and positive Robertson IDF. RRF uses k=60.
The final reranker is a transparent token/concept/phrase heuristic, not a neural model.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

CANDIDATE_LIMIT = 8
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60
VECTOR_MIN_SIMILARITY = 0.05
VECTOR_SUPPORT_GATE = "original-feature-intersection-v1"
TOKENIZER = "unicode-word-cjk-bigram-v1"
RERANKER = "token-concept-phrase-coverage-v1"
_WORD = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")


def tokens(text: str) -> list[str]:
    result: list[str] = []
    for word in _WORD.findall(text.lower()):
        if "\u4e00" <= word[0] <= "\u9fff":
            result.extend([word] if len(word) == 1 else [word[i : i + 2] for i in range(len(word) - 1)])
        else:
            result.append(word)
    return result


def ordered(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    values = sorted(values, key=lambda item: (-item["score"], item["ordinal"]))[:CANDIDATE_LIMIT]
    return [
        {"chunk_id": item["chunk_id"], "ordinal": item["ordinal"], "score": round(float(item["score"]), 12), "rank": rank}
        for rank, item in enumerate(values, 1)
        if math.isfinite(item["score"]) and item["score"] > 0
    ]


def bm25(chunks: list[Any], query: str) -> list[dict[str, Any]]:
    terms = set(tokens(query))
    documents = [Counter(tokens(chunk.text)) for chunk in chunks]
    average = sum(sum(doc.values()) for doc in documents) / len(documents) if documents else 0
    if not terms or not average:
        return []
    frequencies = {term: sum(term in doc for doc in documents) for term in terms}
    scored: list[dict[str, Any]] = []
    for chunk, doc in zip(chunks, documents, strict=True):
        length = sum(doc.values())
        score = 0.0
        for term in sorted(terms):
            tf = doc[term]
            if tf:
                idf = math.log(1 + (len(documents) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
                score += idf * tf * (BM25_K1 + 1) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * length / average))
        if score > 0:
            scored.append({"chunk_id": chunk.chunk_id, "ordinal": chunk.ordinal, "score": score})
    return ordered(scored)


def fuse(lexical: list[dict[str, Any]], vector: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scores: dict[str, dict[str, Any]] = {}
    for stage in (lexical, vector):
        for item in stage:
            row = scores.setdefault(item["chunk_id"], {"chunk_id": item["chunk_id"], "ordinal": item["ordinal"], "score": 0.0})
            row["score"] += 1 / (RRF_K + item["rank"])
    return ordered(list(scores.values()))


def rerank(candidates: list[dict[str, Any]], chunks: list[Any], query: str) -> list[dict[str, Any]]:
    from runtime.rag.vectors import concepts

    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    query_terms = set(tokens(query))
    query_concepts = concepts(query)
    phrase = "".join(query.lower().split())
    scored: list[dict[str, Any]] = []
    for candidate in candidates:
        chunk = by_id[candidate["chunk_id"]]
        coverage = len(query_terms & set(tokens(chunk.text))) / max(1, len(query_terms))
        concept_coverage = len(query_concepts & concepts(chunk.text)) / max(1, len(query_concepts))
        exact_phrase = bool(phrase and phrase in "".join(chunk.text.lower().split()))
        # Candidate rank is only a stable, low-weight tie-break; exact phrase can change the order.
        score = 2 * coverage + concept_coverage + 3 * int(exact_phrase) + 0.001 / candidate["rank"]
        scored.append({"chunk_id": chunk.chunk_id, "ordinal": chunk.ordinal, "score": score})
    return ordered(scored)
