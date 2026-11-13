"""Authorized list metadata is sourced from persisted Runs, never inferred cost/usage."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import update
from test_auth import IdP
from test_r2_run_inspector import idp as _idp
from test_r2_run_inspector import records as _records
from test_r2_run_inspector import user

from runtime.state import db
from runtime.state.db import Run

idp = _idp
records = _records


def test_list_metadata_is_authorized_and_does_not_include_event_payload(client: Any, idp: IdP, records: Callable[..., str]) -> None:
    own = records()
    foreign = records(subject="human:other")
    cross = records(tenant="other")
    response = client.get("/v1/runs", headers=user(idp))
    assert response.status_code == 200
    items = {r["run_id"]: r for r in response.json()["items"]}
    assert own in items and foreign not in items and cross not in items
    assert items[own]["mode"] == "async"
    assert items[own]["elapsed_ms"] == 4000
    assert items[own]["elapsed_scope"] == "created_to_terminal_including_wait"
    assert "tokens" not in items[own] and "cost" not in items[own]
    assert "private-output" not in response.text


def test_inline_and_unfinished_or_invalid_duration_keep_unknown(client: Any, idp: IdP, records: Callable[..., str]) -> None:
    active = records(state="working")
    invalid = records()

    async def change() -> None:
        async with db.SessionLocal() as session:
            await session.execute(update(Run).where(Run.run_id.in_([active, invalid])).values(durable=False))
            row = await session.get(Run, invalid)
            assert row is not None
            row.finished_at = row.created_at.replace(year=row.created_at.year - 1)
            await session.commit()

    client.portal.call(change)
    items = {r["run_id"]: r for r in client.get("/v1/runs", headers=user(idp)).json()["items"]}
    for run_id in [active, invalid]:
        assert items[run_id]["mode"] == "inline" and items[run_id]["elapsed_ms"] is None
