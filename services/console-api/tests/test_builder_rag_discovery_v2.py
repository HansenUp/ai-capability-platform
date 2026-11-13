"""Pure V7 wrapper does not authorize or rewrite observations; no HTTP/model."""

import hashlib
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi import HTTPException

from console_api import builder_rag_discovery_v2 as wrapper


def context(generation="structured_v2", mode="neural_generation"):
    doc = {
        "document_id": str(uuid4()),
        "version": "1",
        "filename": "source.txt",
        "sha256": "a" * 64,
        "content_sha256": "b" * 64,
        "parser_version": "synthetic-txt-char512-overlap64-v1",
        "status": "indexed",
        "synthetic": True,
        "chunk_count": 1,
        "byte_length": 100,
        "neural_index_digest": "c" * 64,
        "embedding_manifest_digest": "d" * 64,
        "reranker_manifest_digest": "e" * 64,
    }
    ref = {key: doc[key] for key in ("document_id", "version", "sha256")} | {"top_k": 3}
    pid = "local-synthetic-keyword-v1"
    if mode == "neural_generation":
        ref.update(
            search={
                "mode": "hybrid",
                "rerank": True,
                "vector_index_digest": "c" * 64,
                "neural": {"embedding_digest": "d" * 64, "reranker_digest": "e" * 64},
            },
            generation={"model_digest": "f" * 64, "evaluation": {"model_digest": "1" * 64, "policy_version": "cited-claims-nli-v1"}},
        )
        pid = "local-neural-generation-v1"
        if generation in {"structured_v2", "structured_v3"}:
            pid = "local-neural-generation-json-v3" if generation == "structured_v3" else "local-neural-generation-json-v2"
            ref["generation"]["policy"] = "bounded-cited-chat-json-v3" if generation == "structured_v3" else "bounded-cited-chat-json-v2"
    profile = {
        "profile_id": pid,
        "mode": mode,
        "document": doc,
        "model_alias": "default-chat",
        "harness": "mock",
        "config": {"data_class": "public", "tools": [], "synthetic_rag": ref},
    }
    item = {"profile_ref": digest(profile), "profile": profile}
    value = {
        "protocol": "builder-rag-planning-context-v1",
        "status": "verified_matches",
        "items": [item],
        "complete": False,
        "selection_is_authorization": False,
    }
    value["context_digest"] = digest(value)
    return value


def digest(value):
    return hashlib.sha256(wrapper.legacy.canonical(value).encode()).hexdigest()


def rehash(value):
    for item in value["items"]:
        item["profile_ref"] = digest(item["profile"])
    value["context_digest"] = digest({key: val for key, val in value.items() if key != "context_digest"})


@pytest.mark.parametrize(
    "generation,mode",
    [("legacy", "keyword"), ("structured_v2", "keyword"), ("legacy", "neural_generation"), ("structured_v2", "neural_generation")],
)
def test_exact_wrapper_preserves_original_actual_profile(generation, mode):
    original = context(generation, mode)
    before = deepcopy(original)
    value = wrapper.wrap_observation(original, generation=generation)
    assert value == {"protocol": "managed-builder-rag-discovery-v2", "generation": generation, "context": before}
    value["context"]["items"].clear()
    assert original == before


@pytest.mark.parametrize("supplied,requested", [("legacy", "structured_v2"), ("structured_v2", "legacy")])
def test_actual_nn_policy_must_equal_actual_request(supplied, requested):
    with pytest.raises(HTTPException):
        wrapper.wrap_observation(context(supplied), generation=requested)


@pytest.mark.parametrize(
    "mutation", ["extra", "null_policy", "wrong_pin", "wrong_digest", "extra_generation", "float_topk", "bool_complete"]
)
def test_unverified_profiles_and_hash_mismatch_are_not_repaired(mutation):
    value = context()
    p = value["items"][0]["profile"]
    if mutation == "extra":
        value["raw_output"] = "must refuse"
    if mutation == "null_policy":
        p["config"]["synthetic_rag"]["generation"]["policy"] = None
        rehash(value)
    if mutation == "wrong_pin":
        p["config"]["synthetic_rag"]["search"]["neural"]["embedding_digest"] = "2" * 64
        rehash(value)
    if mutation == "wrong_digest":
        value["context_digest"] = "2" * 64
    if mutation == "extra_generation":
        p["config"]["synthetic_rag"]["generation"]["fallback"] = "keyword"
        rehash(value)
    if mutation == "float_topk":
        p["config"]["synthetic_rag"]["top_k"] = 3.0
        rehash(value)
    if mutation == "bool_complete":
        value["complete"] = 0
        rehash(value)
    with pytest.raises(HTTPException):
        wrapper.wrap_observation(value, generation="structured_v2")


@pytest.mark.parametrize("generation", ["legacy", "structured_v2"])
def test_only_exact_controlled_ambiguity_shape_survives(generation):
    value = {
        "protocol": "managed-builder-rag-selection-required-v1",
        "status": "selection_required",
        "items": [],
        "complete": False,
        "selection_is_authorization": False,
        "reason_code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS",
    }
    assert wrapper.wrap_observation(value, generation=generation)["context"] == value
    for patch in [{"reason_code": "403"}, {"items": [{"fake": "source"}]}, {"complete": 0}, {"raw": "hidden"}]:
        with pytest.raises(HTTPException):
            wrapper.wrap_observation(value | patch, generation=generation)


@pytest.mark.parametrize(
    "requested,supplied",
    [("structured_v3", "structured_v2"), ("structured_v2", "structured_v3"), ("legacy", "structured_v3"), ("structured_v3", "legacy")],
)
def test_v3_wrapper_forbids_cross_version_profile_relabel(requested, supplied):
    with pytest.raises(HTTPException):
        wrapper.wrap_observation(context(supplied), generation=requested)


def test_v3_wrapper_preserves_original_nested_profile_and_exact_policy():
    original = context("structured_v3")
    result = wrapper.wrap_observation(original, generation="structured_v3")
    assert result["context"] == original and result["context"] is not original
    profile = result["context"]["items"][0]["profile"]
    assert profile["profile_id"] == "local-neural-generation-json-v3"
    assert profile["config"]["synthetic_rag"]["generation"]["policy"] == "bounded-cited-chat-json-v3"
