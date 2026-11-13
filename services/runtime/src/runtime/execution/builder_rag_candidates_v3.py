"""Explicit, read-only generation-versioned RAG observations for explicitly selected Builder profiles.

The original candidate directory stays byte-compatible; endpoint/profile wiring
is owned by the parent integration. Source verification can run embedding checks, never answer
sampling, indexing, save, or permission grants.
"""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import HTTPException

from runtime.execution import builder_rag_candidates as legacy
from runtime.execution import builder_rag_profile as factory
from runtime.rag.retrieval import RagConfig

Generation = Literal["legacy", "structured_v2", "structured_v3", "structured_14b_v4"]
MODES = ("keyword", "neural_generation")
MAX_BYTES = 16384
MAX_ITEM_BYTES = 6144
WALL_SECONDS = 25


def validate_profile(profile, document, mode: str, generation: Generation):
    """Validate actual factory output; never relabel a legacy profile as a structured generation."""
    try:
        if type(generation) is not str or generation not in {"legacy", "structured_v2", "structured_v3", "structured_14b_v4"}:
            raise ValueError
        expected_id = factory.PROFILE_IDS[mode]
        if mode == "neural_generation" and generation in {"structured_v2", "structured_v3", "structured_14b_v4"}:
            expected_id = {
                "structured_v2": factory.PROFILE_ID_V2,
                "structured_v3": factory.PROFILE_ID_V3,
                "structured_14b_v4": factory.PROFILE_ID_V4,
            }[generation]
        if (
            type(profile) is not dict
            or set(profile) != {"profile_id", "mode", "document", "model_alias", "harness", "config"}
            or profile["profile_id"] != expected_id
            or profile["mode"] != mode
            or profile["document"] != document
            or profile["model_alias"] != "default-chat"
            or profile["harness"] != "mock"
        ):
            raise ValueError
        config = profile["config"]
        if (
            type(config) is not dict
            or set(config) != {"data_class", "tools", "synthetic_rag"}
            or config["data_class"] != "public"
            or config["tools"] != []
        ):
            raise ValueError
        raw = config["synthetic_rag"]
        expected_fields = {"document_id", "version", "sha256", "top_k"}
        if mode == "neural_generation":
            expected_fields |= {"search", "generation"}
        if type(raw) is not dict or set(raw) != expected_fields:
            raise ValueError
        ref = RagConfig.model_validate(raw)
        if (
            ref.top_k != 3
            or any(getattr(ref, key) != document[key] for key in ("document_id", "version", "sha256"))
            or (ref.generation is not None) != (mode == "neural_generation")
        ):
            raise ValueError
        if mode == "neural_generation":
            expected_policy = {
                "legacy": None,
                "structured_v2": factory.GENERATION_POLICY_V2,
                "structured_v3": factory.GENERATION_POLICY_V3,
                "structured_14b_v4": factory.GENERATION_POLICY_V4,
            }[generation]
            if generation == "structured_14b_v4":
                from runtime.rag import generation_v4

                if ref.generation.model_digest != generation_v4.backend.public_manifest()["manifest_digest"]:
                    raise ValueError
            if (
                getattr(ref.generation, "policy", None) != expected_policy
                or ref.search is None
                or ref.search.mode != "hybrid"
                or ref.search.rerank is not True
                or ref.search.neural is None
                or ref.generation.evaluation is None
                or ref.generation.evaluation.policy_version != "cited-claims-nli-v1"
                or ref.search.vector_index_digest != document.get("neural_index_digest")
                or ref.search.neural.embedding_digest != document.get("embedding_manifest_digest")
                or ref.search.neural.reranker_digest != document.get("reranker_manifest_digest")
            ):
                raise ValueError
        return profile
    except (ValueError, TypeError, KeyError):
        raise HTTPException(502, "Current RAG candidate factory contract differs") from None


async def _collect(session, principal, *, generation: Generation, query: str):
    catalog = await factory.catalog(session, principal, 5)
    documents = catalog["items"]
    result = {
        "protocol": "builder-rag-candidate-profiles-v1",
        "document": None,
        "items": [],
        "unavailable": [],
        "complete": False,
        "selection_is_authorization": False,
    }
    if not documents:
        result["unavailable"] = [{"mode": mode, "code": "RAG_DOCUMENT_UNAVAILABLE"} for mode in MODES]
        return result
    document = documents[0]
    matched = {item["document_id"]: item for item in documents if item["filename"] in query}
    if len(matched) > 1:
        raise HTTPException(409, {"code": "RAG_CANDIDATES_AMBIGUOUS"})
    if matched:
        document = next(iter(matched.values()))
    # Zero literal filename matches preserves the old bounded latest observation,
    # without claiming the named source exists or manufacturing any selector.
    pin = (document["document_id"], document["version"], document["sha256"])
    for mode in MODES:
        try:
            if generation in {"structured_v2", "structured_v3", "structured_14b_v4"} and mode == "neural_generation":
                policy = {
                    "structured_v2": factory.GENERATION_POLICY_V2,
                    "structured_v3": factory.GENERATION_POLICY_V3,
                    "structured_14b_v4": factory.GENERATION_POLICY_V4,
                }[generation]
                value = await factory.create(session, principal, *pin, mode, generation_policy=policy)
            else:
                value = await factory.create(session, principal, *pin, mode)
        except HTTPException as exc:
            if exc.status_code not in {409, 503}:
                raise  # identity/permission/source errors never become empty success
            result["unavailable"].append({"mode": mode, "code": "RAG_TEMPLATE_UNAVAILABLE"})
            continue
        if (
            type(value) is not dict
            or value.get("protocol") != "builder-rag-profile-v1"
            or value.get("selection_is_authorization") is not False
        ):
            raise HTTPException(502, "Current RAG candidate factory contract differs")
        profile = validate_profile(value.get("profile"), document, mode, generation)
        result["items"].append({"profile_ref": legacy.profile_ref(profile), "profile": profile})
    # Recheck current ACL/base integrity and the exact indexed source metadata
    # after all slow verification. Never return earlier authorized observations.
    current = await factory.create(session, principal, *pin, "keyword")
    if current["profile"]["document"] != document:
        raise HTTPException(409, {"code": "RAG_CANDIDATE_SOURCE_CHANGED"})
    result["document"] = document
    if len(legacy.canonical(result["items"]).encode()) > MAX_ITEM_BYTES or len(legacy.canonical(result).encode()) > MAX_BYTES:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
    return result


async def collect(session, principal, *, generation: Generation, query: str):
    factory.human(principal)
    if type(generation) is not str or generation not in {"legacy", "structured_v2", "structured_v3", "structured_14b_v4"}:
        raise HTTPException(422, "Explicit supported RAG generation selector required")
    if type(query) is not str or not 1 <= len(query) <= 2000 or not query.strip():
        raise HTTPException(422, "RAG candidate query must be a bounded nonblank original string")
    try:
        async with asyncio.timeout(WALL_SECONDS):
            return await _collect(session, principal, generation=generation, query=query)
    except TimeoutError:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from None
