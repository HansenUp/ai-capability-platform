"""Current-human read-only RAG templates; no answer generation or business writes."""

import re
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

from . import builder_sessions as sessions
from . import db, rag_mounts
from .auth import Operator, Role, require
from .capability_catalog import CatalogRoute, _identity, _runtime_base, _token

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
_transport = None
SHA = re.compile(r"[a-f0-9]{64}")


class ProfileInput(BaseModel):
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
    def canonical_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError("canonical document UUID required")
        return value


def invalid():
    raise HTTPException(502, "RAG profile source response invalid")


def metadata(value):
    if not isinstance(value, dict):
        invalid()
    try:
        if not isinstance(value.get("document_id"), str) or str(UUID(value["document_id"])) != value["document_id"]:
            invalid()
        if value["version"] != "1" or value["status"] != "indexed" or value["synthetic"] is not True:
            invalid()
        for key in ("sha256", "content_sha256"):
            if not isinstance(value[key], str) or SHA.fullmatch(value[key]) is None:
                invalid()
        filename = value["filename"]
        if (
            not isinstance(filename, str)
            or not 5 <= len(filename) <= 128
            or not filename.endswith(".txt")
            or re.search(r"[/\\\x00-\x1f]", filename)
        ):
            invalid()
        if not isinstance(value["parser_version"], str) or not 1 <= len(value["parser_version"]) <= 128:
            invalid()
        for key in ("chunk_count", "byte_length"):
            if type(value[key]) is not int or not 1 <= value[key] <= 65536:
                invalid()
        fields = [
            "document_id",
            "version",
            "filename",
            "sha256",
            "content_sha256",
            "parser_version",
            "status",
            "synthetic",
            "chunk_count",
            "byte_length",
        ]
        for key in ("neural_index_digest", "embedding_manifest_digest", "reranker_manifest_digest"):
            if key in value:
                if not isinstance(value[key], str) or SHA.fullmatch(value[key]) is None:
                    invalid()
                fields.append(key)
        return {key: value[key] for key in fields}
    except (KeyError, ValueError, TypeError):
        invalid()


async def target(sid, request, op, allowed):
    if set(request.query_params) - allowed or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "RAG profile scope overrides not accepted")
    token = _token(request)
    await _identity(token, op)
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        return token, row.agent_id, row.version


async def read_runtime(path, token, op, body=None):
    try:
        # Runtime may wait up to 60s for existing-index/model verification.
        # This is a read deadline, not a claim that timed-out threads stopped.
        async with httpx.AsyncClient(timeout=75, transport=_transport, follow_redirects=False) as client:
            response = await client.request(
                "POST" if body is not None else "GET", _runtime_base() + path, headers={"Authorization": "Bearer " + token}, json=body
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "RAG profile source unavailable") from exc
    if response.status_code != 200:
        status = response.status_code if response.status_code in {401, 403, 404, 409, 422, 503} else 502
        raise HTTPException(
            status,
            {
                "code": "RAG_PROFILE_UNAVAILABLE",
                "available": False,
                "message": "Current RAG source unavailable; no fallback or action executed",
            },
        )
    if len(response.content) > 16384:
        invalid()
    try:
        value = response.json()
    except ValueError:
        invalid()
    evidence = value.get("evidence") if isinstance(value, dict) else None
    if (
        not isinstance(evidence, dict)
        or evidence.get("tenant_id") != op.tenant
        or evidence.get("subject") != "human:" + op.user
        or not isinstance(evidence.get("scope_id"), str)
        or SHA.fullmatch(evidence["scope_id"]) is None
        or value.get("selection_is_authorization") is not False
    ):
        invalid()
    return value


async def envelope(sid, op, agent, version, protocol, **value):
    async with db.SessionLocal() as s:
        row = await sessions.owned_session(s, sid, op)
        if (row.agent_id, row.version) != (agent, version):
            raise HTTPException(409, "RAG session target changed")
    return {
        "protocol": protocol,
        "session_id": sid,
        "tenant_id": op.tenant,
        "user_id": op.user,
        "agent_id": agent,
        "version": version,
        "available": True,
        **value,
        "complete": False,
        "selection_is_authorization": False,
    }


@router.get("/{sid}/rag-profiles/documents")
async def documents(sid: str, request: Request, limit: Annotated[int, Query(ge=1, le=5)] = 5, op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version = await target(sid, request, op, {"limit"})
    value = await read_runtime("/v1/builder/rag/documents?limit=" + str(limit), token, op)
    items = value.get("items")
    if (
        value.get("protocol") != "builder-rag-documents-v1"
        or value.get("complete") is not False
        or not isinstance(items, list)
        or len(items) > limit
    ):
        invalid()
    projected = [metadata(item) for item in items]
    if len({item["document_id"] for item in projected}) != len(projected):
        invalid()
    return await envelope(sid, op, agent, version, "builder-session-rag-documents-v1", items=projected)


@router.post("/{sid}/rag-profiles")
async def profile(sid: str, body: ProfileInput, request: Request, op: Operator = Depends(require(Role.ADMIN))):
    token, agent, version = await target(sid, request, op, set())
    value = await read_runtime("/v1/builder/rag/profiles", token, op, body.model_dump())
    item = value.get("profile")
    if (
        set(value) != {"protocol", "profile", "evidence", "selection_is_authorization"}
        or value.get("protocol") != "builder-rag-profile-v1"
        or not isinstance(item, dict)
        or set(item) != {"profile_id", "mode", "document", "model_alias", "harness", "config"}
    ):
        invalid()
    expected_id = (
        ({"bounded-cited-chat-json-v2": "local-neural-generation-json-v2",
          "bounded-cited-chat-json-v3": "local-neural-generation-json-v3",
          "bounded-cited-chat-json-14b-v4": "local-neural-generation-14b-json-v4"}[body.generation_policy])
        if body.generation_policy is not None
        else "local-synthetic-keyword-v1"
        if body.mode == "keyword"
        else "local-neural-generation-v1"
    )
    if body.evaluation_policy is not None:
        expected_id += {"cited-claims-nli-v2": "-quality-v2", "cited-scoped-atomic-nli-v1": "-quality-record-v1",
                        "typed-record-canonical-nli-v1": "-quality-typed-v1"}[body.evaluation_policy]
    if body.evaluation_revision is not None:
        expected_id += "-r2"
    doc = metadata(item.get("document"))
    config = item.get("config")
    if (
        item.get("profile_id") != expected_id
        or item.get("mode") != body.mode
        or item.get("model_alias") != "default-chat"
        or item.get("harness") != "mock"
        or not isinstance(config, dict)
        or set(config) != {"data_class", "tools", "synthetic_rag"}
        or config.get("data_class") != "public"
        or config.get("tools") != []
        or any(doc[key] != getattr(body, key) for key in ("document_id", "version", "sha256"))
    ):
        invalid()
    ref = config.get("synthetic_rag")
    if (
        not isinstance(ref, dict)
        or any(ref.get(key) != getattr(body, key) for key in ("document_id", "version", "sha256"))
        or type(ref.get("top_k")) is not int
        or ref["top_k"] != 3
    ):
        invalid()
    if body.mode == "keyword":
        if set(ref) != {"document_id", "version", "sha256", "top_k"}:
            invalid()
    elif (
        set(ref) != {"document_id", "version", "sha256", "top_k", "search", "generation"}
        or not isinstance(ref.get("search"), dict)
        or ref["search"].get("mode") != "hybrid"
        or ref["search"].get("rerank") is not True
        or not isinstance(ref.get("generation"), dict)
    ):
        invalid()
    if body.mode == "neural_generation":
        search, generation = ref["search"], ref["generation"]
        neural, evaluation = search.get("neural"), generation.get("evaluation")
        if (
            set(search) != {"mode", "vector_index_digest", "rerank", "neural"}
            or not isinstance(neural, dict)
            or set(neural) != {"embedding_digest", "reranker_digest"}
            or set(generation)
            != ({"model_digest", "evaluation", "policy"} if body.generation_policy is not None else {"model_digest", "evaluation"})
            or (body.generation_policy is not None and generation.get("policy") != body.generation_policy)
            or not isinstance(evaluation, dict)
            or set(evaluation) != ({"model_digest", "policy_version", "policy_revision"}
                                   if body.evaluation_revision is not None else {"model_digest", "policy_version"})
            or (body.evaluation_revision is not None and (
                type(evaluation.get("policy_revision")) is not int or evaluation["policy_revision"] != body.evaluation_revision
            ))
            or evaluation["policy_version"] != (body.evaluation_policy or "cited-claims-nli-v1")
        ):
            invalid()
        pins = [search["vector_index_digest"], *neural.values(), generation["model_digest"], evaluation["model_digest"]]
        if any(not isinstance(pin, str) or SHA.fullmatch(pin) is None for pin in pins):
            invalid()
        for field, pin in [
            ("neural_index_digest", search["vector_index_digest"]),
            ("embedding_manifest_digest", neural["embedding_digest"]),
            ("reranker_manifest_digest", neural["reranker_digest"]),
        ]:
            if doc.get(field) != pin:
                invalid()
    # Existing validation checks full RagConfig + current-human document/index/
    # model pins. This is neither /search nor generation, and writes nothing.
    # 会话链 profile 尚无 agent 版本行：传「待保存 config」作为快照载荷（payload 允许无 id/version），
    # 仍然 fail-closed——不给快照载荷时 runtime 直接 422。
    await rag_mounts.validate_config(config, op, request, agent={"config": config}, timeout=75)
    if body.generation_policy is not None:
        await _identity(token, op)
    projected = {
        "profile_id": expected_id,
        "mode": body.mode,
        "document": doc,
        "model_alias": "default-chat",
        "harness": "mock",
        "config": config,
    }
    return await envelope(sid, op, agent, version, "builder-session-rag-profile-v1", profile=projected)
