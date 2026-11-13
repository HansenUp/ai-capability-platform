"""Owner-only reports and tenant-restricted minimal management summaries."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from runtime.api.auth import Principal, current_principal, require_admin
from runtime.quality import common, report
from runtime.quality.routes import QualityRoute
from runtime.state.db import SessionLocal

router = APIRouter(route_class=QualityRoute, tags=["Quality reports"])
admin_router = APIRouter(route_class=QualityRoute, tags=["Quality management summaries"])


@router.get("/v1/quality/regressions/{regression_id}/report")
async def owner_report(regression_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    from runtime.quality.regression import QualityRegression

    common.human(principal)
    async with SessionLocal() as session:
        row = await session.get(QualityRegression, str(regression_id), populate_existing=True)
        if row is None or row.tenant_id != principal.tenant_id or row.subject != principal.subject:
            raise HTTPException(404, "quality report unavailable")
        await common.authorize_agent(session, principal, row.agent_id, row.agent_version)
        return await report.build(session, row, principal=principal)


@router.get("/v1/quality/regressions/{regression_id}/report-applicability")
async def owner_report_applicability(regression_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    """One current report and its read-only, same-source applicability diagnosis."""
    from runtime.quality import applicability
    from runtime.quality.regression import QualityRegression

    common.human(principal)
    async with SessionLocal() as session:
        row = await session.get(QualityRegression, str(regression_id), populate_existing=True)
        if row is None or row.tenant_id != principal.tenant_id or row.subject != principal.subject:
            raise HTTPException(404, "quality report unavailable")
        await common.authorize_agent(session, principal, row.agent_id, row.agent_version)
        current_report = await report.build(session, row, principal=principal)
        return await applicability.build(session, row, principal, report_result=current_report)


@admin_router.get("/admin/quality/reports/{regression_id}")
async def admin_report(
    regression_id: UUID, tenant_id: str = Query(min_length=1, max_length=64), principal: Principal = Depends(require_admin)
) -> dict[str, Any]:
    from runtime.quality.regression import QualityRegression

    if principal.tenant_id != tenant_id:
        raise HTTPException(404, "quality report unavailable")
    async with SessionLocal() as session:
        row = await session.get(QualityRegression, str(regression_id), populate_existing=True)
        if row is None or row.tenant_id != tenant_id:
            raise HTTPException(404, "quality report unavailable")
        return report.management_summary(await report.build(session, row))
