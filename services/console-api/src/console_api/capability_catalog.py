"""Agent 搭建用的授权工具检索；复用 Runtime 用户验签与 Gateway 发现策略。

这是有界搜索结果，不是全量能力目录或永久授权证明。Skill 独立目录逐依赖校验
用户策略及保存的 Agent 范围；上架状态不能替代许可。不会执行工具或写配置。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from starlette.responses import JSONResponse

from console_api import gateway_client, runtime_client
from console_api.auth import Operator, Role, assert_assigned, require
from console_api.db import AgentVersion, SessionLocal


class CatalogRoute(APIRoute):
    """成功、授权拒绝及参数错误都禁止缓存，避免跨身份复用读取结果。"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await original(request)
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                response = JSONResponse({"detail": "invalid catalog query"}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization, X-AI-User-Token, X-Console-User, X-Console-Tenant, X-Console-Role"
            return response

        return handle


router = APIRouter(tags=["Agent capability selection"], route_class=CatalogRoute)
_runtime_transport: httpx.AsyncBaseTransport | None = None
_MAX_RESPONSE_BYTES = 1024 * 1024


class CatalogTool(BaseModel):
    """仅投影策略检索契约内的字段，不转发上游额外负载。"""

    model_config = ConfigDict(extra="ignore", strict=True)
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(max_length=16000)
    input_schema: dict[str, Any]
    risk_level: Literal["read", "write_low", "write_high"]
    data_class: Literal["public", "internal", "confidential"]
    system: str = Field(min_length=1, max_length=128)
    tenant: str = Field(min_length=1, max_length=64)
    decision: Literal["allow", "require_approval"]
    supports_dry_run: bool = False
    requires_idempotency_key: bool = False


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    items: list[CatalogTool] = Field(max_length=20)
    degraded: bool


def _token(request: Request) -> str:
    authorization = request.headers.getlist("authorization")
    forwarded = request.headers.getlist("x-ai-user-token")
    if len(authorization) > 1 or len(forwarded) > 1:
        raise HTTPException(400, "ambiguous user token")
    bearer = None
    if authorization:
        if not authorization[0].lower().startswith("bearer "):
            raise HTTPException(401, "user bearer token required")
        bearer = authorization[0][7:]
    supplied = forwarded[0] if forwarded else bearer
    if bearer is not None and forwarded and bearer != supplied:
        raise HTTPException(400, "conflicting user tokens")
    if not supplied or len(supplied) > 16384 or any(c.isspace() for c in supplied):
        raise HTTPException(401, "user token required", headers={"WWW-Authenticate": "Bearer"})
    return supplied


def _runtime_base() -> str:
    """本轮仅允许本机身份核验，不能被请求参数重定向到任意主机。"""
    raw = runtime_client.RUNTIME_ADMIN_URL
    try:
        parsed = urlsplit(raw)
        valid = (
            parsed.scheme in {"http", "https"}
            and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and parsed.path in {"", "/"}
            and (parsed.port is None or 1 <= parsed.port <= 65535)
        )
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(503, "local catalog identity source is not configured")
    return raw.rstrip("/")


async def _identity(token: str, op: Operator) -> str:
    try:
        async with httpx.AsyncClient(timeout=5, transport=_runtime_transport, follow_redirects=False) as client:
            response = await client.get(_runtime_base() + "/v1/workbench/identity", headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        raise HTTPException(502, "catalog user identity source unavailable") from exc
    if response.status_code in {401, 403}:
        raise HTTPException(response.status_code, "catalog user identity not accepted")
    if response.status_code != 200 or len(response.content) > 16384:
        raise HTTPException(502, "catalog user identity source unavailable")
    try:
        identity = response.json()
    except ValueError as exc:
        raise HTTPException(502, "catalog user identity response invalid") from exc
    if (
        not isinstance(identity, dict)
        or identity.get("protocol") != "workbench-v1"
        or identity.get("auth_method") != "user"
        or not isinstance(identity.get("scope_id"), str)
        or re.fullmatch(r"[a-f0-9]{64}", identity["scope_id"]) is None
    ):
        raise HTTPException(502, "catalog user identity response invalid")
    client_id = identity.get("client_id")
    if identity.get("actor") is not None and (not isinstance(client_id, str) or not client_id or identity["actor"] != f"app:{client_id}"):
        raise HTTPException(403, "delegated catalog identity not enabled")
    if identity.get("tenant_id") != op.tenant or identity.get("subject") != f"human:{op.user}":
        raise HTTPException(403, "catalog user and Console operator binding differ")
    return str(identity["subject"])


async def _snapshot(op: Operator, agent_id: str, version: str) -> tuple[dict[str, Any], str]:
    async with SessionLocal() as session:
        await assert_assigned(session, op, agent_id)
        row = await session.scalar(
            select(AgentVersion).where(
                AgentVersion.tenant_id == op.tenant, AgentVersion.agent_id == agent_id, AgentVersion.version == version
            )
        )
        if row is None:
            raise HTTPException(404, "Agent version unavailable")
        snapshot = {"system_prompt": row.system_prompt, "model_alias": row.model_alias, "harness": row.harness, "config": row.config}
        encoded = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return row.config, hashlib.sha256(encoded).hexdigest()


def _discovery_scope(config: dict[str, Any]) -> list[str] | None:
    discovery = config.get("discovery")
    if discovery is None:
        return None
    if not isinstance(discovery, dict):
        raise HTTPException(409, "saved discovery configuration is invalid")
    scope = discovery.get("scope")
    if scope is not None and (
        not isinstance(scope, list)
        or len(scope) > 50
        or any(not isinstance(value, str) or not value or len(value) > 128 for value in scope)
    ):
        raise HTTPException(409, "saved discovery scope is invalid")
    return scope


@router.get("/agents/{agent_id}/versions/{version}/capability-catalog")
async def capability_catalog(
    request: Request,
    response: Response,
    agent_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[str, Path(min_length=1, max_length=32)],
    query: Annotated[str, Query(min_length=1, max_length=1000)],
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    """搜索已保存版本的可选工具；实际使用仍由发布和执行时权限重新裁决。"""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization, X-AI-User-Token, X-Console-User, X-Console-Tenant, X-Console-Role"
    allowed = {"query", "limit"}
    if set(request.query_params) - allowed or any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise HTTPException(400, "catalog query overrides are not accepted")
    if not query.strip():
        raise HTTPException(422, "catalog query must not be blank")
    token = _token(request)
    subject = await _identity(token, op)
    config, digest = await _snapshot(op, agent_id, version)
    body = {
        "query": query,
        "agent_id": agent_id,
        "agent_version": version,
        "agent_tenant": op.tenant,
        "scope": _discovery_scope(config),
        "limit": limit,
        "taint": [],
    }
    try:
        upstream = await gateway_client.request("POST", "/capabilities/search", user_token=token, json=body, timeout_s=10)
    except gateway_client.GatewayError as exc:
        raise HTTPException(502, "catalog policy source unavailable") from exc
    if upstream.status_code in {401, 403}:
        raise HTTPException(upstream.status_code, "catalog policy source denied the user")
    if upstream.status_code != 200 or len(upstream.content) > _MAX_RESPONSE_BYTES:
        raise HTTPException(502, "catalog policy source unavailable")
    try:
        result = SearchResponse.model_validate(upstream.json())
    except (ValueError, ValidationError) as exc:
        raise HTTPException(502, "catalog policy response invalid") from exc
    if (
        len(result.items) > limit
        or any(item.tenant != op.tenant for item in result.items)
        or len({item.id for item in result.items}) != len(result.items)
        or len({item.name for item in result.items}) != len(result.items)
    ):
        raise HTTPException(502, "catalog policy response scope invalid")
    _, latest_digest = await _snapshot(op, agent_id, version)
    if latest_digest != digest:
        raise HTTPException(409, "Agent configuration changed; search again")
    return {
        "agent_id": agent_id,
        "version": version,
        "tenant_id": op.tenant,
        "subject": subject,
        "source": "gateway_policy_search",
        "query": query,
        "tools": [item.model_dump() for item in result.items],
        "limit": limit,
        "degraded": result.degraded,
        "selection_status": "verified_matches" if result.items else "no_verified_matches",
        "complete": False,
        "snapshot_guaranteed": False,
        "config_digest": digest,
        "checked_at": datetime.now(UTC).isoformat(),
        "skills": {"status": "not_supported", "reason": "use the independently verified skill-catalog endpoint", "items": []},
    }


async def _skill_source(method: str, path: str, token: str, **kwargs: Any) -> Any:
    try:
        result = await gateway_client.request(method, path, user_token=token, timeout_s=10, **kwargs)
    except gateway_client.GatewayError as exc:
        raise HTTPException(502, "Skill authorization source unavailable") from exc
    if result.status_code in {401, 403}:
        raise HTTPException(result.status_code, "Skill source denied the user")
    if result.status_code != 200 or len(result.content) > _MAX_RESPONSE_BYTES:
        raise HTTPException(502, "Skill authorization source unavailable")
    try:
        value = result.json()
    except ValueError as exc:
        raise HTTPException(502, "Skill source response invalid") from exc
    if not isinstance(value, dict):
        raise HTTPException(502, "Skill source response invalid")
    return value


def _skill_manifest(detail: dict[str, Any], name: str, version: str, tenant: str) -> tuple[list[str], str, str] | None:
    if detail.get("tenant") != tenant:
        raise HTTPException(502, "Skill source tenant mismatch")
    if detail.get("name") != name or detail.get("version") != version:
        raise HTTPException(502, "Skill source reference mismatch")
    if detail.get("status") != "listed":
        return None
    manifest = detail.get("manifest")
    digest = detail.get("manifest_sha256")
    if not isinstance(manifest, dict) or not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
        raise HTTPException(502, "Skill manifest invalid")
    if any(manifest.get(key) != expected for key, expected in (("name", name), ("version", version), ("tenant", tenant))):
        raise HTTPException(502, "Skill manifest reference mismatch")
    capabilities = manifest.get("capabilities")
    risk = manifest.get("risk_level")
    if (
        not isinstance(capabilities, list)
        or len(capabilities) > 50
        or any(not isinstance(cid, str) or not cid or len(cid) > 128 for cid in capabilities)
        or len(set(capabilities)) != len(capabilities)
        or risk not in ("read", "write_low", "write_high")
    ):
        raise HTTPException(502, "Skill manifest capabilities invalid")
    return capabilities, digest, risk


@router.get("/agents/{agent_id}/versions/{version}/skill-catalog")
async def skill_catalog(
    request: Request,
    agent_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[str, Path(min_length=1, max_length=32)],
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    """上架不是许可：逐依赖按当前用户裁决，再以保存的 Agent 配置解析锁。"""
    if set(request.query_params) - {"limit"} or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "Skill catalog overrides are not accepted")
    token = _token(request)
    subject = await _identity(token, op)
    config, digest = await _snapshot(op, agent_id, version)
    tools = config.get("tools", [])
    if not isinstance(tools, list) or len(tools) > 500 or any(not isinstance(t, str) or not t or len(t) > 128 for t in tools):
        raise HTTPException(409, "saved tools configuration is invalid")
    scope = _discovery_scope(config) or []
    listing = await _skill_source("GET", "/skills", token, params={"status": "listed"})
    candidates = listing.get("items")
    if not isinstance(candidates, list) or any(not isinstance(item, dict) for item in candidates):
        raise HTTPException(502, "Skill list invalid")
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates[:limit]:
        name, skill_version = item.get("name"), item.get("version")
        if (
            not isinstance(name, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name) is None
            or not isinstance(skill_version, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,31}", skill_version) is None
            or (name, skill_version) in seen
        ):
            raise HTTPException(502, "Skill list reference invalid")
        seen.add((name, skill_version))
        if item.get("status") != "listed":
            continue
        path = f"/skills/{quote(name, safe='')}/versions/{quote(skill_version, safe='')}"
        manifest = _skill_manifest(await _skill_source("GET", path, token), name, skill_version, op.tenant)
        if manifest is None:
            continue
        capabilities, manifest_hash, risk = manifest
        approval = False
        denied = False
        for cid in capabilities:
            verdict = await _skill_source(
                "POST",
                "/authz/check",
                token,
                json={
                    "agent": agent_id,
                    "agent_version": version,
                    "agent_tenant": op.tenant,
                    "capability": cid,
                    "approved": False,
                    "taint": [],
                },
            )
            decision = verdict.get("decision")
            if verdict.get("reason") == "policy_unavailable" or decision not in ("allow", "deny", "require_approval"):
                raise HTTPException(502, "Skill policy decision unavailable")
            denied |= decision == "deny"
            approval |= decision == "require_approval"
        if denied:
            continue
        # Resolve rejects missing Agent grants and revoked Skill versions. A conflict is
        # an ineligible candidate, never an implicit grant or a partial success.
        try:
            resolved = await gateway_client.request(
                "POST",
                "/skills/resolve",
                user_token=token,
                timeout_s=10,
                json={
                    "agent_id": agent_id,
                    "tenant": op.tenant,
                    "skills": [{"name": name, "version": skill_version}],
                    "tools": tools,
                    "discovery_scope": scope,
                },
            )
        except gateway_client.GatewayError as exc:
            raise HTTPException(502, "Skill resolution source unavailable") from exc
        if resolved.status_code == 409:
            continue
        if resolved.status_code != 200 or len(resolved.content) > 16384:
            raise HTTPException(502, "Skill resolution unavailable")
        try:
            lock = resolved.json()
        except ValueError as exc:
            raise HTTPException(502, "Skill resolution invalid") from exc
        expected = [{"name": name, "version": skill_version, "manifest_sha256": manifest_hash}]
        if not isinstance(lock, dict) or lock.get("lock") != expected or lock.get("risk_level") not in ("read", "write_low", "write_high"):
            raise HTTPException(502, "Skill resolution binding invalid")
        current = _skill_manifest(await _skill_source("GET", path, token), name, skill_version, op.tenant)
        if current != manifest:
            raise HTTPException(409, "Skill changed; refresh catalog")
        selected.append(
            {
                "name": name,
                "version": skill_version,
                "manifest_sha256": manifest_hash,
                "risk_level": lock["risk_level"],
                "capabilities": capabilities,
                "requires_approval": approval,
            }
        )
    _, latest = await _snapshot(op, agent_id, version)
    if latest != digest:
        raise HTTPException(409, "Agent configuration changed; refresh catalog")
    return {
        "agent_id": agent_id,
        "version": version,
        "tenant_id": op.tenant,
        "subject": subject,
        "config_digest": digest,
        "source": "gateway_skill_policy",
        "items": selected,
        "limit": limit,
        "complete": False,
        "snapshot_guaranteed": False,
        "checked_at": datetime.now(UTC).isoformat(),
        "selection_status": "verified_matches" if selected else "no_verified_matches",
    }
