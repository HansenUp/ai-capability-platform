"""Actual Runtime DB/Runner/Broker clarification path with controlled native bytes.

No original MT01 input/output reconstruction, no native inference or network.
"""

import json
from uuid import uuid4

import httpx
from sqlalchemy import select
from test_auth import idp  # noqa: F401 - signed synthetic identity fixture

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v9 as semantic
from ai_contract.builder_managed_transport import HEADER, sign_packet, verify_packet
from runtime.execution import builder_semantic_managed_v1 as managed
from runtime.harness import registry
from runtime.harness.builder_semantic_v5 import SemanticBuilderHarness
from runtime.loop import runner
from runtime.run import invariant
from runtime.state import db


def test_legal_v9_clarify_reaches_actual_runner_terminal_without_save_or_confirmation(client, monkeypatch, idp, record_property):  # noqa: F811
    tenant, sid, tid = uuid4().hex, uuid4().hex, uuid4().hex
    credential = idp.token({"sub": "alice", "tenant": tenant})
    monkeypatch.setenv("BUILDER_CONTEXT_PROOF_SECRET", "00" * 32)
    monkeypatch.setenv("RUNTIME_EXTERNAL_VALIDATION_ENABLED", "1")
    monkeypatch.setenv("RUNTIME_EXTERNAL_SEMANTIC_VALIDATION", "1")
    monkeypatch.setenv("RUNTIME_BUILDER_CONSOLE_URL", "http://127.0.0.1:9997")
    for kind in ("CHAT", "EMBEDDING", "RERANK"):
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_BASE_URL", "http://127.0.0.1:9998/v1")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_MODEL", "controlled-clarify-engineering")
        monkeypatch.setenv(f"RUNTIME_EXTERNAL_{kind}_API_KEY", "synthetic-not-real")
    message = "Public engineering request: ask for the missing persona before proposing a configuration."
    scope = {"tenant_id": tenant, "user_id": "alice", "session_id": sid, "agent_id": "engineering-target",
             "version": "1", "session_revision": 1, "agent_revision": 0, "baseline_digest": sources.digest(None)}
    turn = {**{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version", "session_revision")},
            "turn_id": tid, "request_id": "controlled-clarify-request", "state": "planning", "message": message,
            "turn_input_digest": sources.digest(message), "assistant_result": None}
    bundle = sources.build_bundle(scope, [turn], current_turn_id=tid, pending_action_id=None)
    profile = {"profile_id": "local-standalone-generation-v1", "model_alias": "local-qwen", "harness": "mock",
               "config": {"data_class": "public", "tools": [], "local_generation": {"policy": "locked-local-chat-v1", "model_digest": "a" * 64}},
               "model_id": "controlled-clarify-profile", "revision": "b" * 40, "manifest_digest": "a" * 64}
    capabilities = {"protocol": "builder-planning-context-v1", "complete": False, "selection_is_authorization": False,
                    "models": {"status": "verified_matches", "items": [profile]}}
    capabilities["context_digest"] = sources.digest(capabilities)
    context = {**{k: scope[k] for k in ("tenant_id", "user_id", "session_id", "agent_id", "version")},
               "protocol": "builder-planning-context-response-v1", "baseline_revision": 0,
               "baseline_digest": sources.digest(None), "capabilities": capabilities, "complete": False}
    bound = {"protocol": managed.INPUT, "phase": "planning", "session_id": sid, "turn_id": tid, "operator_role": "ADMIN",
             "bundle": bundle, "baseline": None, "context": context, "contract_digest": semantic.contract_digest(),
             "confirmation": None, "extract_protocol": semantic.PROTOCOL}
    wire = {"protocol": semantic.PROTOCOL, "operation": "create", "decision": "clarify", "question": "What persona should this assistant use?",
            "clarification_reason": "missing_field", "resource_ref": None, "edits": {}}
    decisions, callbacks = [], []

    async def decide():
        decisions.append("controlled-no-native")
        return {"model": "controlled-clarify-engineering", "choices": [{"finish_reason": "tool_calls", "message": {
            "tool_calls": [{"function": {"name": semantic.native_function()["name"], "arguments": json.dumps(wire)}}]}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 15}}

    adapter = SemanticBuilderHarness(decide=decide)
    monkeypatch.setitem(registry._REGISTRY, managed.HARNESS, adapter)

    def callback(request):
        packet = json.loads(request.content)
        verify_packet(request.headers[HEADER], packet, tenant=tenant, subject="human:alice", session_id=sid)
        assert packet["purpose"] == "semantic-current-source"
        assert packet["turn_id"] == tid and packet["session_id"] == sid and packet["operator_role"] == "ADMIN"
        callbacks.append(packet)
        value = {"protocol": "builder-semantic-source-response-v1", "purpose": "semantic-current-source", "direction": "response",
                 "request": packet, "bundle": bundle, "baseline": None, "context": context}
        return httpx.Response(200, json=value, headers={HEADER: sign_packet(value, tenant=tenant, subject="human:alice", session_id=sid)})

    monkeypatch.setattr(managed, "_transport", httpx.MockTransport(callback))

    async def run():
        agent = db.AgentVersion(**managed.canonical_fields(tenant, "planning", protocol=semantic.PROTOCOL), status="draft", rollout_percent=0, skills_lock=[])
        async with db.SessionLocal() as session:
            session.add(agent)
            await session.commit()
        messages = [{"role": "user", "content": sources.canonical(bound)}]
        rid = await runner.create_run(agent, "human:alice", "semantic-builder:" + sid, rollout="managed-builder:" + tid, initial_messages=messages)
        async with db.SessionLocal() as session:
            session.add(db.RunInput(run_id=rid, messages=messages, fingerprint=invariant.message_hash(messages)))
            await session.commit()
        streamed = [event async for event in runner.drive(rid, agent, "human:alice", messages, credential=credential, credential_subject="human:alice")]
        async with db.SessionLocal() as session:
            row = await session.get(db.Run, rid)
            events = list((await session.scalars(select(db.RunEventRow).where(db.RunEventRow.run_id == rid).order_by(db.RunEventRow.seq))).all())
            agents = list((await session.scalars(select(db.AgentVersion).where(db.AgentVersion.tenant_id == tenant))).all())
            runs = list((await session.scalars(select(db.Run).where(db.Run.tenant_id == tenant))).all())
        return rid, row.state, [(event.type, event.payload) for event in events], streamed, agents, runs

    rid, state, events, streamed, agents, runs = client.portal.call(run)
    assert state == "completed", (state, [(typ, p) for typ, p in events if typ == "run.error"], [type(e).__name__ for e in streamed])
    assert len(decisions) == 1 and len(callbacks) >= 2
    assert [p["tool"] for typ, p in events if typ == "tool.requested"] == ["discover_current_semantic_context", semantic.native_function()["name"]]
    observations = client.portal.call(managed.observations, rid)
    result = observations[-1]["result"]
    assert result["extraction"] == wire and result["protocol"] == semantic.PROTOCOL
    assert result["binding"]["decision"] == "clarify" and result["binding"]["candidate_preview"] is None
    assert result["binding"]["question"] == wire["question"] and result["authorizes_actions"] is False
    assert result["binding"]["saveable"] is result["binding"]["confirmable"] is False
    assert len(runs) == len(agents) == 1
    assert agents[0].agent_id != "engineering-target" and agents[0].version == "semantic-builder-v9-planning"
    assert not any("confirmation" in agent.version for agent in agents)
    assert credential not in json.dumps(events)
    assert adapter._credentials == {} and adapter._tasks == {} and rid not in managed.RAW
    record_property("native_calls", 0)
    record_property("actual_db_runner_broker_signed_source_clarify", True)
