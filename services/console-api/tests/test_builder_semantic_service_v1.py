"""Actual Console SQLite and HTTP; controlled remote/catalog, no native model."""
import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from starlette.requests import Request

from ai_contract import builder_human_sources_v1 as sources
from ai_contract import builder_semantic_extract_v3 as semantic
from console_api import builder_semantic_service_v1 as service
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


@pytest.fixture
def setup(c, monkeypatch):
    if not any(getattr(route, "path", "") == "/builder/semantic/sessions/{sid}/turns" for route in c.app.routes):
        c.app.include_router(service.router)
    monkeypatch.setattr(service.versions, "NEW_PROTOCOL", semantic.PROTOCOL)
    h = {"X-Console-User": "alice", "X-Console-Role": "ADMIN", "X-Console-Tenant": "semantic-" + uuid4().hex,
         "X-AI-User-Token": "synthetic-user-token"}
    op = Operator("alice", h["X-Console-Tenant"], Role.ADMIN)
    sid = c.post("/builder/sessions", headers=h, json={"agent_id": "semantic-target", "version": "1"}).json()["session"]["id"]
    identity_calls = []
    async def identity(token, operator):
        assert token == h["X-AI-User-Token"] and operator == op
        identity_calls.append(1)
    monkeypatch.setattr(service, "_identity", identity)
    profile = {"profile_id": "local-standalone-generation-v1", "model_alias": "local-qwen", "harness": "mock",
        "config": {"data_class": "public", "tools": [], "local_generation": {
            "policy": "locked-local-chat-v1", "model_digest": "b" * 64}},
        "model_id": "locked-local-model", "revision": "c" * 40, "manifest_digest": "b" * 64}
    async def context(session, request, operator):
        async with db.SessionLocal() as s:
            row = await sessions.owned_session(s, session, operator)
            baseline = await sessions.target_baseline(s, operator, row.agent_id, row.version)
        caps = {"protocol": "builder-planning-context-v1", "complete": False, "selection_is_authorization": False,
                "models": {"status": "verified_matches", "items": [deepcopy(profile)]}}
        caps["context_digest"] = payload_digest(caps)
        return {"protocol": "builder-planning-context-response-v1", "session_id": session,
                "tenant_id": operator.tenant, "user_id": operator.user, "agent_id": row.agent_id, "version": row.version,
                "baseline_revision": baseline["revision"] if baseline else 0, "baseline_digest": payload_digest(baseline),
                "capabilities": caps, "complete": False}
    monkeypatch.setattr(service, "current_context", context)
    calls = []
    def remote(request):
        calls.append(1)
        request_body = json.loads(request.content)
        selected = service.versions.get(request_body["protocol"])
        bundle = request_body["bundle"]
        text = bundle["turns"][-1]["message"]
        tid = bundle["current_turn_id"]
        raw = text[text.index("{"):]
        fields = []
        for field, quote, value, kind, pointer in [
            ("system_prompt", "保持原文", "保持原文", "literal", None),
            ("model_alias", "local-qwen", "local-qwen", "literal", None),
            ("harness", "mock", "mock", "literal", None),
            ("config", raw, json.loads(raw), "json", ""),
        ]:
            fields.append(dict(field=field, kind=kind, turn_id=tid, quote=quote, pointer=pointer,
                               value=value, role_scope="configuration_value", context_quote=text))
        if selected.PROTOCOL == service.versions.V4:
            compact = []
            for field in fields:
                selector = {"kind": field["kind"], "quote": field["quote"]}
                if field["kind"] == "json":
                    selector["pointer"] = field["pointer"]
                compact.append({"field": field["field"], "turn_id": tid, "selector": selector,
                                "role_scope": "configuration_value", "context_start_quote": "人设"})
            fields = compact
        wire = {"protocol": selected.PROTOCOL, "decision": "extract", "question": None, "clarification_reason": None, "fields": fields}
        raw_response = {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [{"function": {
            "name": selected.native_function()["name"], "arguments": json.dumps(wire, ensure_ascii=False)}}]}}]}
        return httpx.Response(200, json={"protocol": selected.PROTOCOL, "outcome": "completed",
            "source_bundle_digest": sources.digest(bundle), "semantic_contract_digest": selected.contract_digest(),
            "raw_response": raw_response, "extraction": wire, "binding": selected.bind_untrusted_extraction(bundle, wire),
            "creates_run": False, "authorizes_actions": False})
    monkeypatch.setattr(service, "_transport", httpx.MockTransport(remote))
    return c, h, sid, op, profile, calls, identity_calls


def plan(setup, config=None):
    c, h, sid, *_ = setup
    message = "人设保持原文。模型local-qwen，适配mock。完整配置" + json.dumps(config if config is not None else {"x_public": {"a": False}})
    response = c.post(f"/builder/semantic/sessions/{sid}/turns", headers=h,
                      json={"request_id": "original", "message": message, "expected_revision": 0})
    assert response.status_code == 200, response.text
    return response.json()["turn"]


def intent(setup, turn, **changes):
    c, h, sid, *_ = setup
    preview = turn["semantic_preview"]
    return c.post(f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/intent-confirm", headers=h,
        json={"request_id": "human-intent", "preview_digest": preview["preview_digest"],
              "candidate_digest": preview["candidate_digest"], "template_profile_digest": preview["template_profile_digest"], **changes})


def test_actual_plan_preview_human_intent_persisted_no_save(setup):
    c, h, sid, op, profile, calls, identity_calls = setup
    turn = plan(setup)
    preview = turn["semantic_preview"]
    assert turn["state"] == "planning" and preview["human_intent_confirmed"] is False
    assert preview["raw_candidate"]["config"] == {"x_public": {"a": False}}
    assert len(preview["template_additions"]) == 3
    assert preview["candidate"]["config"]["x_public"] == {"a": False}
    assert c.get("/agents", headers=h).json() == []
    response = intent(setup, turn)
    assert response.status_code == 200, response.text
    action = response.json()["action"]
    assert action["state"] == "pending"
    assert action["payload"][service.WITNESS_KEY]["human_intent_confirmed"] is True
    assert c.get("/agents", headers=h).json() == []
    assert len(calls) == 1 and len(identity_calls) >= 4
    history = c.get(f"/builder/semantic/sessions/{sid}/turns", headers=h).json()
    assert history["turns"][0]["state"] == "completed"
    replay = intent(setup, turn)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert replay.json()["action"]["id"] == action["id"]


@pytest.mark.parametrize("key", ["preview_digest", "candidate_digest", "template_profile_digest"])
def test_exact_human_confirm_digests_required(setup, key):
    turn = plan(setup)
    response = intent(setup, turn, **{key: "d" * 64})
    assert response.status_code == 409


def test_template_conflict_clarifies_without_overwrite(setup):
    turn = plan(setup, {"tools": ["ticket.search"], "x_public": {"a": False}})
    assert turn["state"] == "completed"
    assert turn["result"]["decision"] == "clarify"
    assert turn["semantic_preview"]["candidate"] is None
    assert turn["semantic_preview"]["raw_candidate"]["config"]["tools"] == ["ticket.search"]


def test_actual_guard_and_typed_cas_refuse_source_change(setup):
    c, h, sid, op, *_ = setup
    turn = plan(setup)
    response = intent(setup, turn)
    assert response.status_code == 200, response.text
    aid = response.json()["action"]["id"]
    request = Request({"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-user-token")]})
    async def verify():
        guard = await service.validate_confirmation(sid, aid, request, op)
        async with db.SessionLocal() as s:
            assert await s.scalar(select(service.cas_predicate(guard))) is True
            await s.execute(update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id == turn["id"]).values(
                input_digest="e" * 64))
            await s.commit()
        async with db.SessionLocal() as s:
            assert await s.scalar(select(service.cas_predicate(guard))) is False
        with pytest.raises(HTTPException):
            await service.validate_confirmation(sid, aid, request, op)
    c.portal.call(verify)


def test_deleted_witness_cannot_downgrade_legacy_guard(setup):
    c, h, sid, op, *_ = setup
    turn = plan(setup)
    aid = intent(setup, turn).json()["action"]["id"]
    async def change_and_check():
        async with db.SessionLocal() as s:
            action = await s.get(db.BuilderActionRecord, aid)
            payload = deepcopy(action.payload)
            del payload[service.WITNESS_KEY]
            action.payload = payload
            action.payload_digest = payload_digest(payload)
            await s.commit()
        async with db.SessionLocal() as s:
            with pytest.raises(HTTPException):
                await service.requires_guard(s, sid, aid, op)
    c.portal.call(change_and_check)


def test_preview_cancel_keeps_original_then_new_turn_allowed(setup):
    c, h, sid, *_ = setup
    turn = plan(setup)
    response = c.post(f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/cancel", headers=h,
                      json={"input_digest": turn["input_digest"]})
    assert response.status_code == 200, response.text
    cancelled = response.json()["turn"]
    assert cancelled["input"] == turn["input"] and cancelled["state"] == "cancelled"
    assert cancelled["result"]["logical_only"] is True and cancelled["result"]["physical_stop_verified"] is False


def test_unknown_result_no_model_retry_and_explicit_cancel(setup, monkeypatch):
    c, h, sid, *_ = setup
    def timeout(request):
        raise httpx.ReadTimeout("synthetic timeout", request=request)
    monkeypatch.setattr(service, "_transport", httpx.MockTransport(timeout))
    message = "人设保持原文，模型local-qwen适配mock配置{}"
    body = {"request_id": "lost", "message": message, "expected_revision": 0}
    response = c.post(f"/builder/semantic/sessions/{sid}/turns", headers=h, json=body)
    assert response.status_code == 503
    history = c.get(f"/builder/semantic/sessions/{sid}/turns", headers=h).json()
    turn = history["turns"][0]
    assert turn["state"] == "unknown"
    replay = c.post(f"/builder/semantic/sessions/{sid}/turns", headers=h, json=body)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    cancelled = c.post(f"/builder/semantic/sessions/{sid}/turns/{turn['id']}/cancel", headers=h,
                       json={"input_digest": turn["input_digest"]})
    assert cancelled.status_code == 200
    assert cancelled.json()["turn"]["result"]["previous_result"] == turn["result"]



def test_guard_refuses_revoked_human_token(setup, monkeypatch):
    c, h, sid, op, *_ = setup
    turn = plan(setup)
    aid = intent(setup, turn).json()["action"]["id"]
    async def revoked(token, operator):
        raise HTTPException(403, "synthetic revoked")
    monkeypatch.setattr(service, "_identity", revoked)
    request = Request({"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-user-token")]})
    async def check():
        with pytest.raises(HTTPException) as caught:
            await service.validate_confirmation(sid, aid, request, op)
        assert caught.value.status_code == 403
        async with db.SessionLocal() as s:
            action = await s.get(db.BuilderActionRecord, aid)
            assert action.state == "pending" and action.result is None
    c.portal.call(check)


def test_after_claim_guard_checks_exact_transaction_state(setup):
    c, h, sid, op, *_ = setup
    turn = plan(setup)
    aid = intent(setup, turn).json()["action"]["id"]
    request = Request({"type": "http", "headers": [(b"x-ai-user-token", b"synthetic-user-token")]})
    async def check():
        guard = await service.validate_confirmation(sid, aid, request, op)
        async with db.SessionLocal() as s:
            assert await s.scalar(select(service.cas_predicate(guard, after_claim=True))) is False
            target = await s.get(db.BuilderSession, sid)
            target.revision += 1
            action = await s.get(db.BuilderActionRecord, aid)
            action.state = "executing"
            await s.flush()
            assert await s.scalar(select(service.cas_predicate(guard, after_claim=True))) is True
            action.payload = {**deepcopy(action.payload), "typed_source_changed": True}
            await s.flush()
            assert await s.scalar(select(service.cas_predicate(guard, after_claim=True))) is False
            await s.rollback()
    c.portal.call(check)


def test_failed_provider_raw_response_retained_for_readonly_recovery(setup, monkeypatch):
    c, h, sid, *_ = setup
    raw = {"choices": [{"finish_reason": "length", "message": {"content": "original incomplete"}}]}
    def handler(request):
        return httpx.Response(200, json={"protocol": semantic.PROTOCOL, "outcome": "failed", "creates_run": False,
            "authorizes_actions": False, "raw_response": raw, "extraction": None, "binding": None,
            "code": "EXTERNAL_VALIDATION_CHAT_INCOMPLETE"})
    monkeypatch.setattr(service, "_transport", httpx.MockTransport(handler))
    response = c.post(f"/builder/semantic/sessions/{sid}/turns", headers=h,
        json={"request_id": "incomplete", "message": "original human message", "expected_revision": 0})
    assert response.status_code == 503
    history = c.get(f"/builder/semantic/sessions/{sid}/turns", headers=h).json()
    assert history["turns"][0]["result"]["provider_result"]["raw_response"] == raw
    assert history["turns"][0]["input"]["message"] == "original human message"



def test_human_actual_shared_save_uses_semantic_guard_and_receipt_once(setup):
    c, h, sid, *_ = setup
    turn = plan(setup)
    response = intent(setup, turn)
    assert response.status_code == 200, response.text
    action = response.json()["action"]
    saved = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                   json={"payload_digest": action["payload_digest"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["action"]["result"]["revision"] == 1
    assert saved.json()["action"]["result"]["config"]["x_public"] == {"a": False}
    repeated = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                      json={"payload_digest": action["payload_digest"]})
    assert repeated.status_code == 200 and repeated.json()["replayed"] is True
    assert len(c.get("/agents", headers=h).json()) == 1


def test_deleted_witness_actual_save_refused_without_draft(setup):
    c, h, sid, *_ = setup
    turn = plan(setup)
    action = intent(setup, turn).json()["action"]
    async def tamper():
        async with db.SessionLocal() as s:
            row = await s.get(db.BuilderActionRecord, action["id"])
            value = deepcopy(row.payload)
            del value[service.WITNESS_KEY]
            row.payload = value
            row.payload_digest = payload_digest(value)
            await s.commit()
            return row.payload_digest
    changed_digest = c.portal.call(tamper)
    saved = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                   json={"payload_digest": changed_digest})
    assert saved.status_code == 409, saved.text
    assert c.get("/agents", headers=h).json() == []



@pytest.mark.parametrize("key", ["synthetic_rag", "retrieval_config", "knowledge", "retrieval", "draft_tools",
                                "quality_tools", "draft_lifecycle", "quality_governed"])
def test_other_execution_or_quality_profile_never_merged_into_local_template(setup, key):
    raw_config = {key: {}, "x_public": {"a": False}}
    turn = plan(setup, raw_config)
    preview = turn["semantic_preview"]
    assert turn["state"] == "completed" and turn["result"]["decision"] == "clarify"
    assert preview["candidate"] is None
    assert preview["raw_candidate"]["config"] == raw_config
    assert preview["resource_preview"]["clarification_reason"] == "selected_local_profile_incompatible_configuration"



def test_v3_pending_witness_does_not_follow_new_v4_default(setup, monkeypatch):
    c, h, sid, *_ = setup
    turn = plan(setup)
    action = intent(setup, turn).json()["action"]
    assert "extract_protocol" not in action["payload"][service.WITNESS_KEY]
    monkeypatch.setattr(service.versions, "NEW_PROTOCOL", service.versions.V4)
    saved = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                   json={"payload_digest": action["payload_digest"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["action"]["result"]["revision"] == 1
    assert saved.json()["action"]["payload"][service.WITNESS_KEY]["preview"]["extraction"]["protocol"] == semantic.PROTOCOL


def test_compact_v4_actual_consumer_intent_witness_and_shared_save(setup, monkeypatch):
    c, h, sid, *_ = setup
    monkeypatch.setattr(service.versions, "NEW_PROTOCOL", service.versions.V4)
    turn = plan(setup)
    preview = turn["semantic_preview"]
    assert turn["input"]["semantic_extract_protocol"] == service.versions.V4
    assert preview["extract_protocol"] == service.versions.V4
    assert preview["raw_candidate"]["config"] == {"x_public": {"a": False}}
    assert all("value" not in field and "context_quote" not in field for field in preview["extraction"]["fields"])
    action = intent(setup, turn).json()["action"]
    witness = action["payload"][service.WITNESS_KEY]
    assert witness["extract_protocol"] == service.versions.V4
    assert witness["semantic_contract_digest"] == service.versions.get(service.versions.V4).contract_digest()
    monkeypatch.setattr(service.versions, "NEW_PROTOCOL", semantic.PROTOCOL)
    saved = c.post(f"/builder/sessions/{sid}/actions/{action['id']}/confirm", headers=h,
                   json={"payload_digest": action["payload_digest"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["action"]["result"]["config"]["x_public"] == {"a": False}


def test_version_registry_legacy_only_v3_and_new_contract_digest_required():
    assert service.versions.of_turn({}).PROTOCOL == semantic.PROTOCOL
    with pytest.raises(ValueError):
        service.versions.of_turn({"semantic_extract_protocol": "unknown"})
    with pytest.raises(ValueError):
        service.versions.of_turn({"semantic_extract_protocol": semantic.PROTOCOL,
                                  "semantic_extract_contract_digest": "d" * 64})



def test_changed_stored_version_or_missing_v4_digest_is_explicit_conflict():
    for value in ({"semantic_extract_protocol": service.versions.V4},
                  {"semantic_extract_protocol": "unknown"}):
        with pytest.raises(HTTPException) as caught:
            service._turn_version(value)
        assert caught.value.status_code == 409
        assert caught.value.detail["code"] == "BUILDER_SEMANTIC_VERSION_CHANGED"
