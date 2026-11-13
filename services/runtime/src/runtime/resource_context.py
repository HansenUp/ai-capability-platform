"""Reverify the terminal human credential whenever mounted content is consumed."""

from __future__ import annotations

import math
import time
from dataclasses import replace

from fastapi import HTTPException

from runtime.api import auth, resource_mounts
from runtime.state.db import AgentVersion


async def resolve_for_execution(agent: AgentVersion, credential: str | None, subject: str | None = None) -> resource_mounts.ResolvedMounts:
    if not resource_mounts.parse_mounts(agent.config or {}):
        return resource_mounts.ResolvedMounts(content="", resources=[])
    if not credential or not auth.settings.auth_required:
        raise resource_mounts.ResourceMountError("RESOURCE_HUMAN_REQUIRED", "signed resource user credential required")
    try:
        claims = await auth.verify_jwt(credential)
        expiry = claims.get("exp")
        if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or expiry <= time.time():
            raise ValueError("expired")
        principal = replace(auth.principal_from_claims(claims), token=credential)
        if principal.tenant_id != agent.tenant_id or (subject is not None and principal.subject != subject):
            raise ValueError("scope mismatch")
    except (HTTPException, ValueError, KeyError, TypeError) as exc:
        raise resource_mounts.ResourceMountError("RESOURCE_IDENTITY_INVALID", "resource user identity unavailable or expired") from exc
    return await resource_mounts.resolve_mounts(agent.config or {}, principal)
