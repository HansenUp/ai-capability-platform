"""Public confirmation races over real SQLite and production guard, no save/model.

Setup reuses a documented synthetic signed candidate producer; the mutations and
assertions below are independently authored. No private C scenario is imported.
"""
# Pytest injects imported fixture names as test parameters.
# ruff: noqa: F811

from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified
from test_builder_multiturn_confirm_v1 import candidate_example, owned, source_owned  # noqa: F401
from test_builder_multiturn_confirm_v1 import prepared as guard_setup  # noqa: F401

from ai_contract import builder_human_sources_v1 as sources
from console_api import builder_multiturn_candidate_v1 as candidate
from console_api import builder_multiturn_confirm_v1 as confirm
from console_api import db
from console_api.builder_contracts import payload_digest
from runtime.assemble.assembler import LOCAL_TOOLS
from runtime.quality import tool_evidence


def test_assistant_result_change_after_actual_resource_read_rejects_original_witness(c, guard_setup, monkeypatch):
    witness, invoke, _, state, _, _, _, _ = guard_setup
    sid, current = witness["scope"]["session_id"], witness["turn_id"]
    actual_resources = candidate.current_resources
    resource_reads = []

    async def read_then_change(*args, **kwargs):
        actual = await actual_resources(*args, **kwargs)
        resource_reads.append(True)
        async with db.SessionLocal() as s:
            prior = await s.scalar(
                select(db.BuilderConversationTurn).where(
                    db.BuilderConversationTurn.session_id == sid,
                    db.BuilderConversationTurn.id != current,
                )
            )
            original_digest = prior.input_digest
            value = deepcopy(prior.result)
            value["question"] = "Different original assistant question; never human authorization"
            prior.result = value
            flag_modified(prior, "result")
            await s.commit()
            assert prior.input_digest == original_digest
        return actual

    monkeypatch.setattr(candidate, "current_resources", read_then_change)
    with pytest.raises(HTTPException) as rejected:
        invoke()
    assert rejected.value.status_code == 409 and resource_reads == [True]
    assert c.portal.call(state)[0] == "pending" and c.portal.call(state)[3] == 0


def test_pending_action_replacement_rejects_both_revalidation_and_original_sql_cas(c, guard_setup):
    witness, invoke, _, state, _, _, original_aid, op = guard_setup
    guard = invoke()
    sid = witness["scope"]["session_id"]
    replacement = uuid4().hex

    async def swap_and_check():
        async with db.SessionLocal() as s:
            original = await s.get(db.BuilderActionRecord, original_aid)
            target = await s.get(db.BuilderSession, sid)
            new_payload = deepcopy(original.payload)
            new_payload["call"]["request_id"] = "independent-other-action"
            s.add(
                db.BuilderActionRecord(
                    id=replacement,
                    session_id=sid,
                    tenant_id=op.tenant,
                    user_id=op.user,
                    request_id="independent-other-action",
                    payload=new_payload,
                    payload_digest=payload_digest(new_payload),
                    state="pending",
                    expires_at=original.expires_at,
                )
            )
            target.pending_action_id = replacement
            await s.commit()
        async with db.SessionLocal() as s:
            return await s.scalar(select(confirm.cas_predicate(guard)))

    assert c.portal.call(swap_and_check) is False
    with pytest.raises(HTTPException) as rejected:
        invoke()
    assert rejected.value.status_code == 409
    assert c.portal.call(state)[1] == replacement and c.portal.call(state)[3] == 0


def test_current_runtime_descriptor_schema_change_on_second_read_cannot_reuse_first_catalog(c, guard_setup, monkeypatch):
    witness, invoke, _, state, _, _, _, op = guard_setup
    calls = []
    descriptor = {
        "protocol": "builder-current-runtime-tool-profile-v1",
        "tenant_id": op.tenant,
        "subject": "human:" + op.user,
        "profile_id": tool_evidence.POLICY,
        "rules": deepcopy(tool_evidence.RULES),
        "rules_digest": sources.digest(tool_evidence.RULES),
        "tools": [LOCAL_TOOLS["ticket.search"].model_dump(mode="json")],
        "quality_profile_available": True,
    }

    def response(request):
        assert request.method == "GET" and request.url.path == "/v1/builder/tool-profiles"
        calls.append(request.url.path)
        value = deepcopy(descriptor)
        if len(calls) == 2:
            value["tools"][0]["input_schema"]["properties"]["query"]["type"] = "integer"
        return httpx.Response(200, json=value)

    monkeypatch.setattr(candidate, "_transport", httpx.MockTransport(response))
    with pytest.raises(HTTPException) as rejected:
        invoke()
    assert rejected.value.status_code == 409 and len(calls) == 2
    assert witness["candidate"]["config"]["tools"] == ["ticket.search"]
    assert c.portal.call(state)[0] == "pending" and c.portal.call(state)[3] == 0
