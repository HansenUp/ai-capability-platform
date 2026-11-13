"""Cancellation cannot turn a missing child execution ledger into no-effect success."""
from uuid import uuid4

import pytest
from sqlalchemy import delete, update
from test_r2_quality_regression import context  # noqa: F401

from runtime.api import quality_regressions as api
from runtime.quality import regression
from runtime.state import db


@pytest.mark.parametrize("child_state", ["RESERVED", "STARTING", "RESUMING", "UNKNOWN"])
async def test_missing_child_cancel_stays_unknown_and_blocks_new_regression(context, monkeypatch, child_state):  # noqa: F811
    http, _, body = context

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interruption before execution")
        yield

    monkeypatch.setattr(api.runner, "drive", interrupted)
    started = await http.post("/v1/quality/regressions", json=body)
    assert started.status_code == 200, started.text
    result = started.json()
    run_id = result["children"][0]["run_id"]
    async with db.SessionLocal() as session:
        await session.execute(update(regression.QualityRegressionChild).where(
            regression.QualityRegressionChild.run_id == run_id).values(state=child_state))
        await session.execute(delete(db.Run).where(db.Run.run_id == run_id))
        await session.commit()
    cancelled = await http.post("/v1/quality/regressions/" + result["regression_id"] + "/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == ("CANCELLED" if child_state == "RESERVED" else "CANCEL_REQUESTED")
    assert cancelled.json()["summary"]["pass_rate"] is None
    retry = await http.post("/v1/quality/regressions", json=body | {"request_id": str(uuid4())})
    assert retry.status_code == (200 if child_state == "RESERVED" else 409), retry.text


@pytest.mark.parametrize("operation_status", ["executing", "unknown"])
async def test_cancelled_run_with_unsettled_operation_still_blocks_new_regression(context, monkeypatch, operation_status):  # noqa: F811
    http, _, body = context

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interruption")
        yield

    monkeypatch.setattr(api.runner, "drive", interrupted)
    started = await http.post("/v1/quality/regressions", json=body)
    result = started.json()
    run_id = result["children"][0]["run_id"]
    operation_id = "synthetic-" + uuid4().hex
    async with db.SessionLocal() as session:
        session.add(db.ToolOperation(operation_id=operation_id, run_id=run_id, call_id="synthetic-call", status=operation_status))
        await session.commit()
    endpoint = "/v1/quality/regressions/" + result["regression_id"] + "/cancel"
    first = await http.post(endpoint)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "CANCEL_REQUESTED"
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        assert run.state == "canceled"
        operation = await session.get(db.ToolOperation, operation_id)
        assert operation.status == operation_status
    assert (await http.post("/v1/quality/regressions", json=body | {"request_id": str(uuid4())})).status_code == 409
    async with db.SessionLocal() as session:
        operation = await session.get(db.ToolOperation, operation_id)
        operation.status = "failed"
        await session.commit()
    settled = await http.post(endpoint)
    assert settled.status_code == 200 and settled.json()["status"] == "STOPPED_PARTIAL", settled.text
