"""Actual SQLite CAS after real owned-source read; no Runtime execution."""

from copy import deepcopy
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified

from ai_contract.builder_managed_transport import HEADER, verify_packet
from console_api import builder_human_source_reader_v1 as source_reader
from console_api import builder_managed_client as client
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest
from runtime.execution import builder_staged_tool_policy_v6 as policy


def test_source_read_await_competing_binding_keeps_input_digest_but_loses_sql_cas(c, monkeypatch):
    sid, tid = uuid4().hex + uuid4().hex, uuid4().hex
    op = Operator("alice", "cas-public-synthetic", Role.ADMIN)
    plan = {"message": "执行模式为chat", "history": [], "baseline": None, "capabilities": None}
    intent = {"request_id": uuid4().hex, "message": plan["message"], "expected_revision": 0, "planning_mode": "managed-runtime-v1"}
    original_digest = payload_digest(intent)
    competitor = {"run_id": "run_" + "f" * 32, "source": "independent-other-caller-already-bound"}

    async def seed():
        async with db.SessionLocal() as s:
            target = db.BuilderSession(
                id=sid, tenant_id=op.tenant, user_id=op.user, agent_id="cas-target", version="1", revision=1, pending_action_id=None
            )
            s.add(target)
            value = {
                **intent,
                "baseline": None,
                "source_scope": source_reader.source_scope_for_creation(target, None, claimed_session_revision=1),
            }
            s.add(
                db.BuilderConversationTurn(
                    id=tid,
                    session_id=sid,
                    tenant_id=op.tenant,
                    user_id=op.user,
                    request_id=intent["request_id"],
                    input=value,
                    input_digest=original_digest,
                    state="planning",
                    result=None,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
            await s.commit()

    c.portal.call(seed)
    original_read = source_reader.read_source_bundle
    source_reads = []

    async def read_then_compete(session, original_sid, original_tid, operator):
        # Do not replace authorization, source validation, or the later real SQL CAS.
        bundle = await original_read(session, original_sid, original_tid, operator)
        source_reads.append(bundle["bundle_digest"])
        async with db.SessionLocal() as other:
            row = await other.get(db.BuilderConversationTurn, tid)
            assert row.input_digest == original_digest and "managed_run" not in row.input
            changed = deepcopy(row.input)
            changed["managed_run"] = competitor
            row.input = changed
            flag_modified(row, "input")
            await other.commit()
        return bundle

    posts = []

    def descriptor_only(request):
        packet = __import__("json").loads(request.content)
        posts.append(request.url.path)
        verify_packet(request.headers[HEADER], packet, tenant=op.tenant, subject="human:alice", session_id=sid)
        assert request.method == "POST"
        assert request.url.path == "/v1/builder/managed-definition", "A second Runtime POST must never be sent"
        return httpx.Response(
            200,
            json={
                "protocol": "managed-builder-definition-response-v1",
                "tenant_id": op.tenant,
                "subject": "human:alice",
                "session_id": sid,
                "turn_id": tid,
                "definition_digest": "d" * 64,
                "harness": "managed-builder",
                "version": "managed-builder-v22",
                "decision_policy": policy.POLICY,
                "model_alias": "managed-builder-planner",
                "agent_id": "platform-builder-public-test",
                "planner_manifest_digest": "7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54",
                "planner_resource_contract_digest": "80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1",
                **policy.native_protocol_pins(),
            },
        )

    monkeypatch.setenv("BUILDER_MANAGED_RUNTIME", "1")
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "c" * 64)
    monkeypatch.setenv("RUNTIME_BASE_URL", "http://runtime.public.test")
    monkeypatch.setattr(client, "_transport", httpx.MockTransport(descriptor_only))
    monkeypatch.setattr(source_reader, "read_source_bundle", read_then_compete)
    observed = None
    try:
        c.portal.call(partial(client.plan, sid, tid, plan, None, "synthetic-current-token", op))
    except (HTTPException, ValueError) as error:
        observed = error
    assert observed is not None
    assert len(source_reads) == 1
    assert posts == ["/v1/builder/managed-definition"]

    async def stored():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderConversationTurn, tid)
            return row.input_digest, row.input, row.state

    digest, value, state = c.portal.call(stored)
    assert digest == original_digest and value["managed_run"] == competitor and state == "planning"
    assert "planner_input" not in value
    # Keep the caller-visible 409 assertion after persistence/no-dispatch checks.
    assert isinstance(observed, HTTPException), "CAS conflict must retain its explicit 409 contract"
    assert observed.status_code == 409
