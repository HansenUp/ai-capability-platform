"""Equivalent saved-version/session compatibility reads; never mutates drafts."""
from fastapi import APIRouter, Depends, Request

from . import builder_tool_compatibility_v1 as business
from . import capability_catalog
from .auth import Operator, Role, require

router = APIRouter(route_class=capability_catalog.CatalogRoute)
router.include_router(business.router)


@router.get("/agents/{agent_id}/versions/{version}/tool-compatibility")
async def saved_version(agent_id: str, version: str, request: Request,
                        expected_catalog_digest: str | None = None,
                        op: Operator = Depends(require(Role.ADMIN))):
    return await business.inspect_version(agent_id, version, request, op,
                                          expected_catalog_digest=expected_catalog_digest)
