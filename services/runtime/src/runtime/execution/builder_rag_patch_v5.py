"""Independent v5 RAG observation/patch contracts; not wired to frozen v4.

Observation integrity is not current permission. API transport must bind the
context to the signed human/session, then save/preflight/Run reauthorize again.
"""
from __future__ import annotations

import hashlib
from copy import deepcopy
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from runtime.execution import builder_patch as patcher
from runtime.execution import builder_rag_candidates as rag


class RagObservedProfile(patcher.Strict):
    profile_ref: str = Field(pattern=r"^[a-f0-9]{64}$")
    profile: dict[str, Any]

    @model_validator(mode="after")
    def verified_shape(self):
        if rag.profile_ref(self.profile) != self.profile_ref:
            raise ValueError("observed RAG profile digest differs")
        # Validates the complete immutable source/mode/selectors without any IO.
        rag.apply_observed_profile(patcher.DEFAULT_DRAFT, [self.model_dump()], self.profile_ref)
        return self


class RagObservationContext(patcher.Strict):
    protocol: Literal["builder-rag-planning-context-v1"]
    status: Literal["verified_matches", "no_verified_matches", "unsupported", "unavailable"]
    items: list[RagObservedProfile] = Field(max_length=2)
    complete: Literal[False]
    selection_is_authorization: Literal[False]
    context_digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="before")
    @classmethod
    def strict_flags(cls, value):
        if type(value) is dict and (value.get("complete") is not False
                                   or value.get("selection_is_authorization") is not False):
            raise ValueError("RAG observation flags must be JSON false")
        return value

    @model_validator(mode="after")
    def integrity(self):
        if (self.status == "verified_matches") != bool(self.items):
            raise ValueError("RAG observation status differs from items")
        if len({item.profile_ref for item in self.items}) != len(self.items):
            raise ValueError("duplicate observed RAG profile")
        if self.items:
            documents = [item.profile["document"] for item in self.items]
            if any(rag.canonical(doc) != rag.canonical(documents[0]) for doc in documents):
                raise ValueError("RAG observation covers more than one document")
            if len({item.profile["mode"] for item in self.items}) != len(self.items):
                raise ValueError("duplicate RAG mode")
        value = self.model_dump(mode="json", exclude={"context_digest"})
        if hashlib.sha256(rag.canonical(value).encode()).hexdigest() != self.context_digest:
            raise ValueError("RAG observation digest differs")
        if len(rag.canonical(self.model_dump(mode="json")).encode()) > 6144:
            raise ValueError("RAG observation exceeds context budget")
        return self


class ApplyRagProfileOperation(patcher.Strict):
    op: Literal["apply_rag_profile"]
    profile_ref: str = Field(pattern=r"^[a-f0-9]{64}$")


OperationV5 = Annotated[
    patcher.SetOperation | patcher.RemoveOperation | patcher.ReplaceValueOperation |
    patcher.ProfileOperation | patcher.ReplaceConfigOperation | ApplyRagProfileOperation,
    Field(discriminator="op")]


class PatchPlanV5(patcher.PatchPlanV4):
    operations: list[OperationV5] = Field(max_length=16)


def write_set(operation) -> list[tuple[str, ...]]:
    if isinstance(operation, ApplyRagProfileOperation):
        return list(rag.WRITES)
    if isinstance(operation, patcher.ProfileOperation):
        return patcher.PROFILE_WRITES
    if isinstance(operation, patcher.ReplaceConfigOperation):
        return [("config",)]
    return [tuple(operation.path)]


def resolve(plan: PatchPlanV5, baseline: dict | None, context: RagObservationContext,
            model_profiles: list[dict] | None = None) -> dict:
    """Pure compiler; no catalog lookup, index creation or permission change.

    A profile reads ORIGINAL baseline compatibility, not a same-batch cleanup.
    All writes are checked before any copied result is assembled. Caller still
    validates final Draft and unchanged execution/capability authorization.
    """
    if plan.decision != "propose":
        raise ValueError("only a proposed plan assembles a draft")
    writes = []
    rag_ops = []
    for operation in plan.operations:
        if isinstance(operation, ApplyRagProfileOperation):
            rag_ops.append(operation)
        for path in write_set(operation):
            if any(patcher.overlap(path, previous) for previous in writes):
                raise ValueError("overlapping atomic proposal writes")
            writes.append(path)
    if len(rag_ops) > 1:
        raise ValueError("at most one RAG profile selection")
    source = deepcopy(baseline if baseline is not None else patcher.DEFAULT_DRAFT)
    if rag_ops:
        if context.status != "verified_matches":
            raise ValueError("current verified RAG observations required")
        observed = [item.model_dump(mode="json") for item in context.items]
        # Apply to the original baseline first for compatibility validation.
        rag.apply_observed_profile(source, observed, rag_ops[0].profile_ref)
    other = [operation.model_dump(mode="python") for operation in plan.operations
             if not isinstance(operation, ApplyRagProfileOperation)]
    result = source
    if other:
        remaining = patcher.PatchPlanV4.model_validate({"decision": "propose", "operations": other, "question": None})
        result = patcher.apply(remaining, source, model_profiles)
    if rag_ops:
        # A disjoint auxiliary write can still make the final pipeline invalid.
        result = rag.apply_observed_profile(result, observed, rag_ops[0].profile_ref)
    if len(rag.canonical(result["config"]).encode()) > 10000:
        raise ValueError("resolved config exceeds budget")
    return result
