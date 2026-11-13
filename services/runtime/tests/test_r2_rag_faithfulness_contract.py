"""Explicit evaluator pins must not silently downgrade to legacy numeric checks."""
from __future__ import annotations

from uuid import uuid4

import pytest

from runtime.rag.retrieval import RagError, config_of


def config(evaluation):
    return {"synthetic_rag": {
        "document_id": str(uuid4()), "version": "1", "sha256": "a" * 64,
        "search": {"mode": "hybrid", "rerank": True, "vector_index_digest": "b" * 64,
                   "neural": {"embedding_digest": "c" * 64, "reranker_digest": "d" * 64}},
        "generation": {"model_digest": "e" * 64, "evaluation": evaluation},
    }}


@pytest.mark.parametrize("value", [None, {}, {"model_digest": "a" * 64},
    {"model_digest": "latest", "policy_version": "cited-claims-nli-v1"},
    {"model_digest": "a" * 64, "policy_version": "unknown"},
    {"model_digest": "a" * 64, "policy_version": "cited-claims-nli-v1", "allow_unknown": True},
])
def test_bad_explicit_evaluator_cannot_fall_back(value):
    with pytest.raises(RagError):
        config_of(config(value))


def test_legacy_absence_and_fixed_evaluator_have_distinct_serialized_bindings():
    binding = {"model_digest": "f" * 64, "policy_version": "cited-claims-nli-v1"}
    strict = config_of(config(binding))
    assert strict.generation.model_dump()["evaluation"] == binding
    legacy = config(binding)
    legacy["synthetic_rag"]["generation"].pop("evaluation")
    assert config_of(legacy).generation.model_dump() == {"model_digest": "e" * 64}
