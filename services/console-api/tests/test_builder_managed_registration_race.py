"""Real second-connection cancel races; source-only HTTP authorization, no native."""
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, update

from ai_contract.builder_managed_transport import HEADER, sign_packet
from console_api import builder_managed_client as managed
from console_api import builder_managed_tools as tools
from console_api import builder_sessions as sessions
from console_api import db
from console_api.auth import Operator, Role
from console_api.builder_contracts import payload_digest


def setup(c,monkeypatch):
    tenant='managed-race-'+uuid4().hex
    headers={'X-Console-User':'alice','X-Console-Tenant':tenant,'X-Console-Role':'ADMIN','X-AI-User-Token':'synthetic-race-token'}
    sid=c.post('/builder/sessions',headers=headers,json={'agent_id':'race-target','version':'1'}).json()['session']['id']
    tid=uuid4().hex
    op=Operator('alice',tenant,Role.ADMIN)
    plan={'message':'Build a public helper.','history':[],'baseline':None,'capabilities':None}
    async def register():
        async with db.SessionLocal() as s:
            target=await sessions.owned_session(s,sid,op)
            target.revision+=1
            frozen={'request_id':'race-registration','message':plan['message'],'expected_revision':0,'planning_mode':'managed-runtime-v1'}
            s.add(db.BuilderConversationTurn(id=tid,session_id=sid,tenant_id=tenant,user_id='alice',
                request_id='race-registration',input=frozen,input_digest=payload_digest(frozen),state='planning'))
            await s.commit()
    c.portal.call(register)
    monkeypatch.setenv('BUILDER_MANAGED_RUNTIME','1')
    monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET','64'*32)
    async def identity(*args):
        return 'human:alice'
    monkeypatch.setattr(tools,'_identity',identity)
    descriptor={'protocol':'managed-builder-definition-response-v1','scope_id':'c'*64,'tenant_id':tenant,
        'subject':'human:alice','session_id':sid,'turn_id':tid,'definition_digest':'a'*64,
        'agent_id':'platform-builder-'+'b'*32,'version':'managed-builder-v1','harness':'managed-builder',
        'model_alias':'managed-builder-planner','decision_policy':'builder-managed-tool-decision-v9',
        'qualification':'NOT_QUALIFIED','executes_actions':False}
    return headers,sid,tid,op,plan,descriptor


async def no_proposal(sid,tid):
    async with db.SessionLocal() as s:
        turn=await s.get(db.BuilderConversationTurn,tid)
        count=await s.scalar(select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id==sid))
        target=await s.get(db.BuilderSession,sid)
        assert turn.state=='cancelled' and count==0 and target.pending_action_id is None
        return turn.input


def test_cancel_during_baseline_await_cannot_late_bind_or_dispatch(c,monkeypatch):
    _,sid,tid,op,plan,descriptor=setup(c,monkeypatch)
    real=sessions.target_baseline
    calls={'baseline':0,'cancelled':False,'admission':0,'separate_connection':False}
    async def raced(s,who,agent,version):
        value=await real(s,who,agent,version)
        calls['baseline']+=1
        if calls['baseline']==2:
            async with db.SessionLocal() as other:
                first=await s.connection()
                second=await other.connection()
                calls['separate_connection']=first is not second
                await other.execute(update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id==tid).values(state='cancelled'))
                await other.commit()
                calls['cancelled']=True
        return value
    async def rpc(path,*args,**kwargs):
        if path=='managed-definition':
            return descriptor
        calls['admission']+=1
        raise AssertionError('No Runtime admission after already committed cancellation')
    monkeypatch.setattr(sessions,'target_baseline',raced)
    monkeypatch.setattr(managed,'rpc',rpc)
    async def attempt():
        with pytest.raises((ValueError,HTTPException)):
            await managed.plan(sid,tid,plan,None,'synthetic-race-token',op)
        stored=await no_proposal(sid,tid)
        assert stored.get('managed_run') is None
    c.portal.call(attempt)
    assert calls['cancelled'] and calls['separate_connection'] and calls['admission']==0


def test_cancel_after_binding_before_admission_is_denied_by_actual_source_guard(c,monkeypatch):
    headers,sid,tid,op,plan,descriptor=setup(c,monkeypatch)
    counters={'admission':0,'native_decider':0,'guard_status':None}
    from console_api.main import app
    async def rpc(path,packet,token,who,session_id,**kwargs):
        if path=='managed-definition':
            return descriptor
        assert path=='managed-runs'
        counters['admission']+=1
        async with db.SessionLocal() as s:
            row=await s.get(db.BuilderConversationTurn,tid)
            assert row.input['managed_run']['run_id']==packet['run_id']
            await s.execute(update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id==tid).values(state='cancelled'))
            await s.commit()
        # Cancellation can encounter Runtime404 before admission. A later worker
        # must consult this actual current-source route before any decider call.
        body={'run_id':packet['run_id'],'definition_digest':descriptor['definition_digest']}
        proof_packet={'protocol':'managed-builder-authorization-v1','session_id':sid,'turn_id':tid,
                      'operator_role':'ADMIN','body':body}
        proof=sign_packet(proof_packet,tenant=op.tenant,subject='human:alice',session_id=sid)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://console') as client:
            denied=await client.post(f'/builder/sessions/{sid}/managed-authorization/{tid}',json=body,
                                    headers=headers|{HEADER:proof})
        counters['guard_status']=denied.status_code
        if denied.status_code==200:
            counters['native_decider']+=1
        assert denied.status_code==409 and 'authorized' not in denied.json()
        raise ValueError('Original source is no longer active; no decider dispatched')
    monkeypatch.setattr(managed,'rpc',rpc)
    async def attempt():
        with pytest.raises(ValueError):
            await managed.plan(sid,tid,plan,None,'synthetic-race-token',op)
        stored=await no_proposal(sid,tid)
        assert stored['managed_run']['run_id'].startswith('run_')
    c.portal.call(attempt)
    assert counters=={'admission':1,'native_decider':0,'guard_status':409}


def test_cancel_in_last_authorization_source_await_cannot_return_authorized(c,monkeypatch):
    import inspect
    headers,sid,tid,op,plan,descriptor=setup(c,monkeypatch)
    run_id='run_'+uuid4().hex
    async def bind():
        async with db.SessionLocal() as s:
            turn=await s.get(db.BuilderConversationTurn,tid)
            target=await s.get(db.BuilderSession,sid)
            turn.input={**turn.input,'planner_input':plan,'managed_run':{'run_id':run_id,
                'definition_digest':descriptor['definition_digest'],'session_revision':target.revision,
                'baseline_digest':payload_digest(None)}}
            await s.commit()
    c.portal.call(bind)
    original=sessions.target_baseline
    calls={'direct_source_baseline':0,'cancelled':False}
    async def cancel_on_last(s,who,agent,version):
        value=await original(s,who,agent,version)
        frame=inspect.currentframe().f_back
        if frame.f_globals.get('__name__')=='console_api.builder_managed_tools' and frame.f_code.co_name=='source':
            calls['direct_source_baseline']+=1
            if calls['direct_source_baseline']==2:
                async with db.SessionLocal() as other:
                    await other.execute(update(db.BuilderConversationTurn).where(db.BuilderConversationTurn.id==tid).values(state='cancelled'))
                    await other.commit()
                calls['cancelled']=True
        return value
    monkeypatch.setattr(sessions,'target_baseline',cancel_on_last)
    body={'run_id':run_id,'definition_digest':descriptor['definition_digest']}
    packet={'protocol':'managed-builder-authorization-v1','session_id':sid,'turn_id':tid,'operator_role':'ADMIN','body':body}
    proof=sign_packet(packet,tenant=op.tenant,subject='human:alice',session_id=sid)
    response=c.post(f'/builder/sessions/{sid}/managed-authorization/{tid}',json=body,headers=headers|{HEADER:proof})
    assert calls['cancelled']
    assert response.status_code==409, response.text
    assert 'authorized' not in response.json()
    c.portal.call(no_proposal,sid,tid)



@pytest.mark.parametrize('mutation',['baseline','assignment'])
def test_last_source_await_detects_current_baseline_and_assignment(c,monkeypatch,mutation):
    import inspect

    from sqlalchemy import delete
    headers,sid,tid,op,plan,descriptor=setup(c,monkeypatch)
    saved=c.post('/agents',headers=headers,json={'agent_id':'race-target','version':'1','expected_revision':0,
        'system_prompt':'Original public source','config':{'data_class':'public','tools':[]}})
    assert saved.status_code==201,saved.text
    run_id='run_'+uuid4().hex
    async def bind():
        async with db.SessionLocal() as s:
            baseline=await sessions.target_baseline(s,op,'race-target','1')
            target=await s.get(db.BuilderSession,sid)
            turn=await s.get(db.BuilderConversationTurn,tid)
            frozen={**turn.input,'expected_revision':baseline['revision']}
            turn.input_digest=payload_digest(frozen)
            current_plan={**plan,'baseline':{key:baseline[key] for key in ('system_prompt','model_alias','harness','config')}}
            turn.input={**frozen,'planner_input':current_plan,'managed_run':{'run_id':run_id,
                'definition_digest':descriptor['definition_digest'],'session_revision':target.revision,
                'baseline_digest':payload_digest(baseline)}}
            await s.commit()
    c.portal.call(bind)
    original=sessions.target_baseline
    calls={'direct_source_baseline':0,'mutated':False}
    async def late_change(s,who,agent,version):
        value=await original(s,who,agent,version)
        frame=inspect.currentframe().f_back
        if frame.f_globals.get('__name__')=='console_api.builder_managed_tools' and frame.f_code.co_name=='source':
            calls['direct_source_baseline']+=1
            if calls['direct_source_baseline']==2:
                async with db.SessionLocal() as other:
                    if mutation=='baseline':
                        await other.execute(update(db.AgentVersion).where(db.AgentVersion.tenant_id==op.tenant,
                            db.AgentVersion.agent_id=='race-target',db.AgentVersion.version=='1').values(
                                system_prompt='Changed after final baseline read',revision=value['revision']+1))
                    else:
                        await other.execute(delete(db.UserAgent).where(db.UserAgent.tenant_id==op.tenant,
                            db.UserAgent.agent_id=='race-target',db.UserAgent.user=='alice'))
                    await other.commit()
                calls['mutated']=True
        return value
    monkeypatch.setattr(sessions,'target_baseline',late_change)
    body={'run_id':run_id,'definition_digest':descriptor['definition_digest']}
    packet={'protocol':'managed-builder-authorization-v1','session_id':sid,'turn_id':tid,'operator_role':'ADMIN','body':body}
    proof=sign_packet(packet,tenant=op.tenant,subject='human:alice',session_id=sid)
    response=c.post(f'/builder/sessions/{sid}/managed-authorization/{tid}',json=body,headers=headers|{HEADER:proof})
    assert calls['mutated']
    assert response.status_code in {403,409},response.text
    assert 'authorized' not in response.json()
    async def no_late_proposal():
        async with db.SessionLocal() as s:
            count=await s.scalar(select(func.count()).select_from(db.BuilderActionRecord).where(db.BuilderActionRecord.session_id==sid))
            assert count==0 and (await s.get(db.BuilderSession,sid)).pending_action_id is None
    c.portal.call(no_late_proposal)
