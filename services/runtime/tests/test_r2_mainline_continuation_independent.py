"""Independent cancellation guard: a terminal Run is not a terminal write operation."""
from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_r2_quality_regression import context  # noqa: F401

from runtime.quality import regression
from runtime.state import db


@pytest.mark.parametrize("operation_state", ["executing", "unknown"])
async def test_canceled_child_with_unresolved_operation_keeps_parent_and_new_requests_blocked(context, operation_state):  # noqa: F811
    http, _, body = context
    started = await http.post("/v1/quality/regressions", json=body)
    assert started.status_code == 200, started.text
    value = started.json()
    regression_id = value["regression_id"]
    run_id = value["children"][0]["run_id"]
    async with db.SessionLocal() as session:
        parent = await session.get(regression.QualityRegression, regression_id)
        parent.status = "UNKNOWN"
        child = await session.scalar(select(regression.QualityRegressionChild).where(
            regression.QualityRegressionChild.regression_id == regression_id,
        ))
        child.state = "UNKNOWN"
        run = await session.get(db.Run, run_id)
        run.state = "canceled"
        session.add(db.ToolOperation(
            operation_id="independent-" + uuid4().hex, run_id=run_id,
            call_id="unresolved-write", status=operation_state, epoch=0,
        ))
        await session.commit()
        before = await session.scalar(select(func.count()).select_from(db.Run))
    canceled = await http.post(f"/v1/quality/regressions/{regression_id}/cancel")
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "CANCEL_REQUESTED", canceled.text
    replacement = await http.post("/v1/quality/regressions", json=body | {"request_id": str(uuid4())})
    assert replacement.status_code == 409, replacement.text
    async with db.SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(db.Run)) == before
        operation = await session.scalar(select(db.ToolOperation).where(db.ToolOperation.run_id == run_id))
        assert operation.status == operation_state


async def test_operation_appearing_during_cancel_is_rechecked_before_parent_unlock(context, monkeypatch):  # noqa: F811
    from runtime.api import quality_regressions as api

    http, _, body = context

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interruption before child outcome")
        yield

    monkeypatch.setattr(api.runner, "drive", interrupted)
    started = await http.post("/v1/quality/regressions", json=body)
    assert started.status_code == 200, started.text
    value = started.json()
    run_id = value["children"][0]["run_id"]
    cancel = api.messages.cancel
    operation_id = "during-cancel-" + uuid4().hex

    async def operation_then_cancel(target, request, access):
        # Model the old dispatcher recording an unresolved operation after the
        # parent's initial read, immediately before actual Run cancellation.
        assert target == run_id
        async with db.SessionLocal() as session:
            session.add(db.ToolOperation(
                operation_id=operation_id, run_id=run_id, call_id="racing-write", status="unknown",
            ))
            await session.commit()
        return await cancel(target, request, access)

    monkeypatch.setattr(api.messages, "cancel", operation_then_cancel)
    canceled = await http.post(f'/v1/quality/regressions/{value["regression_id"]}/cancel')
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "CANCEL_REQUESTED", canceled.text
    replacement = await http.post("/v1/quality/regressions", json=body | {"request_id": str(uuid4())})
    assert replacement.status_code == 409, replacement.text
    async with db.SessionLocal() as session:
        assert (await session.get(db.Run, run_id)).state == "canceled"
        assert (await session.get(db.ToolOperation, operation_id)).status == "unknown"
