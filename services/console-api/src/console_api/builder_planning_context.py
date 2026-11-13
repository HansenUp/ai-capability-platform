"""Bounded observations from current-human catalogs, never an execution grant."""
import asyncio
import os
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import builder_capabilities as catalogs
from . import builder_model_profiles, builder_rag_candidates
from .auth import Operator, Role, require
from .builder_contracts import canonical_json, payload_digest
from .capability_catalog import CatalogRoute

router = APIRouter(prefix="/builder/sessions", route_class=CatalogRoute)
CONTEXT_WALL_SECONDS = 30


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Tool(Strict):
    id: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1, max_length=256)


class Skill(Strict):
    name: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=32)
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Resource(Strict):
    kind: Literal["knowledge", "dataset"]
    resource_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=64)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class LocalGeneration(Strict):
    policy: Literal['locked-local-chat-v1']
    model_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


class ModelConfiguration(Strict):
    data_class: Literal['public']
    tools: list[str] = Field(max_length=0)
    local_generation: LocalGeneration


class ModelProfile(Strict):
    profile_id: Literal['local-standalone-generation-v1']
    model_alias: Literal['local-qwen']
    harness: Literal['mock']
    config: ModelConfiguration
    model_id: str = Field(min_length=1, max_length=256)
    revision: str = Field(pattern=r'^[a-f0-9]{40}$')
    manifest_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

    @model_validator(mode='after')
    def digest_bound(self):
        if self.config.local_generation.model_digest != self.manifest_digest:
            raise ValueError('profile digest mismatch')
        return self


def scoped_request(request: Request, params: dict) -> Request:
    return Request({**request.scope, "query_string": urlencode(params).encode()}, request.receive)


def project(value, category):
    if value.get("status") == "unsupported":
        return {"status": "unsupported", "items": []}
    catalog = value["catalog"]
    if category == "tools":
        raw, model = catalog.get("tools"), Tool
    elif category == "skills":
        raw, model = catalog.get("items"), Skill
    else:
        raw, model = catalog.get("resources", catalog).get("items"), Resource
    if not isinstance(raw, list) or len(raw) > 5:
        raise HTTPException(502, "planning catalog projection invalid")
    fields = set(model.model_fields)
    try:
        items = [model.model_validate({k: item[k] for k in fields if k in item}).model_dump() for item in raw]
    except (ValidationError, TypeError, ValueError) as exc:
        raise HTTPException(502, "planning catalog references invalid") from exc
    if len({canonical_json(i) for i in items}) != len(items):
        raise HTTPException(502, "duplicate planning catalog references")
    return {"status": "verified_matches" if items else "no_verified_matches", "items": items}


def project_models(value, sid, op, agent, version):
    if not isinstance(value, dict) or value.get('protocol') != 'builder-session-model-profiles-v1' or (
        value.get('session_id') != sid or value.get('tenant_id') != op.tenant or value.get('user_id') != op.user
        or value.get('agent_id') != agent or value.get('version') != version
        or value.get('complete') is not False or value.get('selection_is_execution_permission') is not False):
        raise HTTPException(502, 'model context scope invalid')
    items, available = value.get('profiles'), value.get('available')
    if type(available) is not bool or not isinstance(items, list) or len(items) > 1 or available != bool(items):
        raise HTTPException(502, 'model context availability invalid')
    if not available:
        return {'status': 'unavailable', 'items': []}
    metadata = value.get('metadata')
    if not isinstance(metadata, dict):
        raise HTTPException(502, 'model context metadata unavailable')
    try:
        models = [ModelProfile.model_validate({**item, **{k: metadata[k] for k in (
            'model_id', 'revision', 'manifest_digest') if k in metadata}}).model_dump(mode='json') for item in items]
    except (ValidationError, ValueError, TypeError) as exc:
        raise HTTPException(502, 'model context pin invalid') from exc
    return {'status': 'verified_matches', 'items': models}


async def build_context(sid: str, query: str, request: Request, op: Operator, *, rag_query: str | None = None):
    """Bound the whole observation, including identity and all chained RPCs."""
    try:
        async with asyncio.timeout(CONTEXT_WALL_SECONDS):
            return await _build_context(sid, query, request, op, rag_query=rag_query)
    except TimeoutError as exc:
        raise HTTPException(503, {'code': 'BUILDER_CONTEXT_TIMEOUT',
                                 'message': 'Current observation wall deadline exceeded; no automatic retry'}) from exc


async def _build_context(sid: str, query: str, request: Request, op: Operator, *, rag_query: str | None = None):
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        raise HTTPException(422, "bounded nonblank planning query required")
    if rag_query is not None and (type(rag_query) is not str or not rag_query.strip() or not 1 <= len(rag_query) <= 2000):
        raise HTTPException(422, 'bounded nonblank RAG planning query required')
    if set(request.query_params) - {"query"} or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "planning scope overrides not accepted")
    if op.role < Role.ADMIN:
        raise HTTPException(403, "requires ADMIN")
    rag_flag = os.getenv('BUILDER_PLANNING_RAG_CONTEXT', '0')
    if rag_flag not in {'0', '1'} or (rag_flag == '1' and os.getenv('RUNTIME_BUILDER_PLANNING_POLICY') not in {
            'builder-typed-patch-v5', 'builder-declarative-intent-v6', 'builder-declarative-intent-v7', 'builder-declarative-intent-v8'}):
        raise HTTPException(503, {'code': 'BUILDER_RAG_CONTEXT_CONFIGURATION_INVALID'})
    agent, version, baseline = await catalogs.context(sid, scoped_request(request, {}), op)
    reads = [catalogs.tools(sid, scoped_request(request, {"query": query, "limit": 5}), query, 5, op),
             catalogs.skills(sid, scoped_request(request, {"limit": 5}), 5, op),
             catalogs.resources(sid, scoped_request(request, {"limit": 5}), None, 5, op),
             builder_model_profiles.profiles(sid, scoped_request(request, {}), op)]
    categories = ['tools', 'skills', 'resources', 'models']
    if rag_flag == '1':
        reads.append(builder_rag_candidates.build_candidates(sid, scoped_request(request, {}), op,
                                                            rag_query if rag_query is not None else query))
        categories.append('rag_profiles')
    values = await asyncio.gather(*reads, return_exceptions=True)
    projected, failures = {}, {}
    for category, value in zip(categories, values, strict=True):
        if isinstance(value, BaseException):
            if isinstance(value, HTTPException) and value.status_code in {401, 403, 404, 409, 400, 422}:
                raise value
            if not isinstance(value, HTTPException):
                raise value
            projected[category] = {"status": "unavailable", "items": []}
            if category == 'rag_profiles':
                projected[category].update(protocol='builder-rag-planning-context-v1', complete=False,
                                           selection_is_authorization=False)
                projected[category]['context_digest'] = payload_digest(projected[category])
            failures[category] = {"status_code": value.status_code, "reason": "authorization source unavailable; no references supplied"}
        else:
            if category == 'rag_profiles':
                projected[category] = builder_rag_candidates.planning_observation(value, sid=sid, agent=agent,
                                                                                 version=version, op=op)
            else:
                projected[category] = project_models(value, sid, op, agent, version) if category == 'models' else project(value, category)
    latest_agent, latest_version, latest = await catalogs.context(sid, scoped_request(request, {}), op)
    if latest_agent != agent or latest_version != version or payload_digest(baseline) != payload_digest(latest):
        raise HTTPException(409, "target changed while building planning context")
    capabilities = {"protocol": "builder-planning-context-v2" if rag_flag == '1' else "builder-planning-context-v1",
                    "query": query, **projected,
                    "complete": False,
                    "selection_is_authorization": False}
    capabilities["context_digest"] = payload_digest(capabilities)
    if len(canonical_json(capabilities).encode()) > 16384:
        raise HTTPException(502, "planning context exceeds budget")
    return {"protocol": "builder-planning-context-response-v1", "session_id": sid,
            "tenant_id": op.tenant, "user_id": op.user, "agent_id": agent, "version": version,
            "baseline_revision": baseline["revision"] if baseline else 0,
            "baseline_digest": payload_digest(baseline),
            "capabilities": capabilities, "failures": failures, "complete": False}


@router.get("/{sid}/planning-context")
async def read_context(sid: str, request: Request, query: Annotated[str, Query(min_length=1, max_length=1000)],
                       op: Operator = Depends(require(Role.ADMIN))):
    return await build_context(sid, query, request, op)
