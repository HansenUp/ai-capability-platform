"""Bounded current RAG observations and pure, non-authorizing draft assembly."""
from __future__ import annotations

import asyncio
import hashlib
import json
from copy import deepcopy
from typing import Any

from fastapi import HTTPException

from runtime.execution import builder_rag_profile as factory
from runtime.rag.retrieval import RagConfig

MAX_BYTES = 16384
WRITES = (("model_alias",), ("harness",), ("config", "data_class"),
          ("config", "tools"), ("config", "synthetic_rag"))
MODES = ("keyword", "neural_generation")


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def profile_ref(profile: dict) -> str:
    return hashlib.sha256(canonical(profile).encode()).hexdigest()


async def _collect(session, principal, query: str | None = None):
    catalog = await factory.catalog(session, principal, 1 if query is None else 5)
    documents = catalog["items"]
    result = {"protocol": "builder-rag-candidate-profiles-v1", "document": None, "items": [],
              "unavailable": [], "complete": False, "selection_is_authorization": False}
    if not documents:
        result["unavailable"] = [{"mode": mode, "code": "RAG_DOCUMENT_UNAVAILABLE"} for mode in MODES]
        return result
    document = documents[0]
    if query is not None:
        # Deliberately conservative: no case folding, Unicode normalization,
        # guessed aliases or token extraction. Overlapping filenames and duplicate
        # names across document IDs are ambiguous, not an invitation to choose.
        matched = {item["document_id"]: item for item in documents if item["filename"] in query}
        if len(matched) > 1:
            raise HTTPException(409, {"code": "RAG_CANDIDATES_AMBIGUOUS"})
        if matched:
            document = next(iter(matched.values()))
        # Zero matches keeps the bounded latest observation, complete=False;
        # its actual filename never claims the user's requested file exists.
    pin = (document["document_id"], document["version"], document["sha256"])
    for mode in MODES:
        try:
            value = await factory.create(session, principal, *pin, mode)
        except HTTPException as exc:
            if exc.status_code in (401, 403, 404):
                raise
            if exc.status_code not in (409, 503):
                raise
            result["unavailable"].append({"mode": mode, "code": "RAG_TEMPLATE_UNAVAILABLE"})
            continue
        profile = value["profile"]
        result["items"].append({"profile_ref": profile_ref(profile), "profile": profile})
    # Recheck source/ACL after any slow neural verification; do not return earlier
    # observations if access or the exact document metadata changed meanwhile.
    current = await factory.create(session, principal, *pin, "keyword")
    if current["profile"]["document"] != document:
        raise HTTPException(409, {"code": "RAG_CANDIDATE_SOURCE_CHANGED"})
    result["document"] = document
    if len(canonical(result["items"]).encode()) > 6144 or len(canonical(result).encode()) > MAX_BYTES:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_EXCEEDED"})
    return result


async def collect(session, principal, query: str | None = None):
    """25s wall deadline; cancellation is not a promise to stop native threads.

    Existing neural verification can recompute embeddings. It never generates
    an answer or creates an index, and is not a zero-inference metadata lookup.
    """
    factory.human(principal)
    if query is not None and (type(query) is not str or not 1 <= len(query) <= 2000 or not query.strip()):
        raise HTTPException(422, "RAG candidate query must be a bounded nonblank original string")
    try:
        async with asyncio.timeout(25):
            return await _collect(session, principal, query)
    except TimeoutError as exc:
        raise HTTPException(503, {"code": "RAG_CANDIDATES_TIMEOUT"}) from exc


def apply_observed_profile(baseline: dict, observed: list[dict], selected_ref: str) -> dict:
    """Pure proposal assembly. Caller supplies current verified observations.

    Writes exactly WRITES; read-set is baseline config/execution selectors and
    the whole observed profile. This grants no current or future authorization.
    """
    matches = [item for item in observed if item.get("profile_ref") == selected_ref]
    if len(matches) != 1 or len(observed) > 2:
        raise ValueError("one current observed RAG profile required")
    profile = matches[0]["profile"]
    if profile_ref(profile) != selected_ref:
        raise ValueError("RAG profile digest differs")
    if set(profile) != {"profile_id", "mode", "document", "model_alias", "harness", "config"}:
        raise ValueError("invalid RAG profile shape")
    mode = profile["mode"]
    if mode not in MODES:
        raise ValueError("unsupported RAG profile")
    config = profile["config"]
    if (set(config) != {"data_class", "tools", "synthetic_rag"} or config["data_class"] != "public"
            or config["tools"] != [] or profile["model_alias"] != "default-chat" or profile["harness"] != "mock"):
        raise ValueError("invalid RAG execution selectors")
    raw_reference = config["synthetic_rag"]
    if type(raw_reference) is not dict:
        raise ValueError("invalid RAG reference")
    generation = raw_reference.get("generation")
    if mode == "keyword":
        if profile["profile_id"] != factory.PROFILE_IDS[mode] or "generation" in raw_reference:
            raise ValueError("keyword profile cannot declare generation")
    elif type(generation) is not dict:
        raise ValueError("neural profile requires generation")
    elif profile["profile_id"] == factory.PROFILE_IDS[mode]:
        if "policy" in generation:
            raise ValueError("legacy neural profile cannot declare a generation policy")
    elif profile["profile_id"] in ("local-neural-generation-json-v2", "local-neural-generation-json-v3", "local-neural-generation-14b-json-v4"):
        expected_policy = {"local-neural-generation-json-v2": "bounded-cited-chat-json-v2",
                           "local-neural-generation-json-v3": "bounded-cited-chat-json-v3",
                           "local-neural-generation-14b-json-v4": "bounded-cited-chat-json-14b-v4"}[profile["profile_id"]]
        if generation.get("policy") != expected_policy:
            raise ValueError("structured neural profile policy differs")
    else:
        raise ValueError("unsupported RAG profile")
    reference = RagConfig.model_validate(config["synthetic_rag"])
    document = profile["document"]
    if any(getattr(reference, key) != document[key] for key in ("document_id", "version", "sha256")):
        raise ValueError("RAG source pin differs")
    generated = reference.generation is not None
    if generated != (mode == "neural_generation"):
        raise ValueError("RAG generation mode differs")
    old = baseline["config"]
    if (old.get("data_class", "public") != "public" or old.get("tools", []) != []
            or baseline.get("harness") not in (None, "mock")
            or baseline.get("model_alias") != "default-chat"):
        raise ValueError("baseline requires explicit incompatible selector cleanup")
    if any(key in old for key in ("local_generation", "draft_tools", "draft_lifecycle", "quality_governed",
                                  "rag", "retrieval_config", "knowledge", "retrieval")):
        raise ValueError("baseline has another execution pipeline")
    if any(old.get(key) for key in ("skills", "resource_mounts", "hooks", "model_versions", "user_input",
                                  "discovery", "summaries")):
        raise ValueError("baseline has incompatible auxiliary capabilities")
    if "synthetic_rag" in old and canonical(old["synthetic_rag"]) != canonical(config["synthetic_rag"]):
        raise ValueError("baseline already binds a different RAG pipeline")
    result = deepcopy(baseline)
    result["model_alias"], result["harness"] = profile["model_alias"], profile["harness"]
    result["config"].update(deepcopy(config))
    if len(canonical(result["config"]).encode()) > 10000:
        raise ValueError("resolved config exceeds budget")
    return result
