"""Actual private interactions bind consented answers to each fresh pending Run."""
from __future__ import annotations

import asyncio
import copy
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from test_r2_draft_lifecycle import owner  # noqa: F401

from runtime import draft_execution
from runtime.api import workbench
from runtime.execution import draft_lifecycle
from runtime.loop import runner, user_input
from runtime.quality import common
from runtime.quality import interactive_evidence as evidence
from runtime.run.invariant import message_hash
from runtime.state import db
from runtime.state.eventlog import EventLog
from runtime.worker import lease


@pytest.fixture
def context(owner, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RUNTIME_GOVERNED_QUALITY", "1")
    return owner


async def pending(actor):
    snapshot = {"agent_id": "interactive-quality-" + uuid4().hex[:12], "version": "1", "harness": "mock",
                "model_alias": "mock", "system_prompt": "Only public synthetic answers",
                "config": {"tools": [], "user_input": True, "draft_lifecycle": {"policy": draft_lifecycle.POLICY},
                           "quality_governed": {"policy": evidence.POLICY}}}
    text = '!tool request_user_input {"prompt":"选择合成颜色","schema":{"type":"string","enum":["蓝色","绿色"]}}'
    row = db.DebugAttempt(attempt_id=str(uuid4()), debug_id="debug_" + uuid4().hex[:24],
                          scope_id=workbench.user_scope(actor), tenant_id=actor.tenant_id, subject=actor.subject,
                          source_agent=snapshot["agent_id"], source_version="1", snapshot=snapshot,
                          snapshot_digest=common.digest({k: snapshot[k] for k in ("system_prompt", "model_alias", "harness", "config")}),
                          input_text=text, fingerprint="f" * 64, status="COMMITTED", revision=3,
                          acknowledged=True, execution_started_at=datetime.now(UTC))
    agent = draft_execution.agent_from_attempt(row)
    messages = [{"role": "user", "content": text}]
    async with db.SessionLocal() as session:
        run_id = await runner.persist_run(session, agent, actor.subject, None,
                                          rollout="isolated-draft:" + row.attempt_id, initial_messages=messages, durable=False)
        session.add(db.RunInput(run_id=run_id, messages=messages, fingerprint=message_hash(messages)))
        row.result = {"protocol": draft_execution.PROTOCOL, "execution_mode": "local_real", "formal_run": False,
                      "external_effect": False, "run_id": run_id, "snapshot_digest": row.snapshot_digest}
        session.add(row)
        await session.commit()
    async for _ in runner.drive(run_id, agent, actor.subject, messages, credential=actor.token, credential_subject=actor.subject):
        pass
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        assert run.state == "input-required"
        events = await EventLog(session).list(run_id)
    return agent, text, run_id, events


async def finish(actor, agent, text, run_id, call_id, answer):
    await user_input.provide_input(run_id, actor.subject, "answer", call_id=call_id, value=answer, user_token=actor.token)
    async with lease.hold(run_id) as held:
        assert held is not None
        async for _ in runner.drive(run_id, agent, actor.subject, [{"role": "user", "content": text}],
                                     credential=actor.token, credential_subject=actor.subject):
            pass
    async with db.SessionLocal() as session:
        run = await session.get(db.Run, run_id)
        assert run.state == "completed"
        return await EventLog(session).list(run_id)


async def completed(actor):
    agent, text, run_id, events = await pending(actor)
    asked = next(e for e in events if e.type == "input.requested")
    events = await finish(actor, agent, text, run_id, asked.payload["call_id"], "蓝色")
    metadata = evidence.validate_run(agent, text, events)
    assert metadata is not None
    return agent, text, run_id, events, metadata


def test_actual_private_source_and_fresh_pending_answer_replay(context):
    async def run():
        agent, text, source_id, _, metadata = await completed(context)
        fresh, fresh_text, child_id, pending_events = await pending(context)
        # A new independently reserved private Run must ask the same frozen question.
        call_id, answer = evidence.replay_answer({"input": text, "interactive_evidence": metadata}, pending_events)
        assert answer == "蓝色" and call_id != metadata["call_id"] and child_id != source_id
        child_events = await finish(context, fresh, fresh_text, child_id, call_id, answer)
        child_metadata = evidence.validate_run(fresh, fresh_text, child_events)
        assert evidence.stable(child_metadata) == evidence.stable(metadata)
        assert len([e for e in child_events if e.type == "input.provided"]) == 1
        with pytest.raises(HTTPException):
            evidence.replay_answer({"input": text, "interactive_evidence": metadata}, child_events)
        async with db.SessionLocal() as session:
            assert not (await session.scalars(select(db.AgentVersion).where(db.AgentVersion.tenant_id == context.tenant_id))).all()
        assert user_input.TOOL.data_class == "internal"  # default descriptor is unchanged
    asyncio.run(run())


@pytest.mark.parametrize("mutation", [
    "internal", "taint", "schema", "answer", "provided_call", "order", "extra_input", "unknown", "artifact", "write",
])
def test_actual_completed_trace_mutations_rejected(context, mutation):
    async def run():
        agent, text, _, events, _ = await completed(context)
        rows = [SimpleNamespace(seq=e.seq, type=e.type, payload=copy.deepcopy(e.payload)) for e in events]
        asked = next(e for e in rows if e.type == "input.requested")
        result = next(e for e in rows if e.type == "tool.result")
        if mutation == "internal":
            result.payload["data_class"] = "internal"
        elif mutation == "taint":
            result.payload["taint"] = ["internal"]
        elif mutation == "schema":
            asked.payload["schema"] = {"type": "number"}
        elif mutation == "answer":
            result.payload["output"] = "redacted secret password"
        elif mutation == "provided_call":
            next(e for e in rows if e.type == "input.provided").payload["call_id"] = "other"
        elif mutation == "order":
            result.seq = asked.seq
        elif mutation == "extra_input":
            rows.append(SimpleNamespace(seq=len(rows)+1, type="input.requested", payload={"kind": "credential"}))
        elif mutation == "unknown":
            rows.append(SimpleNamespace(seq=len(rows)+1, type="run.error", payload={"code": "UNKNOWN_TOOL_RESULT"}))
        elif mutation == "artifact":
            result.payload["output_ref"] = "artifact://synthetic"
        else:
            next(e for e in rows if e.type == "tool.requested").payload["tool"] = "ticket.close_batch"
        with pytest.raises(HTTPException):
            evidence.validate_run(agent, text, rows)
    asyncio.run(run())


def test_pending_mismatch_and_tampered_frozen_answer_never_supply_input(context):
    async def run():
        _, text, _, _, metadata = await completed(context)
        _, _, _, events = await pending(context)
        case = {"input": text, "interactive_evidence": metadata}
        altered = copy.deepcopy(metadata)
        altered["answer"] = "绿色"
        with pytest.raises(HTTPException):
            evidence.replay_answer({"input": text, "interactive_evidence": altered}, events)
        asked = next(e for e in events if e.type == "input.requested")
        asked.payload = dict(asked.payload) | {"prompt": "different consent"}
        with pytest.raises(HTTPException):
            evidence.replay_answer(case, events)
    asyncio.run(run())


@pytest.mark.parametrize("answer", ["password", "x" * 4097, float("nan"), [[[[[[[[["deep"]]]]]]]]]])
def test_answer_requires_unchanged_public_bounded_json(answer):
    with pytest.raises(HTTPException):
        evidence._public(answer)


@pytest.mark.parametrize("mutation", [None, "capture", "source_event", "owner_acl"])
def test_original_source_recheck_and_current_owner_grant(context, monkeypatch, mutation):
    monkeypatch.setenv("RUNTIME_AGENT_ACCESS", "1")

    async def run():
        from runtime.api.agent_access import AgentAccess
        from runtime.api.quality_capture import QualityCapture
        from runtime.loop.toolbroker import hmac_json

        agent, text, run_id, events, metadata = await completed(context)
        source_digest = hmac_json({"protocol": "quality-capture-source-v1", "run_id": run_id,
                                   "input": [{"role": "user", "content": text}],
                                   "events": [{"seq": e.seq, "type": e.type, "payload": e.payload} for e in events]})
        final = next(e.payload["text"] for e in reversed(events) if e.type == "model.response")
        case = {"capture_id": str(uuid4()), "capture_digest": "a" * 64, "source_digest": source_digest,
                "input": text, "expected_output": final, "interactive_evidence": metadata}
        async with db.SessionLocal() as session:
            session.add(QualityCapture(capture_id=case["capture_id"], tenant_id=context.tenant_id, subject=context.subject,
                                       agent_id=agent.agent_id, source_run_id=run_id,
                                       source_binding=common.source_binding(agent) | {"interactive_evidence": metadata},
                                       source_digest=source_digest, preview_digest=case["capture_digest"],
                                       redaction_policy_version="public-text-pii-v1", fields=["input", "output"],
                                       input=text, expected_output=final, request_id=str(uuid4()), request_digest="b" * 64))
            await session.commit()
            await evidence.recheck_case(session, agent, context, case, context.tenant_id, context.subject)
            await evidence.recheck_case(session, agent, None, case, context.tenant_id, context.subject)
            agent.revision += 1  # release bookkeeping does not change execution content
            assert evidence.validate_run(agent, text, events) == metadata
            if mutation == "capture":
                saved = await session.get(QualityCapture, case["capture_id"])
                saved.expected_output = "changed"
            elif mutation == "source_event":
                saved = await session.get(db.RunEventRow, (run_id, metadata["result_seq"]))
                saved.payload = dict(saved.payload) | {"data_class": "internal"}
            elif mutation == "owner_acl":
                session.add(AgentAccess(tenant_id=context.tenant_id, agent_id=agent.agent_id,
                                        groups=["not-inferred"], roles=[], allowlist=["human:other"]))
            await session.commit()
            if mutation:
                with pytest.raises(HTTPException):
                    await evidence.recheck_case(session, agent, None, case, context.tenant_id, context.subject)
    asyncio.run(run())
