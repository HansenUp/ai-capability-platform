"""Explicit policy dispatch and actual profile API/DB; controlled artifacts."""
from copy import deepcopy

import pytest
from pydantic import ValidationError
from test_builder_rag_profiles_v2_runtime import ragsetup, setup, source_with_index, verified_reference  # noqa: F401
from test_r2_rag_ingestion import headers

from runtime.execution import builder_rag_profile as factory
from runtime.rag import evaluation_policy, faithfulness, faithfulness_v2, faithfulness_v2_r2
from runtime.rag.retrieval import EvaluationConfig


def test_policy_dispatch_never_reinterprets_legacy_or_unknown(monkeypatch):
    calls = []
    for module in [faithfulness, faithfulness_v2]:
        monkeypatch.setattr(module, "policy", lambda digest, version: calls.append(version) or {"version": version})
    assert evaluation_policy.policy("a" * 64)["version"] == "cited-claims-nli-v1"
    assert evaluation_policy.policy("a" * 64, "cited-claims-nli-v2")["version"] == "cited-claims-nli-v2"
    for invalid in [None, False, 2, "unknown"]:
        with pytest.raises(ValueError):
            evaluation_policy.policy("a" * 64, invalid)
    assert calls == ["cited-claims-nli-v1", "cited-claims-nli-v2"]
    assert evaluation_policy.module_for("cited-claims-nli-v2", 2) is faithfulness_v2_r2
    for version, revision in [("cited-claims-nli-v1", 2), ("cited-claims-nli-v2", True), ("cited-claims-nli-v2", 2.0)]:
        with pytest.raises(ValueError):
            evaluation_policy.module_for(version, revision)
    assert EvaluationConfig(model_digest="a" * 64, policy_version="cited-claims-nli-v2").policy_version == "cited-claims-nli-v2"
    assert EvaluationConfig(model_digest="a" * 64, policy_version="cited-claims-nli-v1").model_dump() == {
        "model_digest": "a" * 64, "policy_version": "cited-claims-nli-v1"}
    with pytest.raises(ValidationError):
        EvaluationConfig(model_digest="a" * 64, policy_version="unknown")


@pytest.mark.anyio
async def test_actual_profile_api_explicit_v2_keeps_legacy_default(ragsetup, monkeypatch):  # noqa: F811 - imported fixture
    http, _, _ = ragsetup
    doc = await source_with_index(ragsetup)
    seen = []
    def verified(document, chunks, reference, **kwargs):
        seen.append(deepcopy(kwargs))
        evaluation = kwargs.pop("evaluation_policy", "cited-claims-nli-v1")
        revision = kwargs.pop("evaluation_revision", None)
        value, pin = verified_reference(document, chunks, reference, **kwargs)
        value["generation"]["evaluation"]["policy_version"] = evaluation
        if revision is not None:
            value["generation"]["evaluation"]["policy_revision"] = revision
        return value, pin
    monkeypatch.setattr(factory, "neural_reference", verified)
    base = {k: doc[k] for k in ["document_id", "version", "sha256"]} | {
        "mode": "neural_generation", "generation_policy": "bounded-cited-chat-json-14b-v4"}
    old = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup), json=base)
    new = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup),
                    json=base | {"evaluation_policy": "cited-claims-nli-v2"})
    r2 = http.post("/v1/builder/rag/profiles", headers=headers(ragsetup),
                   json=base | {"evaluation_policy": "cited-claims-nli-v2", "evaluation_revision": 2})
    assert old.status_code == new.status_code == r2.status_code == 200, r2.text
    assert old.json()["profile"]["config"]["synthetic_rag"]["generation"]["evaluation"]["policy_version"] == "cited-claims-nli-v1"
    assert new.json()["profile"]["profile_id"] == "local-neural-generation-14b-json-v4-quality-v2"
    assert r2.json()["profile"]["profile_id"] == "local-neural-generation-14b-json-v4-quality-v2-r2"
    assert seen == [{"generation_policy": "bounded-cited-chat-json-14b-v4"},
                    {"generation_policy": "bounded-cited-chat-json-14b-v4", "evaluation_policy": "cited-claims-nli-v2"},
                    {"generation_policy": "bounded-cited-chat-json-14b-v4", "evaluation_policy": "cited-claims-nli-v2",
                     "evaluation_revision": 2}]
