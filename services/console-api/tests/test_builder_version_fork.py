from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from console_api import builder_sessions, db
from console_api import builder_version_fork as forks


@pytest.fixture
def published(c, monkeypatch):
    h = {'X-Console-User': 'alice', 'X-Console-Role': 'ADMIN', 'X-Console-Tenant': uuid4().hex,
         'X-AI-User-Token': 'synthetic-local'}
    async def identity(token, op):
        if token != 'synthetic-local':  # noqa: S105 - synthetic test credential
            raise HTTPException(403)
    monkeypatch.setattr(forks.catalog, '_identity', identity)
    sid = c.post('/builder/sessions', headers=h, json={'agent_id':'forkable','version':'1'}).json()['session']['id']
    draft = {'system_prompt':'retain all', 'model_alias':'mock', 'harness':'mock',
             'config': {'tools':[], 'extension':{'nested':[1, None, True]}}}
    assert c.post('/agents', headers=h, json={'agent_id':'forkable','version':'1',**draft}).status_code == 201
    assert c.post('/agents/forkable/versions/1/publish', headers=h, json={'eval_passed':True}).status_code == 200
    base = f'/builder/sessions/{sid}/version-forks'
    response = c.get(base+'/source', headers=h)
    assert response.status_code == 200, response.text
    body = {'request_id':str(uuid4()), 'new_version':'2', 'source_digest':response.json()['source_digest']}
    return c,h,sid,base,body,draft


def test_fork_pending_replay_recovery_and_real_confirm(published):
    c,h,sid,base,body,draft = published
    first = c.post(base, headers=h, json=body)
    assert first.status_code == 200, first.text
    receipt = first.json()
    assert receipt['source_session_id'] == sid and receipt['replayed'] is False
    assert receipt['action']['state'] == 'pending'
    assert receipt['action']['payload']['call']['arguments'] == draft
    assert len(c.get('/agents', headers=h).json()) == 1
    for response in [c.post(base, headers=h, json=body), c.get(base+'/'+body['request_id'], headers=h)]:
        assert response.status_code == 200, response.text
        assert response.json()['replayed'] is True
        assert response.json()['action']['id'] == receipt['action']['id']
    action = receipt['action']
    confirmed = c.post(f"/builder/sessions/{receipt['session']['id']}/actions/{action['id']}/confirm", headers=h,
                       json={'payload_digest':action['payload_digest']})
    assert confirmed.status_code == 200, confirmed.text
    versions = {v['version']:v for v in c.get('/agents', headers=h).json()}
    assert versions['1']['status'] == 'published' and versions['2']['status'] == 'draft'
    for key,value in draft.items():
        assert versions['1'][key] == value == versions['2'][key]
    assert c.get(base+'/'+body['request_id'], headers=h).status_code == 200


def test_revision_only_rollout_does_not_invalidate_source_digest(published):
    c,h,_,base,body,_ = published
    assert c.put('/agents/forkable/versions/1/canary', headers=h, json={'percent':50}).status_code == 200
    assert c.get(base+'/source', headers=h).json()['source_digest'] == body['source_digest']
    assert c.post(base, headers=h, json=body).status_code == 200


@pytest.mark.parametrize('change', ['new_version','source_digest'])
def test_nonce_conflict_retains_prior_receipt(published, change):
    c,h,_,base,body,_ = published
    assert c.post(base, headers=h, json=body).status_code == 200
    changed = body | {change: '3' if change == 'new_version' else 'a'*64}
    response = c.post(base, headers=h, json=changed)
    assert response.status_code == 409
    assert not isinstance(response.json()['detail'], dict)
    assert c.get(base+'/'+body['request_id'], headers=h).status_code == 200


@pytest.mark.parametrize('case', ['digest','exists','draft'])
def test_definite_preflight_rejection_has_no_session(published, case):
    c,h,_,base,body,draft = published
    if case == 'digest':
        body['source_digest'] = 'f'*64
    elif case == 'exists':
        assert c.post('/agents', headers=h, json={'agent_id':'forkable','version':'2',**draft}).status_code == 201
    else:
        sid = c.post('/builder/sessions', headers=h, json={'agent_id':'unpublished','version':'1'}).json()['session']['id']
        base = f'/builder/sessions/{sid}/version-forks'
    before = c.get('/builder/sessions', headers=h).json()
    response = c.post(base, headers=h, json=body)
    assert response.status_code == 409, response.text
    assert response.json()['detail']['no_effect'] is True
    assert c.get('/builder/sessions', headers=h).json() == before
    assert c.get(base+'/'+body['request_id'], headers=h).status_code == 404


@pytest.mark.parametrize('change', [
    {'X-Console-User':'bob'}, {'X-Console-Tenant':'other'},
    {'X-Console-Role':'USER'}, {'X-AI-User-Token':'wrong'}])
def test_current_actor_and_authorization_each_endpoint(published, change):
    c,h,_,base,body,_ = published
    assert c.post(base, headers=h, json=body).status_code == 200
    changed = h | change
    for method,path,args in [(c.get,base+'/source',{}),(c.post,base,{'json':body}),(c.get,base+'/'+body['request_id'],{})]:
        assert method(path, headers=changed, **args).status_code in {403,404}


def test_proposal_failure_rolls_back_new_session_and_action(published, monkeypatch):
    c,h,sid,base,body,_ = published
    before = c.get('/builder/sessions', headers=h).json()
    original = builder_sessions.create_proposal
    async def fail_after_flush(*args, **kwargs):
        await original(*args, **kwargs)
        raise HTTPException(409, 'synthetic transaction failure')
    monkeypatch.setattr(builder_sessions, 'create_proposal', fail_after_flush)
    response = c.post(base, headers=h, json=body)
    assert response.status_code == 409
    assert c.get('/builder/sessions', headers=h).json() == before
    async def count():
        async with db.SessionLocal() as s:
            return await s.scalar(select(func.count()).select_from(db.BuilderActionRecord).where(
                db.BuilderActionRecord.session_id == forks.destination(sid,body['request_id'],
                    type('Op',(),{'tenant':h['X-Console-Tenant'],'user':'alice'})())))
    assert c.portal.call(count) == 0


def test_assignment_revoked_after_receipt_rechecks_every_read(published):
    from sqlalchemy import delete
    c,h,_,base,body,_ = published
    assert c.post(base, headers=h, json=body).status_code == 200
    async def revoke():
        async with db.SessionLocal() as s:
            await s.execute(delete(db.UserAgent).where(db.UserAgent.tenant_id == h['X-Console-Tenant']))
            await s.commit()
    c.portal.call(revoke)
    for method,path,args in [(c.get,base+'/source',{}),(c.post,base,{'json':body}),(c.get,base+'/'+body['request_id'],{})]:
        assert method(path, headers=h, **args).status_code == 403
