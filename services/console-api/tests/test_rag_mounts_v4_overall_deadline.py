"""Injected short context deadlines exercise actual V4 whole-wall wrapper, no sleep75s."""

import asyncio

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from console_api import rag_mounts as mounts
from console_api.auth import Operator

REAL_TIMEOUT = asyncio.timeout
V4 = "bounded-cited-chat-json-14b-v4"


def request():
    return Request({"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-bound-user")]})


@pytest.mark.parametrize("phase", ["initial_identity", "network", "late_identity"])
async def test_overall_v4_deadline_covers_all_awaits_and_returns_no_token(monkeypatch, phase):
    reference = {"generation": {"policy": V4}}
    calls = []
    requests = []
    cleanup = []
    windows = []

    def short_context(seconds):
        windows.append(seconds)
        assert seconds == 75
        return REAL_TIMEOUT(0.025)

    monkeypatch.setattr(mounts.asyncio, "timeout", short_context)

    async def blocked(label):
        try:
            await asyncio.Event().wait()
        finally:
            cleanup.append(label)

    async def identity(token, op):
        assert token == "synthetic-bound-user"  # noqa: S105 - synthetic test identity, no credential.
        calls.append("identity")
        if (phase == "initial_identity" and len(calls) == 1) or (phase == "late_identity" and len(calls) == 2):
            await blocked(phase)

    async def handler(req):
        assert req.headers["Authorization"] == "Bearer synthetic-bound-user"
        requests.append(req)
        if phase == "network":
            await blocked(phase)
        return httpx.Response(200, json={"protocol": "synthetic-rag-v1", "reference": reference})

    monkeypatch.setattr(mounts, "_identity", identity)
    monkeypatch.setattr(mounts, "_runtime_base", lambda: "http://runtime.test")
    monkeypatch.setattr(mounts, "_transport", httpx.MockTransport(handler))
    with pytest.raises(HTTPException) as error:
        await mounts.validate_config(
            {"synthetic_rag": reference}, Operator(user="alice", tenant="default", role="TENANT_ADMIN"), request(), timeout=500
        )
    assert error.value.status_code == 502
    assert error.value.detail == "RAG authorization source unavailable" and "synthetic-bound-user" not in str(error.value.detail)
    assert windows == [75] and cleanup == [phase]
    assert len(calls) == (2 if phase == "late_identity" else 1)
    assert len(requests) == (0 if phase == "initial_identity" else 1)
    if requests:
        assert requests[0].extensions["timeout"]["read"] == 500  # Wholewall still75, not perphase/caller500.


async def test_legacy_v3_does_not_enter_new_wall_or_late_identity(monkeypatch):
    reference = {"generation": {"policy": "bounded-cited-chat-json-v3"}}
    calls = []

    def forbidden(seconds):
        pytest.fail("V3 must keep old perrequest timeout behavior")

    monkeypatch.setattr(mounts.asyncio, "timeout", forbidden)

    async def identity(*args):
        calls.append(1)

    def handler(req):
        assert req.extensions["timeout"]["read"] == 5
        return httpx.Response(200, json={"protocol": "synthetic-rag-v1", "reference": reference})

    monkeypatch.setattr(mounts, "_identity", identity)
    monkeypatch.setattr(mounts, "_runtime_base", lambda: "http://runtime.test")
    monkeypatch.setattr(mounts, "_transport", httpx.MockTransport(handler))
    assert (
        await mounts.validate_config({"synthetic_rag": reference}, Operator(user="alice", tenant="default", role="TENANT_ADMIN"), request())
        == "synthetic-bound-user"
    )
    assert calls == [1]


async def test_external_cancellation_is_not_misreported_as_wall_timeout(monkeypatch):
    reference = {"generation": {"policy": V4}}
    entered = asyncio.Event()
    cleaned = asyncio.Event()

    async def identity(*args):
        return None

    async def handler(req):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    monkeypatch.setattr(mounts, "_identity", identity)
    monkeypatch.setattr(mounts, "_runtime_base", lambda: "http://runtime.test")
    monkeypatch.setattr(mounts, "_transport", httpx.MockTransport(handler))
    task = asyncio.create_task(
        mounts.validate_config({"synthetic_rag": reference}, Operator(user="alice", tenant="default", role="TENANT_ADMIN"), request())
    )
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
