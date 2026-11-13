"""Explicit semantic policy selection; historical v1 never follows a new default."""
from importlib import import_module

VERSIONS = {
    "cited-claims-nli-v1": "runtime.rag.faithfulness",
    "cited-claims-nli-v2": "runtime.rag.faithfulness_v2",
    "cited-scoped-atomic-nli-v1": "runtime.rag.faithfulness_scoped_atomic_v3",
    "typed-record-canonical-nli-v1": "runtime.rag.faithfulness_typed_record_v1",
}


def module_for(version, revision=None):
    if type(version) is not str or version not in VERSIONS:
        raise ValueError("explicit supported semantic evaluation policy required")
    if revision is not None:
        if version != "cited-claims-nli-v2" or type(revision) is not int or revision != 2:
            raise ValueError("explicit supported semantic policy revision required")
        return import_module("runtime.rag.faithfulness_v2_r2")
    return import_module(VERSIONS[version])


def policy(model_digest, policy_version="cited-claims-nli-v1", policy_revision=None):
    return module_for(policy_version, policy_revision).policy(model_digest, policy_version)


def evaluate(answer, citations, query, expected_answer=None, *, model_digest, policy_version="cited-claims-nli-v1", policy_revision=None):
    return module_for(policy_version, policy_revision).evaluate(
        answer, citations, query, expected_answer, model_digest=model_digest, policy_version=policy_version
    )
