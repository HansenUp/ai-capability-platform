"""Actual owned Turn source with read/candidate tools; never a save dispatcher."""

from copy import deepcopy
from functools import partial
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from test_builder_rag_candidates import setup as candidate_setup

from ai_contract.builder_managed_transport import HEADER, sign_packet, tool_payload
from console_api import builder_managed_tools as tools
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def fixture(c, monkeypatch):
    headers, sid, _, _, _ = candidate_setup(c, monkeypatch)
    op = Operator("alice", headers["X-Console-Tenant"], Role.ADMIN)
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "f" * 64)
    tid = uuid4().hex
    rid = "run_" + "c" * 20

    async def seed():
        async with tools.db.SessionLocal() as session:
            target = await tools.builder_sessions.owned_session(session, sid, op)
            session.add(
                tools.db.BuilderConversationTurn(
                    id=tid,
                    session_id=sid,
                    tenant_id=op.tenant,
                    user_id=op.user,
                    request_id="managed-original",
                    input_digest="a" * 64,
                    state="planning",
                    input={
                        "managed_run": {
                            "run_id": rid,
                            "definition_digest": "d" * 64,
                            "session_revision": target.revision,
                            "baseline_digest": payload_digest(None),
                        }
                    },
                )
            )
            await session.commit()

    c.portal.call(seed)

    async def identity(token, who):
        if token != headers["X-AI-User-Token"] or who != op:
            raise HTTPException(403, "identity mismatch")

    monkeypatch.setattr(tools, "_identity", identity)

    def body(name="read_current_draft", arguments=None, **kw):
        return tools.ToolRequest(
            run_id=rid, call_id="e" * 32, definition_digest="d" * 64, tool_call={"name": name, "arguments": arguments or {}}, **kw
        )

    def invoke(value=None, who=None, proof_mode="valid"):
        value = value or body()
        packet = tool_payload(value.model_dump(mode="json"), session_id=sid, turn_id=tid, operator_role=op.role.name)
        if proof_mode == "wrong_role":
            packet["operator_role"] = "PLATFORM_ADMIN"
        proof = sign_packet(
            packet,
            tenant="other" if proof_mode == "wrong_tenant" else op.tenant,
            subject="human:bob" if proof_mode == "wrong_human" else "human:alice",
            session_id="a" * 32 if proof_mode == "wrong_session" else sid,
        )
        if proof_mode == "tampered":
            proof += "A"
        outgoing = {**headers, **({HEADER: proof} if proof_mode != "missing" else {})}
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "query_string": b"",
                "headers": [(key.lower().encode(), val.encode()) for key, val in outgoing.items()],
            }
        )
        return c.portal.call(partial(tools.dispatch, sid, tid, value, request, who or op))

    async def change(*, state=None, revision=False):
        async with tools.db.SessionLocal() as session:
            if state:
                row = await session.get(tools.db.BuilderConversationTurn, tid)
                row.state = state
            if revision:
                target = await tools.builder_sessions.owned_session(session, sid, op)
                target.revision += 1
            await session.commit()

    def authorize(mode='valid'):
        value = tools.AuthorizationRequest(run_id=rid, definition_digest='d' * 64)
        packet = {'protocol': 'managed-builder-authorization-v1', 'session_id': sid, 'turn_id': tid,
                  'operator_role': 'PLATFORM_ADMIN' if mode == 'wrong_role' else op.role.name,
                  'body': value.model_dump(mode='json')}
        proof = sign_packet(packet, tenant=op.tenant, subject='human:alice', session_id=sid)
        outgoing = [(key.lower().encode(), val.encode()) for key, val in headers.items()]
        if mode != 'missing':
            outgoing.append((HEADER.lower().encode(), (proof + 'A' if mode == 'tampered' else proof).encode()))
        if mode == 'duplicate':
            outgoing.append((HEADER.lower().encode(), proof.encode()))
        request = Request({'type': 'http', 'method': 'POST', 'path': '/', 'query_string': b'', 'headers': outgoing})
        return c.portal.call(partial(tools.authorize, sid, tid, value, request, op))

    return sid, tid, op, body, invoke, change, authorize


def test_real_owned_read_no_agent_write(c, fixture):
    value = fixture[4]()
    assert value["result"] == {"baseline": None}
    assert value["result_digest"] == payload_digest(value["result"])
    assert value["session_id"] == fixture[0] and value["subject"] == "human:alice"


@pytest.mark.parametrize("name", ["confirm", "save_draft", "publish", "create_agent", "discover_admin_secrets"])
def test_no_approval_or_recursion_tools(c, fixture, name):
    with pytest.raises(HTTPException) as exc:
        fixture[4](fixture[3](name))
    assert exc.value.status_code == 409


@pytest.mark.parametrize("state", ["cancelled", "unknown", "failed", "completed"])
def test_inactive_turn_cannot_call(c, fixture, state):
    c.portal.call(partial(fixture[5], state=state))
    with pytest.raises(HTTPException) as exc:
        fixture[4]()
    assert exc.value.status_code == 409


def test_cross_human_and_revision_rejected(c, fixture):
    with pytest.raises(HTTPException) as exc:
        fixture[4](who=Operator("bob", fixture[2].tenant, Role.ADMIN))
    assert exc.value.status_code in {403, 404}
    c.portal.call(partial(fixture[5], revision=True))
    with pytest.raises(HTTPException) as exc:
        fixture[4]()
    assert exc.value.status_code == 409


def test_late_cancelled_discovery_result_discarded(c, fixture, monkeypatch):
    async def discover(*args):
        await fixture[5](state="cancelled")
        return {"catalog": {"tools": [{"id": "cap.read", "name": "read"}]}}

    monkeypatch.setattr(tools.catalogs, "tools", discover)
    with pytest.raises(HTTPException) as exc:
        fixture[4](fixture[3]("discover_tools", {"query": "public"}))
    assert exc.value.status_code == 409


def test_candidate_is_not_proposal_or_save(c, fixture):
    intent = {
        "decision": "propose",
        "persona": {"kind": "set", "value": "hello"},
        "execution": {"kind": "keep"},
        "harness": {"kind": "keep"},
        "config": {"kind": "keep"},
        "question": None,
    }
    candidate = {"system_prompt": "hello", "model_alias": "default-chat", "harness": None, "config": {}}
    value = fixture[4](fixture[3]("propose_intent", {"intent": intent}, candidate=candidate, compilation_evidence=deepcopy(intent)))
    assert value["result"]["candidate"] == candidate
    assert value["result"]["confirmable"] is False and value["result"]["executes_actions"] is False

    async def read():
        async with tools.db.SessionLocal() as session:
            row = await tools.builder_sessions.owned_session(session, fixture[0], fixture[2])
            return row.pending_action_id, await tools.builder_sessions.target_baseline(session, fixture[2], row.agent_id, row.version)

    assert c.portal.call(read) == (None, None)


def test_pure_compile_rejection_has_no_candidate(c, fixture):
    intent = {"decision": "propose"}
    value = fixture[4](
        fixture[3]("propose_intent", {"intent": intent}, compilation_evidence=intent, candidate_rejection="BUILDER_INTENT_REJECTED")
    )
    result = value["result"]
    assert result["candidate_rejected"] is True and result["candidate"] is None
    assert result["original_intent"] == intent and result["reason_code"] == "BUILDER_INTENT_REJECTED"


def test_untrusted_target_arguments_rejected(c, fixture):
    with pytest.raises(HTTPException):
        fixture[4](fixture[3]("read_current_draft", {"agent_id": "other"}))


@pytest.mark.parametrize("mode", ["missing", "tampered", "wrong_tenant", "wrong_human", "wrong_session", "wrong_role"])
def test_callback_requires_exact_server_origin(c, fixture, mode):
    with pytest.raises(HTTPException) as exc:
        fixture[4](proof_mode=mode)
    assert exc.value.status_code == 403


def test_native_authorization_only_metadata_and_cancelled_source_denied(c, fixture):
    result = fixture[6]()
    assert result['authorized'] is True and len(result['source_digest']) == 64
    assert not any(key in result for key in ('baseline', 'draft', 'config', 'tools', 'token'))
    c.portal.call(partial(fixture[5], state='cancelled'))
    with pytest.raises(HTTPException) as exc:
        fixture[6]()
    assert exc.value.status_code == 409


@pytest.mark.parametrize('mode', ['missing', 'tampered', 'wrong_role', 'duplicate'])
def test_native_authorization_proof_strict(c, fixture, mode):
    with pytest.raises(HTTPException) as exc:
        fixture[6](mode)
    assert exc.value.status_code == 403


def test_native_authorization_timeout_is503(c, fixture, monkeypatch):
    import asyncio

    async def slow(*args):
        await asyncio.sleep(1)
    monkeypatch.setattr(tools, 'AUTHORIZATION_WALL_SECONDS', 0.01)
    monkeypatch.setattr(tools, '_identity', slow)
    with pytest.raises(HTTPException) as exc:
        fixture[6]()
    assert exc.value.status_code == 503


def test_exact_rag_ambiguity_is_actionable_observation(c, fixture, monkeypatch):
    async def ambiguous(*args):
        raise HTTPException(409, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'})
    monkeypatch.setattr(tools.builder_rag_candidates, 'build_candidates', ambiguous)
    result = fixture[4](fixture[3]('discover_rag', {'query': 'public'}))['result']
    assert result == {'protocol': 'managed-builder-rag-selection-required-v1', 'status': 'selection_required',
                      'items': [], 'complete': False, 'selection_is_authorization': False,
                      'reason_code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'}


@pytest.mark.parametrize('status,detail', [
    (409, {'code': 'OTHER'}), (409, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS', 'raw': 'not forwarded'}),
    (401, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'}), (403, 'denied'), (503, 'unavailable'),
])
def test_other_rag_failures_never_become_empty_success(c, fixture, monkeypatch, status, detail):
    async def denied(*args):
        raise HTTPException(status, detail)
    monkeypatch.setattr(tools.builder_rag_candidates, 'build_candidates', denied)
    with pytest.raises(HTTPException) as exc:
        fixture[4](fixture[3]('discover_rag', {'query': 'public'}))
    assert exc.value.status_code == status


def test_cancelled_ambiguity_result_not_adopted(c, fixture, monkeypatch):
    async def ambiguous(*args):
        await fixture[5](state='cancelled')
        raise HTTPException(409, {'code': 'BUILDER_RAG_DOCUMENT_AMBIGUOUS'})
    monkeypatch.setattr(tools.builder_rag_candidates, 'build_candidates', ambiguous)
    with pytest.raises(HTTPException) as exc:
        fixture[4](fixture[3]('discover_rag', {'query': 'public'}))
    assert exc.value.status_code == 409
