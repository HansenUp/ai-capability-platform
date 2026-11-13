"""H independent same-request context/budget evidence boundary checks."""

from types import SimpleNamespace

import pytest
from sqlalchemy import update
from test_r2_run_inspector import idp as idp
from test_r2_run_inspector import inspector as inspector
from test_r2_run_inspector import records as records
from test_r2_run_inspector import user

from runtime.api.run_inspector import _context_evidence
from runtime.state import db
from runtime.state.db import Run, RunEventRow


def event(kind, payload):
    return SimpleNamespace(type=kind, payload=payload)


def test_latest_request_without_meter_does_not_inherit_prior_request_or_assembled():
    old = {"schema": "actual-request-context-v1", "marker": "old-meter"}
    latest_budget = {"max_input_tokens": 101}
    meter, budget = _context_evidence(
        [
            event("model.request", {"context_metering": old, "context_budget": {"max_input_tokens": 999}}),
            event("context.assembled", old),
            event("model.request", {"context_budget": latest_budget}),
        ]
    )
    assert meter is None
    assert budget == latest_budget


def test_latest_request_supplies_meter_and_budget_atomically():
    current = {"schema": "actual-request-context-v1", "marker": "current-meter"}
    current_budget = {"max_input_tokens": 22}
    meter, budget = _context_evidence(
        [
            event("model.request", {"context_metering": {"marker": "old"}, "context_budget": {"max_input_tokens": 999}}),
            event("model.request", {"context_metering": current, "context_budget": current_budget}),
            event("context.assembled", {"schema": "actual-request-context-v1", "marker": "unbound-newer-assembled"}),
        ]
    )
    assert meter == current and budget == current_budget
    assert _context_evidence([event("model.request", {"context_metering": current})]) == (current, None)


def test_assembled_fallback_without_request_has_no_inferred_budget():
    value = {"schema": "actual-request-context-v1", "marker": "assembled"}
    assert _context_evidence([event("context.assembled", value)]) == (value, None)
    assert _context_evidence([event("context.assembled", {"schema": "old"})]) == (None, None)
    assert _context_evidence([]) == (None, None)


@pytest.mark.parametrize("has_latest_meter", [False, True])
def test_inspector_http_same_request_and_owner(client, inspector, idp, records, has_latest_meter):
    rid = records(state="working")
    latest = {"schema": "actual-request-context-v1", "marker": "latest"}
    budget = {"max_input_tokens": 123}

    async def append():
        async with db.SessionLocal() as session:
            session.add(
                RunEventRow(
                    run_id=rid,
                    seq=5,
                    type="model.request",
                    payload={"context_metering": {"marker": "old"}, "context_budget": {"max_input_tokens": 999}},
                )
            )
            payload = {"context_budget": budget}
            if has_latest_meter:
                payload["context_metering"] = latest
            session.add(RunEventRow(run_id=rid, seq=6, type="model.request", payload=payload))
            await session.execute(update(Run).where(Run.run_id == rid).values(last_seq=6))
            await session.commit()

    client.portal.call(append)
    response = inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp))
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["context_metering"] == (latest if has_latest_meter else None)
    assert value["context_budget"] == budget
    denied = inspector.get(f"/v1/runs/{rid}/inspector", headers=user(idp, sub="other-reader"))
    assert denied.status_code in [403, 404]
    assert "max_input_tokens" not in denied.text and "latest" not in denied.text
