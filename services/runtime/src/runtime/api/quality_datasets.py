"""Explicit, private dataset editing and freezing for quality regressions."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from runtime.api.auth import Principal, current_principal
from runtime.quality import common, datasets
from runtime.quality.routes import QualityRoute
from runtime.state.db import SessionLocal

router = APIRouter(prefix="/v1/quality/datasets", route_class=QualityRoute, tags=["Quality datasets"])
CaptureID = Annotated[str, Field(min_length=1, max_length=64)]


class DatasetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    name: str = Field(min_length=1, max_length=128)
    capture_ids: list[CaptureID] = Field(default_factory=list, max_length=100)

    @field_validator("capture_ids")
    @classmethod
    def distinct(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate capture")
        return value

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("empty name")
        return value


class CreateDataset(DatasetBody):
    agent_id: str = Field(min_length=1, max_length=64)


class EditDataset(DatasetBody):
    expected_revision: int = Field(ge=1, strict=True)


class FreezeDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_revision: int = Field(ge=1, strict=True)


class CompatibilityCase(BaseModel):
    case_id: str
    compatible: bool
    reason_codes: list[str]


class DatasetCompatibility(BaseModel):
    schema_version: Literal["quality-dataset-compatibility-v1"] = Field(alias="schema")
    dataset_id: str
    agent_id: str
    agent_version: str
    dataset_digest: str | None
    config_digest: str
    snapshot_digest: str
    policy_digest: str | None
    status: Literal["ready", "recapture_required", "unavailable"]
    compatible: bool
    case_count: int
    compatible_cases: int
    reason_codes: list[str]
    cases: list[CompatibilityCase]
    next_action: Literal["run_regression", "capture_current_candidate", "resolve_unavailable"]


async def _after_collision(principal: Principal, action: str, request_id: str, payload: dict[str, Any], agent_id: str) -> dict[str, Any]:
    async with SessionLocal() as session:
        await common.authorize_agent(session, principal, agent_id)
        result = await datasets.replay(session, principal, action, request_id, payload)
        if result is None:
            raise HTTPException(409, "quality dataset concurrent request conflict")
        return result


@router.post("", status_code=201)
async def create_dataset(body: CreateDataset, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    payload, request_id = body.model_dump(mode="json"), str(body.request_id)
    try:
        async with SessionLocal() as session:
            await common.authorize_agent(session, principal, body.agent_id)
            existing = await datasets.replay(session, principal, "create", request_id, payload)
            if existing is not None:
                return existing
            await datasets.captures(session, principal, body.agent_id, body.capture_ids)
            row = datasets.QualityDataset(
                dataset_id=str(uuid4()),
                tenant_id=principal.tenant_id,
                subject=principal.subject,
                agent_id=body.agent_id,
                name=body.name,
                state="draft",
                revision=1,
                capture_ids=sorted(body.capture_ids),
            )
            session.add(row)
            await session.flush()
            result = datasets.view(row)
            datasets.record(session, principal, "create", request_id, payload, result)
            await session.commit()
            return result
    except IntegrityError:
        return await _after_collision(principal, "create", request_id, payload, body.agent_id)


@router.get("")
async def list_datasets(
    agent_id: str = Query(min_length=1, max_length=64), principal: Principal = Depends(current_principal)
) -> dict[str, Any]:
    async with SessionLocal() as session:
        await common.authorize_agent(session, principal, agent_id)
        rows = (
            await session.scalars(
                select(datasets.QualityDataset)
                .where(
                    datasets.QualityDataset.tenant_id == principal.tenant_id,
                    datasets.QualityDataset.subject == principal.subject,
                    datasets.QualityDataset.agent_id == agent_id,
                )
                .order_by(datasets.QualityDataset.created_at.desc(), datasets.QualityDataset.dataset_id)
                .limit(100)
            )
        ).all()
        return {"items": [datasets.view(row) for row in rows]}


@router.get("/requests/{request_id}")
async def get_request(
    request_id: UUID,
    action: Literal["create", "edit", "freeze"] = Query(),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    common.human(principal)
    async with SessionLocal() as session:
        operation = await session.get(datasets.QualityDatasetOperation, datasets.operation_id(principal, action, str(request_id)))
        if operation is None:
            raise HTTPException(404, "quality dataset request unavailable")
        await common.authorize_agent(session, principal, str(operation.result["agent_id"]))
        return operation.result


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: UUID, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    async with SessionLocal() as session:
        return datasets.view(await datasets.owned(session, str(dataset_id), principal))


@router.get("/{dataset_id}/compatibility", response_model=DatasetCompatibility)
async def dataset_compatibility(
    dataset_id: UUID,
    agent_version: str = Query(min_length=1, max_length=32),
    principal: Principal = Depends(current_principal),
) -> dict[str, Any]:
    """Read-only reuse check; ready never implies regression or publication passed."""
    from runtime.quality import reuse

    async with SessionLocal() as session:
        return await reuse.inspect(session, str(dataset_id), agent_version, principal)


@router.put("/{dataset_id}")
async def edit_dataset(dataset_id: UUID, body: EditDataset, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    payload, request_id = body.model_dump(mode="json") | {"dataset_id": str(dataset_id)}, str(body.request_id)
    agent_id = ""
    try:
        async with SessionLocal() as session:
            row = await datasets.owned(session, str(dataset_id), principal)
            agent_id = row.agent_id
            existing = await datasets.replay(session, principal, "edit", request_id, payload)
            if existing is not None:
                return existing
            await datasets.captures(session, principal, row.agent_id, body.capture_ids)
            await datasets.change(session, row, body.expected_revision, name=body.name, capture_ids=sorted(body.capture_ids))
            result = datasets.view(row)
            datasets.record(session, principal, "edit", request_id, payload, result)
            await session.commit()
            return result
    except IntegrityError:
        return await _after_collision(principal, "edit", request_id, payload, agent_id)


@router.post("/{dataset_id}/freeze")
async def freeze_dataset(dataset_id: UUID, body: FreezeDataset, principal: Principal = Depends(current_principal)) -> dict[str, Any]:
    payload, request_id = body.model_dump(mode="json") | {"dataset_id": str(dataset_id)}, str(body.request_id)
    agent_id = ""
    try:
        async with SessionLocal() as session:
            row = await datasets.owned(session, str(dataset_id), principal)
            agent_id = row.agent_id
            existing = await datasets.replay(session, principal, "freeze", request_id, payload)
            if existing is not None:
                return existing
            cases = await datasets.captures(session, principal, row.agent_id, row.capture_ids)
            if not cases:
                raise HTTPException(409, "quality dataset must contain cases before freeze")
            await datasets.change(
                session, row, body.expected_revision, state="frozen", frozen_cases=cases, dataset_digest=datasets.frozen_digest(row, cases)
            )
            result = datasets.view(row)
            datasets.record(session, principal, "freeze", request_id, payload, result)
            await session.commit()
            return result
    except IntegrityError:
        return await _after_collision(principal, "freeze", request_id, payload, agent_id)
