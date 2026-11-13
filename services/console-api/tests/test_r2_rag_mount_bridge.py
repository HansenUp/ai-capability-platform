"""RAG Console validation never substitutes operator headers for a human grant."""

from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from console_api import rag_mounts
from console_api.auth import Operator


def request() -> Request:
    return Request({"type": "http", "headers": [(b"x-ai-user-token", b"signed-user")]})


@pytest.mark.asyncio
async def test_requires_current_bound_identity(monkeypatch):
    identity = AsyncMock(side_effect=HTTPException(403, "binding mismatch"))
    monkeypatch.setattr(rag_mounts, "_identity", identity)
    with pytest.raises(HTTPException) as error:
        await rag_mounts.validate_config({"synthetic_rag": {}}, Operator(user="alice", role="TENANT_ADMIN", tenant="default"), request())
    assert error.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("upstream,expected", [(200, None), (404, 404), (503, 503), (500, 502)])
async def test_forwards_exact_token_and_requires_reference(monkeypatch, upstream, expected):
    ref = {"document_id": "abc", "version": "1", "sha256": "a" * 64, "top_k": 3}
    monkeypatch.setattr(rag_mounts, "_identity", AsyncMock(return_value="human:alice"))
    monkeypatch.setattr(rag_mounts, "_runtime_base", lambda: "http://127.0.0.1")

    def handler(req):
        assert req.headers["authorization"] == "Bearer signed-user"
        assert req.url.path == "/v1/rag/validate"
        return httpx.Response(upstream, json={"protocol": "synthetic-rag-v1", "reference": ref})

    monkeypatch.setattr(rag_mounts, "_transport", httpx.MockTransport(handler))
    op = Operator(user="alice", role="TENANT_ADMIN", tenant="default")
    if expected:
        with pytest.raises(HTTPException) as error:
            await rag_mounts.validate_config({"synthetic_rag": ref}, op, request())
        assert error.value.status_code == expected
    else:
        assert await rag_mounts.validate_config({"synthetic_rag": ref}, op, request()) == "signed-user"


@pytest.mark.asyncio
async def test_non_rag_does_not_require_identity(monkeypatch):
    identity = AsyncMock(side_effect=AssertionError("unexpected identity"))
    monkeypatch.setattr(rag_mounts, "_identity", identity)
    assert await rag_mounts.validate_config({}, Operator(user="alice", role="TENANT_ADMIN", tenant="default"), request()) is None
    identity.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,wait,calls", [("bounded-cited-chat-json-14b-v4", 75, 2), ("bounded-cited-chat-json-v3", 5, 1)])
async def test_target14_cold_asset_window_and_late_identity(monkeypatch, policy, wait, calls):
    ref = {"generation": {"policy": policy}}
    identity = AsyncMock(return_value="human:alice")
    monkeypatch.setattr(rag_mounts, "_identity", identity)
    monkeypatch.setattr(rag_mounts, "_runtime_base", lambda: "http://127.0.0.1")
    def handler(req):
        assert req.extensions["timeout"]["read"] == wait
        return httpx.Response(200, json={"protocol": "synthetic-rag-v1", "reference": ref})
    monkeypatch.setattr(rag_mounts, "_transport", httpx.MockTransport(handler))
    assert await rag_mounts.validate_config({"synthetic_rag": ref}, Operator(user="alice", role="TENANT_ADMIN", tenant="default"), request()) == "signed-user"
    assert identity.await_count == calls


@pytest.mark.asyncio
async def test_target14_late_identity_revoke_rejects(monkeypatch):
    ref = {"generation": {"policy": "bounded-cited-chat-json-14b-v4"}}
    monkeypatch.setattr(rag_mounts, "_identity", AsyncMock(side_effect=["human:alice", HTTPException(403, "revoked")]))
    monkeypatch.setattr(rag_mounts, "_runtime_base", lambda: "http://127.0.0.1")
    monkeypatch.setattr(rag_mounts, "_transport", httpx.MockTransport(lambda _: httpx.Response(200, json={"protocol": "synthetic-rag-v1", "reference": ref})))
    with pytest.raises(HTTPException) as error:
        await rag_mounts.validate_config({"synthetic_rag": ref}, Operator(user="alice", role="TENANT_ADMIN", tenant="default"), request())
    assert error.value.status_code == 403
