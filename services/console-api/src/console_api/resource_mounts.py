"""Console bridge for local versioned knowledge/data mounts; never service credential upgrade."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from console_api.auth import Operator, Role, require
from console_api.capability_catalog import CatalogRoute, _identity, _runtime_base, _snapshot, _token

router = APIRouter(tags=["Agent resource mounts"], route_class=CatalogRoute)
_transport: httpx.AsyncBaseTransport | None = None


async def _call(path: str, token: str, *, body: Any = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=5, transport=_transport, follow_redirects=False) as client:
            response = await client.request(
                "POST" if body is not None else "GET",
                _runtime_base() + path,
                headers={"Authorization": "Bearer " + token},
                json=body,
                params=params,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "resource authorization source unavailable") from exc
    if response.status_code != 200:
        raise HTTPException(
            response.status_code if response.status_code in {400, 401, 403, 404, 409, 422, 503} else 502,
            "resource references not accepted by current authorization source",
        )
    if len(response.content) > 131072:
        raise HTTPException(502, "resource metadata response too large")
    try:
        value = response.json()
    except ValueError as exc:
        raise HTTPException(502, "resource metadata response invalid") from exc
    if not isinstance(value, dict) or value.get("protocol") != "resource-mounts-v1":
        raise HTTPException(502, "resource metadata protocol invalid")
    return value


async def validate_config(config: dict[str, Any], op: Operator, request: Request) -> str | None:
    """Check exact supplied references as the bound human before saving/publishing; return in-memory JWT for Runtime recheck."""
    mounts = config.get("resource_mounts", [])
    if not isinstance(mounts, list) or len(mounts) > 8:
        raise HTTPException(409, "invalid resource mount references")
    if mounts == []:
        return None
    token = _token(request)
    await _identity(token, op)
    value = await _call("/v1/resources/validate", token, body={"mounts": mounts})
    resources = value.get("resources")
    if not isinstance(mounts, list) or not isinstance(resources, list) or len(resources) != len(mounts):
        raise HTTPException(502, "resource validation response does not match requested references")
    fields = ("kind", "resource_id", "version", "sha256")
    if any(
        not isinstance(a, dict) or not isinstance(b, dict) or any(a.get(k) != b.get(k) for k in fields)
        for a, b in zip(mounts, resources, strict=True)
    ):
        raise HTTPException(502, "resource validation response does not match requested versions")
    return token


@router.get("/agents/{agent_id}/versions/{version}/resource-catalog")
async def catalog(
    request: Request,
    agent_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[str, Path(min_length=1, max_length=32)],
    kind: Literal["knowledge", "dataset"] | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    if set(request.query_params) - {"kind", "limit"} or any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise HTTPException(400, "resource catalog query overrides are not accepted")
    token = _token(request)
    subject = await _identity(token, op)
    _, digest = await _snapshot(op, agent_id, version)
    params: dict[str, Any] = {"limit": limit}
    if kind is not None:
        params["kind"] = kind
    value = await _call("/v1/resources/catalog", token, params=params)
    if not isinstance(value.get("items"), list) or len(value["items"]) > limit or value.get("complete") is not False:
        raise HTTPException(502, "resource catalog response invalid")
    _, current = await _snapshot(op, agent_id, version)
    if digest != current:
        raise HTTPException(409, "saved Agent changed while reading resource catalog")
    # Only metadata, not resource bodies or upstream ACLs.
    fields = ("kind", "resource_id", "version", "sha256", "title", "media_type", "source", "data_class")
    items = [{k: item[k] for k in fields if k in item} for item in value["items"] if isinstance(item, dict)]
    if len(items) != len(value["items"]):
        raise HTTPException(502, "resource catalog item invalid")
    return {
        "protocol": "resource-mounts-v1",
        "items": items,
        "complete": False,
        "checked_at": value.get("checked_at"),
        "agent_id": agent_id,
        "agent_version": version,
        "config_digest": digest,
        "subject": subject,
        "tenant_id": op.tenant,
    }
