"""Registered V8 callback scope/late cancellation using synthetic signed packets; zero native."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from test_builder_managed_tools import fixture as _base_fixture
from test_builder_rag_discovery_v2 import context

from console_api import builder_managed_tools as tools
from console_api import builder_rag_candidates_v2 as reader
from console_api.builder_contracts import payload_digest


@pytest.fixture
def original(c, monkeypatch):
    return _base_fixture.__wrapped__(c, monkeypatch)


def version(c, original, value):
    async def change():
        async with tools.db.SessionLocal() as session:
            turn = await session.get(tools.db.BuilderConversationTurn, original[1])
            body = deepcopy(turn.input)
            body["managed_run"]["agent_version"] = value
            body["managed_run"]["planning_policy"] = {
                'managed-builder-v1': 'builder-managed-tool-decision-v9',
                'managed-builder-v2': 'builder-managed-tool-decision-v10',
                'managed-builder-v3': 'builder-managed-tool-decision-v11',
                'managed-builder-v4': 'builder-managed-tool-decision-v12',
                'managed-builder-v5': 'builder-managed-tool-decision-v13',
                'managed-builder-v6': 'builder-managed-tool-decision-v14',
                'managed-builder-v7': 'builder-managed-tool-decision-v15',
                'managed-builder-v8': 'builder-managed-tool-decision-v16',
                'managed-builder-v9': 'builder-managed-tool-decision-v17',
                'managed-builder-v10': 'builder-managed-tool-decision-v18',
                'managed-builder-v11': 'builder-managed-tool-decision-v19',
            }[value]
            turn.input = body
            await session.commit()

    c.portal.call(change)


def envelope(original):
    ctx = context("structured_v3")
    return {
        "protocol": "builder-session-rag-candidate-profiles-v2",
        "session_id": original[0],
        "tenant_id": original[2].tenant,
        "user_id": "alice",
        "agent_id": "candidate-only",
        "version": "1",
        "document": ctx["items"][0]["profile"]["document"],
        "items": ctx["items"],
        "unavailable": [{"mode": "keyword", "code": "RAG_TEMPLATE_UNAVAILABLE"}],
        "available": True,
        "complete": False,
        "selection_is_authorization": False,
    }


def test_actual_signed_v8_callback_requires_its_persisted_version(c, original, monkeypatch):
    version(c, original, "managed-builder-v8")
    selected = {}

    async def discover(sid, request, op, **kwargs):
        selected.update(kwargs)
        data = envelope(original)
        async with tools.db.SessionLocal() as session:
            row = await tools.builder_sessions.owned_session(session, sid, op)
            data["agent_id"], data["version"] = row.agent_id, row.version
        return data

    monkeypatch.setattr(reader, "build_candidates", discover)
    body = original[3]("discover_rag", {"query": "source.txt", "generation": "structured_v3"})
    result = original[4](body)
    assert result["result"]["protocol"] == "managed-builder-rag-discovery-v2"
    assert result["result"]["generation"] == "structured_v3"
    assert result["result_digest"] == payload_digest(result["result"])
    assert selected == {"query": "source.txt", "generation": "structured_v3"}
    version(c, original, "managed-builder-v6")
    with pytest.raises(HTTPException) as exc:
        original[4](body)
    assert exc.value.status_code == 409


@pytest.mark.parametrize(
    "status,detail,wrapped",
    [(409, {"code": "BUILDER_RAG_DOCUMENT_AMBIGUOUS"}, True), (409, {"code": "other"}, False), (403, "no access", False)],
)
def test_only_exact_trusted_ambiguity_is_wrapped(c, original, monkeypatch, status, detail, wrapped):
    version(c, original, "managed-builder-v8")

    async def refused(*args, **kwargs):
        raise HTTPException(status, detail)

    monkeypatch.setattr(reader, "build_candidates", refused)
    body = original[3]("discover_rag", {"query": "source.txt", "generation": "structured_v3"})
    if not wrapped:
        with pytest.raises(HTTPException) as exc:
            original[4](body)
        assert exc.value.status_code == status
    else:
        result = original[4](body)["result"]
        assert result["generation"] == "structured_v3"
        assert result["context"]["status"] == "selection_required" and result["context"]["items"] == []


def test_actual_cancel_committed_during_v8_discovery_rejects_late_observation(c, original, monkeypatch):
    version(c, original, "managed-builder-v8")

    async def discover(*args, **kwargs):
        await original[5](state="cancelled")
        return envelope(original)

    monkeypatch.setattr(reader, "build_candidates", discover)
    with pytest.raises(HTTPException) as exc:
        original[4](original[3]("discover_rag", {"query": "source.txt", "generation": "structured_v3"}))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("version", ["managed-builder-v7", "managed-builder-v6", None])
def test_v3_selector_cannot_be_adopted_by_older_actual_version(version):
    call = {"name": "discover_rag", "arguments": {"query": "source.txt", "generation": "structured_v3"}}
    with pytest.raises(HTTPException):
        tools.checked_call(call, managed_version=version)
    assert tools.checked_call(call, managed_version="managed-builder-v8")[1]["generation"] == "structured_v3"


@pytest.mark.parametrize("proof_mode", ["missing", "tampered", "wrong_tenant", "wrong_human", "wrong_session"])
def test_v8_callback_still_requires_exact_signature_scope(c, original, proof_mode):
    version(c, original, "managed-builder-v8")
    body = original[3]("discover_rag", {"query": "source.txt", "generation": "structured_v3"})
    with pytest.raises(HTTPException):
        original[4](body, proof_mode=proof_mode)
