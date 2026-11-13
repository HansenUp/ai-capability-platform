"""Read-only current-human tool compatibility; creates no Run or permit."""
from typing import Any

from fastapi import APIRouter, Depends

from runtime.api.auth import Principal, current_principal
from runtime.api.draft_debug import DebugRoute, DEBUG_422
from runtime.execution import builder_tool_compatibility_v1

router = APIRouter(prefix="/v1/builder", tags=["Builder tool compatibility"], route_class=DebugRoute, responses={422: DEBUG_422})


@router.post("/tool-compatibility")
async def observe(body: dict[str, Any], principal: Principal = Depends(current_principal)):
    return await builder_tool_compatibility_v1.inspect(body, principal)
