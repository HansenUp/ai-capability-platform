"""Read-only create-context: resource discovery without silently creating an Agent.

Only the existing signed terminal-human resource catalog supports this context.
Tools/Skills require a saved Agent scope; model aliases are not a model permission
catalog. Unsupported categories stay explicit rather than becoming fake choices.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from console_api import capability_catalog, resource_mounts
from console_api.auth import Operator, Role, require

router = APIRouter(tags=["Builder create context"], route_class=capability_catalog.CatalogRoute)


class ResourceMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    kind: Literal["knowledge", "dataset"]
    resource_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    title: str = Field(max_length=128)
    media_type: Literal["text/plain", "application/json"]
    source: Literal["local-synthetic-versioned"]
    data_class: Literal["internal"]


def _unsupported(reason: str) -> dict[str, Any]:
    return {"status": "unsupported", "items": [], "reason": reason, "complete": False}


@router.get("/builder/create-context")
async def create_context(
    request: Request,
    kind: Literal["knowledge", "dataset"] | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 20,
    op: Operator = Depends(require(Role.ADMIN)),
) -> dict[str, Any]:
    if set(request.query_params) - {"kind", "limit"} or any(
        len(request.query_params.getlist(key)) != 1 for key in request.query_params
    ):
        raise HTTPException(400, "create-context scope overrides are not accepted")
    token = capability_catalog._token(request)
    subject = await capability_catalog._identity(token, op)
    params: dict[str, Any] = {"limit": limit}
    if kind is not None:
        params["kind"] = kind
    value = await resource_mounts._call("/v1/resources/catalog", token, params=params)
    raw = value.get("items")
    if not isinstance(raw, list) or len(raw) > limit or value.get("complete") is not False:
        raise HTTPException(502, "create-context resource catalog response invalid")
    try:
        # ACLs/content and any future private fields never leave this metadata projection.
        items = [ResourceMetadata.model_validate(item).model_dump() for item in raw]
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, "create-context resource metadata invalid") from exc
    keys = [(item["kind"], item["resource_id"], item["version"]) for item in items]
    if len(set(keys)) != len(keys) or any(kind is not None and item["kind"] != kind for item in items):
        raise HTTPException(502, "create-context resource catalog scope invalid")
    if any(isinstance(item, dict) and item.get("tenant_id", op.tenant) != op.tenant for item in raw):
        raise HTTPException(502, "create-context resource tenant mismatch")
    return {
        "protocol": "builder-create-context-v1",
        "tenant_id": op.tenant,
        "subject": subject,
        "scope": {"type": "create", "terminal_human_required": True, "saved_agent_required": False},
        "resources": {"status": "verified_matches" if items else "no_verified_matches", "items": items,
                      "source": "runtime_signed_human_resource_catalog", "complete": False},
        "models": _unsupported("No create-context authorized model catalog; saved aliases do not prove model availability or access."),
        "tools": _unsupported("Tool selection requires the existing saved Agent/version policy scope."),
        "skills": _unsupported("Skill dependency authorization and resolution require the existing saved Agent/version scope."),
        "checked_at": datetime.now(UTC).isoformat(),
        "limit": limit,
        "complete": False,
        "snapshot_guaranteed": False,
        "selection_is_authorization": False,
        "save_revalidation_required": True,
    }
