"""Current-subject candidate metadata for explicit quality-workbench selection.

This read does not publish, execute, certify model pins or grant quality eligibility.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

from runtime.api.auth import Principal, current_principal
from runtime.quality import common
from runtime.quality.routes import QualityRoute
from runtime.state import db

router = APIRouter(route_class=QualityRoute, tags=["Quality candidate context"])


class QualityCandidateContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    agent_id: str
    agent_version: str
    status: Literal["draft", "published", "retired"]
    config_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    rollout_percent: int = Field(ge=0, le=100)


@router.get("/v1/quality/agents/{agent_id}/versions/{version}/context", response_model=QualityCandidateContext)
async def candidate_context(
    agent_id: Annotated[str, Path(min_length=1, max_length=64)],
    version: Annotated[str, Path(min_length=1, max_length=32)],
    principal: Annotated[Principal, Depends(current_principal)],
) -> QualityCandidateContext:
    """Read the exact authorized version and the same digests used by regression."""
    common.human(principal)
    async with db.SessionLocal() as session:
        agent = await common.authorize_agent(session, principal, agent_id, version)
        return QualityCandidateContext(
            agent_id=agent.agent_id,
            agent_version=agent.version,
            status=cast(Literal["draft", "published", "retired"], agent.status),
            config_digest=common.config_digest(agent),
            snapshot_digest=common.snapshot_digest(agent),
            rollout_percent=agent.rollout_percent,
        )
