"""Signed-human metadata and read-only RAG configuration templates for Builder."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.api.workbench import user_scope
from runtime.execution import builder_rag_profile as factory
from runtime.state import db

router = APIRouter(prefix="/v1/builder/rag", tags=["Builder RAG templates"], route_class=DebugRoute, responses={422: DEBUG_422})


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_id: str
    version: Literal["1"]
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    mode: Literal["keyword", "neural_generation"]
    generation_policy: Literal["bounded-cited-chat-json-v2", "bounded-cited-chat-json-v3", "bounded-cited-chat-json-14b-v4"] | None = None
    evaluation_policy: Literal["cited-claims-nli-v2", "cited-scoped-atomic-nli-v1", "typed-record-canonical-nli-v1"] | None = None
    evaluation_revision: Literal[2] | None = None

    @field_validator("evaluation_revision", mode="before")
    @classmethod
    def exact_evaluation_revision(cls, value):
        if type(value) is not int or value != 2:
            raise ValueError("explicit semantic revision must be integer 2")
        return value

    @model_validator(mode="after")
    def explicit_generation_policy(self):
        if self.evaluation_revision is not None and self.evaluation_policy != "cited-claims-nli-v2":
            raise ValueError("explicit semantic V2 required for revision2")
        if "evaluation_policy" in self.model_fields_set and (
            self.evaluation_policy is None or self.generation_policy != "bounded-cited-chat-json-14b-v4" or self.mode != "neural_generation"
        ):
            raise ValueError("explicit local14B V4 with semantic policy V2 required")
        if "generation_policy" in self.model_fields_set and (self.generation_policy is None or self.mode != "neural_generation"):
            raise ValueError("explicit neural generation v2 policy required")
        return self

    @model_serializer(mode="wrap")
    def legacy_serialization(self, handler):
        value = handler(self)
        if self.generation_policy is None:
            value.pop("generation_policy", None)
        if self.evaluation_policy is None:
            value.pop("evaluation_policy", None)
        if self.evaluation_revision is None:
            value.pop("evaluation_revision", None)
        return value

    @field_validator("document_id")
    @classmethod
    def canonical_id(cls, value: str) -> str:
        if str(UUID(value)) != value:
            raise ValueError("canonical document UUID required")
        return value


def evidence(principal: Principal, checks: dict | None = None):
    return {
        "scope_id": user_scope(principal),
        "tenant_id": principal.tenant_id,
        "subject": principal.subject,
        "checks": checks or {},
        "local_synthetic_only": True,
        "executes_actions": False,
        "context_is_authorization": False,
    }


@router.get("/documents")
async def documents(principal: Principal = Depends(current_principal), limit: Annotated[int, Query(ge=1, le=5)] = 5):
    factory.human(principal)
    scope = evidence(principal)
    async with db.SessionLocal() as session:
        result = await factory.catalog(session, principal, limit)
    return {**result, "evidence": scope}


@router.post("/profiles")
async def profile(body: Selection, principal: Principal = Depends(current_principal)):
    factory.human(principal)
    scope = evidence(principal)
    async with db.SessionLocal() as session:
        if body.evaluation_revision is not None:
            result = await factory.create(
                session, principal, body.document_id, body.version, body.sha256, body.mode,
                generation_policy=body.generation_policy, evaluation_policy=body.evaluation_policy,
                evaluation_revision=body.evaluation_revision,
            )
        elif body.evaluation_policy is not None:
            result = await factory.create(
                session, principal, body.document_id, body.version, body.sha256, body.mode,
                generation_policy=body.generation_policy, evaluation_policy=body.evaluation_policy,
            )
        elif body.generation_policy is None:
            result = await factory.create(session, principal, body.document_id, body.version, body.sha256, body.mode)
        else:
            result = await factory.create(
                session, principal, body.document_id, body.version, body.sha256, body.mode, generation_policy=body.generation_policy
            )
    scope["checks"] = result.pop("checks")
    return {**result, "evidence": scope}
