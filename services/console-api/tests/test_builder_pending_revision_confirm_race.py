"""Real second-connection registration after confirm's empty active-turn read."""
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import Update

from console_api import builder_sessions as sessions
from console_api import db
from console_api.builder_contracts import payload_digest


def test_confirmation_that_read_before_planning_registration_cannot_save_after_it(c, monkeypatch):
    tenant = 'confirm-race-' + uuid4().hex
    headers = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': tenant}
    agent = 'confirm-race-' + uuid4().hex[:10]
    created = c.post('/builder/sessions', headers=headers, json={'agent_id': agent, 'version': '1'})
    sid = created.json()['session']['id']
    proposed = c.post(f'/builder/sessions/{sid}/proposals', headers=headers, json={
        'request_id': 'old-proposal', 'expected_revision': 0, 'message': 'initial',
        'draft': {'system_prompt': 'old pending', 'model_alias': 'default-chat', 'harness': None, 'config': {}}})
    action = proposed.json()['action']
    old_revision = proposed.json()['session']['revision']
    execute, scalar = AsyncSession.execute, AsyncSession.scalar
    observed = {'empty_active_read': False, 'registered': False, 'second_connection': False}
    saved = []
    async def forbidden_save(*args, **kwargs):
        saved.append(True)
        raise AssertionError('stale confirmation must fail before any Agent save')
    async def read(self, statement, *args, **kwargs):
        result = await scalar(self, statement, *args, **kwargs)
        selected = getattr(statement, 'selected_columns', ())
        if not observed['registered'] and any(getattr(getattr(col, 'table', None), 'name', None)
                                               == db.BuilderConversationTurn.__tablename__ for col in selected):
            assert result is None
            observed['empty_active_read'] = True
        return result
    async def raced(self, statement, *args, **kwargs):
        if (isinstance(statement, Update) and statement.table.name == db.BuilderSession.__tablename__
                and not observed['registered']):
            assert observed['empty_active_read'], 'race must occur after original empty active query'
            observed['registered'] = True
            first_connection = await self.connection()
            async with db.SessionLocal() as second:
                second_connection = await second.connection()
                assert (first_connection.sync_connection.connection.driver_connection
                        is not second_connection.sync_connection.connection.driver_connection)
                observed['second_connection'] = True
                claim = await second.execute(update(db.BuilderSession).where(
                    db.BuilderSession.id == sid, db.BuilderSession.revision == old_revision,
                    db.BuilderSession.pending_action_id == action['id']).values(revision=old_revision + 1))
                assert claim.rowcount == 1
                intent = {'request_id': 'registered-revision', 'message': 'explicit pending edit', 'expected_revision': 0}
                stamp = sessions.now()
                second.add(db.BuilderConversationTurn(id=uuid4().hex, session_id=sid, tenant_id=tenant,
                    user_id='alice', request_id='registered-revision', input=intent,
                    input_digest=payload_digest(intent), state='planning', result=None,
                    created_at=stamp, updated_at=stamp))
                await second.commit()
        return await execute(self, statement, *args, **kwargs)
    monkeypatch.setattr(AsyncSession, 'scalar', read)
    monkeypatch.setattr(AsyncSession, 'execute', raced)
    monkeypatch.setattr(sessions, 'save_draft', forbidden_save)
    reply = c.post(f'/builder/sessions/{sid}/actions/{action["id"]}/confirm', headers=headers,
                   json={'payload_digest': action['payload_digest']})
    assert reply.status_code == 409, reply.text
    assert 'session changed' in reply.json()['detail']
    assert observed == {'empty_active_read': True, 'registered': True, 'second_connection': True}
    assert saved == [] and c.get('/agents', headers=headers).json() == []
    detail = c.get('/builder/sessions/' + sid, headers=headers).json()
    assert detail['session']['revision'] == old_revision + 1
    assert detail['session']['pending_action_id'] == action['id']
    assert len(detail['actions']) == 1 and detail['actions'][0]['state'] == 'pending'
    async def registered_turn():
        async with db.SessionLocal() as s:
            turn = await s.scalar(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))
            assert turn.state == 'planning' and turn.result is None
    c.portal.call(registered_turn)


def test_legacy_turn_fields_still_have_the_original_request_fingerprint():
    from console_api.builder_conversation import TurnInput
    legacy = {'request_id': 'legacy', 'message': 'literal', 'expected_revision': 0}
    parsed = TurnInput.model_validate(legacy)
    assert parsed.model_dump(exclude_none=True) == legacy
    assert payload_digest(parsed.model_dump(exclude_none=True)) == payload_digest(legacy)


def test_late_terminal_identity_revocation_never_echoes_or_persists_the_model_proposal(c, monkeypatch):
    from fastapi import HTTPException
    from test_builder_pending_revision_conversation import install_planner, prepare

    from console_api import builder_conversation as conversation
    headers, sid, original, old, body = prepare(c, monkeypatch)
    calls, _ = install_planner(c, monkeypatch, headers, sid, original)
    identities = []
    async def identity(*args):
        identities.append(True)
        if len(identities) == 2:
            raise HTTPException(403, 'current terminal identity rejected')
        return 'human:alice'
    monkeypatch.setattr(conversation.catalog, '_identity', identity)
    reply = c.post('/builder/sessions/' + sid + '/conversation', headers=headers, json=body)
    assert reply.status_code == 403 and len(identities) == 2 and len(calls) == 1
    assert reply.json() == {'detail': 'current terminal identity rejected'}
    current = c.get('/builder/sessions/' + sid, headers=headers).json()
    assert current['session']['pending_action_id'] == old['id']
    assert current['actions'] == [old] and c.get('/agents', headers=headers).json() == []
    async def unchanged_turn():
        async with db.SessionLocal() as s:
            turn = await s.scalar(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))
            assert turn.state == 'planning' and turn.result is None
    c.portal.call(unchanged_turn)


def test_explicit_human_turn_cancellation_is_not_replaced_by_late_propose(c, monkeypatch):
    import httpx
    from test_builder_pending_revision_conversation import install_planner, prepare
    headers, sid, original, old, body = prepare(c, monkeypatch)
    async def during():
        async with db.SessionLocal() as s:
            turn = await s.scalar(select(db.BuilderConversationTurn).where(db.BuilderConversationTurn.session_id == sid))
            turn_id = turn.id
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url='http://console') as client:
            reply = await client.post('/builder/sessions/' + sid + '/conversation/' + turn_id + '/cancel', headers=headers)
            assert reply.status_code == 200
    calls, _ = install_planner(c, monkeypatch, headers, sid, original, during=during)
    reply = c.post('/builder/sessions/' + sid + '/conversation', headers=headers, json=body)
    assert reply.status_code == 200 and reply.json()['turn']['state'] == 'cancelled'
    assert len(calls) == 1
    current = c.get('/builder/sessions/' + sid, headers=headers).json()
    assert current['session']['pending_action_id'] == old['id'] and current['actions'] == [old]
    assert c.get('/agents', headers=headers).json() == []
