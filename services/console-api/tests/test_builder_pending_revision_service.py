"""Actual Console transactions/CAS for unsaved proposal revisions; no model calls."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import update

from console_api import builder_pending_revisions as service
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import DraftPayload, payload_digest


def scenario(c):
    tenant = 'pending-' + uuid4().hex
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant}
    agent = 'pending-' + uuid4().hex[:12]
    reply = c.post('/builder/sessions', headers=h, json={'agent_id': agent, 'version': '1'})
    sid = reply.json()['session']['id']
    draft = {'system_prompt': '', 'model_alias': 'default-chat', 'harness': 'mock',
             'config': {'tools': [], 'opaque': {'constructor': 'retain'}, 'x_case': [False, 3]}}
    action = c.post(f'/builder/sessions/{sid}/proposals', headers=h, json={
        'request_id': 'original', 'expected_revision': 0, 'message': 'original', 'draft': draft}).json()['action']
    return h, sid, action, Operator(user='alice', tenant=tenant, role=Role.ADMIN), draft


async def prepare(sid, action, op):
    async with db.SessionLocal() as s:
        return await service.prepare_pending_revision(s, sid, op, action_id=action['id'],
            action_digest=action['payload_digest'], expected_revision=0)


def replacement(source):
    value = source.draft
    value['system_prompt'] = 'Only the explicitly supplied persona.'
    return DraftPayload.model_validate(value)


def view(c, h, sid):
    return c.get('/builder/sessions/' + sid, headers=h).json()


def test_prepare_is_deep_copy_primitive_basis_and_agent_revision_is_independent(c):
    h, sid, action, op, original = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    copy = source.draft
    copy['config']['opaque']['constructor'] = 'changed local copy'
    assert source.draft == original
    assert all(type(value) in (str, int) for value in source.metadata().values())
    assert 'pending_draft_json' not in source.metadata() and source.basis.expected_revision == 0
    assert source.basis.session_revision > source.basis.expected_revision
    with pytest.raises(ValidationError):
        source.basis.action_id = 'a' * 32
    assert view(c, h, sid)['actions'][0]['payload'] == action['payload']
    assert c.get('/agents', headers=h).json() == []


def test_replace_commits_old_cancelled_new_pending_only_with_caller_and_same_turn_replay(c):
    h, sid, action, op, original = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    async def run():
        async with db.SessionLocal() as s:
            # Emulates root's independent turn registration CAS increment.
            await s.execute(update(db.BuilderSession).where(db.BuilderSession.id == sid).values(
                revision=source.basis.session_revision + 1))
            await s.commit()
        args = dict(basis=source, expected_session_revision=source.basis.session_revision + 1,
                    request_id='conversation-one', message='literal persona change', draft=replacement(source))
        async with db.SessionLocal() as s:
            result = await service.replace_pending_revision(s, sid, op, **args)
            # A different connection sees the old complete state until commit.
            async with db.SessionLocal() as reader:
                old_session = await reader.get(db.BuilderSession, sid)
                old_action = await reader.get(db.BuilderActionRecord, action['id'])
                assert old_session.pending_action_id == action['id'] and old_action.state == 'pending'
            await s.commit()
        async with db.SessionLocal() as s:
            replay = await service.replace_pending_revision(s, sid, op, **args)
            assert replay['replayed'] is True and replay['action']['id'] == result['action']['id']
            await s.commit()
        return result
    result = c.portal.call(run)
    detail = view(c, h, sid)
    assert len(detail['actions']) == 2 and detail['baseline'] is None
    old, new = detail['actions']
    assert old['state'] == 'cancelled' and new['state'] == 'pending'
    assert old['payload_digest'] == action['payload_digest']
    assert old['result']['replaced_by_action_id'] == new['id']
    assert detail['session']['pending_action_id'] == new['id']
    assert new['payload']['call']['expected_revision'] == 0
    assert new['payload']['revision_basis']['action_id'] == old['id']
    assert new['payload_digest'] == payload_digest(new['payload'])
    assert new['payload']['call']['arguments']['config'] == original['config']
    assert result['replayed'] is False and c.get('/agents', headers=h).json() == []


@pytest.mark.parametrize('when', ['before-new', 'after-new'])
def test_rollback_after_internal_clear_or_new_flush_keeps_original_pending(c, monkeypatch, when):
    h, sid, action, op, _ = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    original_create = sessions.create_proposal
    async def fail(*args, **kwargs):
        if when == 'after-new':
            await original_create(*args, **kwargs)
        raise RuntimeError('injected transactional failure')
    monkeypatch.setattr(sessions, 'create_proposal', fail)
    async def run():
        async with db.SessionLocal() as s:
            with pytest.raises(RuntimeError):
                await service.replace_pending_revision(s, sid, op, basis=source,
                    expected_session_revision=source.basis.session_revision, request_id='failed-revision',
                    message='only explicit persona', draft=replacement(source))
            await s.rollback()
    c.portal.call(run)
    detail = view(c, h, sid)
    assert len(detail['actions']) == 1 and detail['actions'][0]['state'] == 'pending'
    assert detail['actions'][0]['payload'] == action['payload']
    assert detail['session']['pending_action_id'] == action['id']


@pytest.mark.parametrize('mutation', ['expired', 'session-revision', 'payload', 'agent-created'])
def test_changed_or_expired_source_never_replaces_pending(c, mutation):
    h, sid, action, op, original = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    async def mutate():
        async with db.SessionLocal() as s:
            if mutation == 'expired':
                await s.execute(update(db.BuilderActionRecord).where(db.BuilderActionRecord.id == action['id']).values(
                    expires_at=sessions.now() - timedelta(seconds=1)))
            elif mutation == 'session-revision':
                await s.execute(update(db.BuilderSession).where(db.BuilderSession.id == sid).values(
                    revision=source.basis.session_revision + 1))
            elif mutation == 'payload':
                changed = deepcopy(action['payload'])
                changed['call']['arguments']['system_prompt'] = 'changed outside frozen source'
                await s.execute(update(db.BuilderActionRecord).where(db.BuilderActionRecord.id == action['id']).values(
                    payload=changed, payload_digest=payload_digest(changed)))
            await s.commit()
    if mutation == 'agent-created':
        created = c.post('/agents', headers=h, json={'agent_id': source.basis.agent_id, 'version': '1',
            'expected_revision': 0, **original})
        assert created.status_code in (200, 201), created.text
    else:
        c.portal.call(mutate)
    async def run():
        async with db.SessionLocal() as s:
            with pytest.raises(HTTPException) as exc:
                await service.replace_pending_revision(s, sid, op, basis=source,
                    expected_session_revision=source.basis.session_revision, request_id='stale',
                    message='literal persona', draft=replacement(source))
            assert exc.value.status_code == 409
            await s.rollback()
    c.portal.call(run)
    detail = view(c, h, sid)
    assert len(detail['actions']) == 1 and detail['actions'][0]['state'] == 'pending'
    assert detail['session']['pending_action_id'] == action['id']


@pytest.mark.parametrize('different', ['human', 'tenant', 'session', 'action-digest'])
def test_another_scope_or_wrong_digest_cannot_read_pending_draft(c, different):
    _, sid, action, op, _ = scenario(c)
    if different == 'human':
        op = Operator(user='bob', tenant=op.tenant, role=Role.ADMIN)
    elif different == 'tenant':
        op = Operator(user='alice', tenant='other-' + op.tenant, role=Role.ADMIN)
    elif different == 'session':
        sid = 'f' * 32
    else:
        action = {**action, 'payload_digest': 'f' * 64}
    with pytest.raises(HTTPException) as exc:
        c.portal.call(prepare, sid, action, op)
    assert exc.value.status_code in (404, 409)


def test_concurrent_replacements_have_exactly_one_winner(c):
    h, sid, action, op, _ = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    async def writer(request_id):
        async with db.SessionLocal() as s:
            try:
                result = await service.replace_pending_revision(s, sid, op, basis=source,
                    expected_session_revision=source.basis.session_revision, request_id=request_id,
                    message='same human request', draft=replacement(source))
                await s.commit()
                return result['action']['id']
            except HTTPException as exc:
                await s.rollback()
                assert exc.status_code == 409
                return None
    async def run():
        return await asyncio.gather(writer('winner-a'), writer('winner-b'))
    results = c.portal.call(run)
    assert sum(value is not None for value in results) == 1
    detail = view(c, h, sid)
    assert len(detail['actions']) == 2 and sum(a['state'] == 'pending' for a in detail['actions']) == 1


def test_reused_turn_request_cannot_bind_a_different_edit(c):
    h, sid, action, op, _ = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    async def run():
        async with db.SessionLocal() as s:
            await service.replace_pending_revision(s, sid, op, basis=source,
                expected_session_revision=source.basis.session_revision, request_id='one-turn',
                message='original edit', draft=replacement(source))
            await s.commit()
        async with db.SessionLocal() as s:
            with pytest.raises(HTTPException) as exc:
                await service.replace_pending_revision(s, sid, op, basis=source,
                    expected_session_revision=source.basis.session_revision, request_id='one-turn',
                    message='different edit', draft=replacement(source))
            assert exc.value.status_code == 409
            await s.rollback()
    c.portal.call(run)
    assert len(view(c, h, sid)['actions']) == 2


def test_frozen_metadata_alone_cannot_claim_another_agent_baseline(c):
    h, sid, action, op, _ = scenario(c)
    source = c.portal.call(prepare, sid, action, op)
    forged = source.basis.model_copy(update={'agent_baseline_digest': 'f' * 64})
    async def run():
        async with db.SessionLocal() as s:
            with pytest.raises(HTTPException) as exc:
                await service.replace_pending_revision(s, sid, op, basis=forged,
                    expected_session_revision=source.basis.session_revision, request_id='forged-basis',
                    message='edit', draft=replacement(source))
            assert exc.value.status_code == 409
            await s.rollback()
    c.portal.call(run)
    assert view(c, h, sid)['session']['pending_action_id'] == action['id']
