"""审批收件箱只读边界：真实JWT验签、SQL范围、稳定分页、无参数泄露与状态重验。"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from runtime.api import approval_inbox, auth
from runtime.state import db
from runtime.state.db import Run, RunEventRow


@pytest.fixture
def idp(monkeypatch: pytest.MonkeyPatch) -> Iterator[IdP]:
    provider = IdP()
    strict = dataclasses.replace(auth.settings, auth_required=True, jwks_url=JWKS_URL, jwt_issuer=ISSUER, jwt_audience=AUDIENCE)
    monkeypatch.setattr(auth, "settings", strict)
    auth.set_transport_for_tests(provider.transport())
    yield provider
    auth.set_transport_for_tests(None)


@pytest.fixture
def inbox() -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(approval_inbox.router)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def records(client: Any) -> Iterator[Callable[..., str]]:
    ids: list[str] = []

    def add(**values: Any) -> str:
        run_id = str(uuid.uuid4())
        ids.append(run_id)

        async def insert() -> None:
            async with db.SessionLocal() as session:
                session.add(
                    Run(
                        run_id=run_id,
                        tenant_id=values.pop("tenant", "inbox-test"),
                        agent_id=values.pop("agent", "inbox-agent"),
                        agent_version="1",
                        model_alias=values.pop("model", "default-chat"),
                        subject=values.pop("subject", "human:owner"),
                        state=values.pop("state", "auth-required"),
                        created_at=values.pop("created_at", datetime.now(UTC)),
                        trace_id="sensitive-trace",
                        **values,
                    )
                )
                session.add(RunEventRow(run_id=run_id, seq=1, type="tool.requested", payload={"secret": "private-input"}))
                await session.commit()

        client.portal.call(insert)
        return run_id

    yield add

    async def cleanup() -> None:
        async with db.SessionLocal() as session:
            await session.execute(delete(RunEventRow).where(RunEventRow.run_id.in_(ids)))
            await session.execute(delete(Run).where(Run.run_id.in_(ids)))
            await session.commit()

    client.portal.call(cleanup)


def user(idp: IdP, sub: str = "reviewer", tenant: str = "inbox-test", **extra: Any) -> dict[str, str]:
    return bearer(idp.token({"sub": sub, "tenant": tenant, **extra}))


def test_inbox_filters_before_paging_and_only_discloses_minimum(inbox: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    wanted = records()
    records(tenant="foreign")
    records(subject="human:reviewer")
    records(state="completed")
    records(agent="f4-data-query")
    records(model="synthetic-sales")
    records(model="synthetic-analytics")
    response = inbox.get("/v1/approvals?limit=1", headers=user(idp))
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["run_id"] for item in body["items"]] == [wanted]
    assert body["next_cursor"] is None and body["snapshot_guaranteed"] is False
    assert set(body["items"][0]) == {"run_id", "agent_id", "agent_version", "state", "created_at", "pending_deadline", "preview_status"}
    assert body["items"][0]["pending_deadline"] is None
    assert body["items"][0]["preview_status"] == "unavailable"
    assert "private-input" not in response.text and "sensitive-trace" not in response.text and "human:owner" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["vary"] == "Authorization"


def test_inbox_requires_verified_human_and_rechecks_token(inbox: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    records()
    assert inbox.get("/v1/approvals").status_code == 401
    assert inbox.get("/v1/approvals", headers={"X-AI-Subject": "human:reviewer", "X-AI-Tenant": "inbox-test"}).status_code == 401
    assert inbox.get("/v1/approvals", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert inbox.get("/v1/approvals", headers=user(idp, client_id="service", realm_access={"roles": ["platform-admin"]})).status_code == 403
    assert inbox.get("/v1/approvals", headers=user(idp)).status_code == 200
    assert inbox.get("/v1/approvals", headers=user(idp, exp=1)).status_code == 401


def test_inbox_disabled_without_enforced_auth(inbox: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "settings", dataclasses.replace(auth.settings, auth_required=False))
    response = inbox.get("/v1/approvals", headers={"X-AI-Subject": "human:any", "X-AI-Tenant": "inbox-test"})
    assert response.status_code == 503


def test_admin_still_cannot_enumerate_own_or_reserved_runs(inbox: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    records(subject="human:reviewer")
    records(agent="f4-data-query")
    records(model="synthetic-sales")
    allowed = records()
    response = inbox.get("/v1/approvals", headers=user(idp, realm_access={"roles": ["platform-admin"]}))
    assert response.status_code == 200
    assert [item["run_id"] for item in response.json()["items"]] == [allowed]
    assert inbox.get("/v1/approvals", headers=user(idp, tenant="empty-tenant")).json()["items"] == []


def test_keyset_paging_is_stable_and_bound_to_identity(inbox: TestClient, idp: IdP, records: Callable[..., str]) -> None:
    stamp = datetime.now(UTC)
    ids = [records(created_at=stamp) for _ in range(5)]
    headers = user(idp)
    first = inbox.get("/v1/approvals?limit=2", headers=headers).json()
    cursor = first["next_cursor"]
    assert cursor
    second = inbox.get("/v1/approvals", params={"limit": 2, "cursor": cursor}, headers=headers).json()
    third = inbox.get("/v1/approvals", params={"limit": 2, "cursor": second["next_cursor"]}, headers=headers).json()
    found = [r["run_id"] for page in [first, second, third] for r in page["items"]]
    assert found == sorted(ids, reverse=True)
    assert third["next_cursor"] is None
    assert inbox.get("/v1/approvals", params={"cursor": cursor}, headers=user(idp, sub="other")).status_code == 422
    assert inbox.get("/v1/approvals", params={"cursor": cursor}, headers=user(idp, tenant="foreign")).status_code == 422


def test_page_rechecks_run_state_and_never_returns_total_or_events(
    inbox: TestClient, idp: IdP, records: Callable[..., str], client: Any
) -> None:
    stamp = datetime.now(UTC)
    first_id = records(created_at=stamp)
    second_id = records(created_at=stamp - timedelta(seconds=1))
    first = inbox.get("/v1/approvals?limit=1", headers=user(idp)).json()
    assert first["items"][0]["run_id"] == first_id

    async def finish() -> None:
        async with db.SessionLocal() as session:
            await session.execute(update(Run).where(Run.run_id == second_id).values(state="failed"))
            await session.commit()

    client.portal.call(finish)
    next_page = inbox.get("/v1/approvals", params={"cursor": first["next_cursor"]}, headers=user(idp)).json()
    assert next_page == {"items": [], "next_cursor": None, "snapshot_guaranteed": False}
    assert set(first) == {"items", "next_cursor", "snapshot_guaranteed"}


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 21}, {"cursor": ""}, {"cursor": "!bad"}, {"cursor": "x" * 513}])
def test_invalid_paging_parameters_fail_closed(inbox: TestClient, idp: IdP, params: dict[str, Any]) -> None:
    response = inbox.get("/v1/approvals", params=params, headers=user(idp))
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["vary"] == "Authorization"


def test_sql_read_is_bounded_and_selects_no_sensitive_columns(inbox: TestClient, idp: IdP, monkeypatch: pytest.MonkeyPatch) -> None:
    captured = []

    class EmptyResult:
        def all(self) -> list[Any]:
            return []

    class Session:
        async def __aenter__(self) -> Session:
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def execute(self, query: Any) -> EmptyResult:
            captured.append(query)
            return EmptyResult()

    monkeypatch.setattr(approval_inbox, "SessionLocal", Session)
    assert inbox.get("/v1/approvals?limit=3", headers=user(idp)).status_code == 200
    assert len(captured) == 1
    query = captured[0]
    assert query._limit_clause.value == 4
    assert [col.key for col in query.selected_columns] == ["run_id", "agent_id", "agent_version", "state", "created_at"]
    assert "subject" in str(query.whereclause) and "model_alias" in str(query.whereclause)


def test_queue_does_not_expand_original_run_list_or_terminal_read_access(
    inbox: TestClient, idp: IdP, records: Callable[..., str], client: Any
) -> None:
    run_id = records()
    headers = user(idp)
    queued = inbox.get("/v1/approvals", headers=headers)
    assert queued.status_code == 200
    assert [item["run_id"] for item in queued.json()["items"]] == [run_id]
    assert client.get("/v1/runs", headers=headers).json()["items"] == []
    assert client.get(f"/v1/runs/{run_id}", headers=headers).status_code == 200

    async def finish() -> None:
        async with db.SessionLocal() as session:
            await session.execute(update(Run).where(Run.run_id == run_id).values(state="failed"))
            await session.commit()

    client.portal.call(finish)
    assert inbox.get("/v1/approvals", headers=headers).json()["items"] == []
    assert client.get(f"/v1/runs/{run_id}", headers=headers).status_code == 403


def test_approval_qualification_is_rechecked_on_every_read(
    inbox: TestClient, idp: IdP, records: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    records()
    headers = user(idp)
    assert inbox.get("/v1/approvals", headers=headers).status_code == 200
    monkeypatch.setattr(approval_inbox, "approver_denial", lambda principal, owner: "approval eligibility revoked")
    response = inbox.get("/v1/approvals", headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "approval eligibility revoked"}


@pytest.mark.parametrize("query", ["tenant=foreign", "subject=human:other", "limit=1&limit=20", "cursor=a&cursor=b"])
def test_unknown_or_ambiguous_query_does_not_change_scope(inbox: TestClient, idp: IdP, query: str) -> None:
    response = inbox.get("/v1/approvals?" + query, headers=user(idp))
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["vary"] == "Authorization"


def test_authentication_errors_are_not_cacheable(inbox: TestClient, idp: IdP) -> None:
    for headers, status in [({}, 401), (user(idp, client_id="service"), 403), ({"Authorization": "Bearer invalid"}, 401)]:
        response = inbox.get("/v1/approvals", headers=headers)
        assert response.status_code == status
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["vary"] == "Authorization"
