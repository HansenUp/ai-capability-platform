"""Real signed JWT/HMAC HTTP, actual Run/RunInput admission; scripted driver, no native."""
import dataclasses
import json
from uuid import uuid4

import pytest
from test_auth import AUDIENCE, ISSUER, JWKS_URL, IdP, bearer

from ai_contract import RunEventType, RunState
from ai_contract.builder_managed_transport import HEADER, sign_packet
from runtime.api import auth
from runtime.api import builder_managed_runs as api
from runtime.execution import builder_managed_definition as definition
from runtime.state import db
from runtime.state.eventlog import EventLog


@pytest.fixture
def environment(client,monkeypatch):
    provider=IdP()
    monkeypatch.setattr(auth,'settings',dataclasses.replace(auth.settings,auth_required=True,runtime_env='dev',
        jwks_url=JWKS_URL,jwt_issuer=ISSUER,jwt_audience=AUDIENCE))
    auth.set_transport_for_tests(provider.transport())
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED','1')
    monkeypatch.setenv('RUNTIME_BUILDER_MANAGED_DECISION_POLICY','builder-managed-tool-decision-v9')
    monkeypatch.setenv('RUNTIME_BUILDER_MODEL','qwen2.5-14b')
    monkeypatch.setenv('BUILDER_CONTEXT_PROOF_SECRET','45'*32)
    tenant='managed-'+uuid4().hex[:12]
    credentials=bearer(provider.token({'sub':'alice','tenant':tenant}))
    sid,tid=uuid4().hex,uuid4().hex
    calls=[]
    async def drive(rid,agent,subject,initial_messages,credential=None,**kwargs):
        calls.append(rid)
        assert definition.matches(agent) and agent.status=='draft' and agent.eval_passed is None
        assert subject=='human:alice' and credential==credentials['Authorization'][7:]
        async with db.SessionLocal() as s:
            log=EventLog(s)
            await log.transition(rid,RunState.WORKING,'scripted driver')
            text={'protocol':'managed-builder-terminal-v1','decision':'clarify',
                'question':'Which current public source should be used?','reason_code':None,
                'candidate_digest':None,'executes_actions':False}
            await log.append(rid,RunEventType.MODEL_RESPONSE,{'text':json.dumps(text),
                'managed_builder':{'protocol':'managed-builder-model-response-v1','evidence':{
                    'fresh_inference':False,'native_model_called':False,'source':'explicit-no-native-script'}}})
            await log.transition(rid,RunState.COMPLETED,'scripted terminal')
            await s.commit()
        if False:
            yield None
    monkeypatch.setattr(api.runner,'drive',drive)
    yield client,provider,tenant,credentials,sid,tid,calls
    auth.set_transport_for_tests(None)


def signed(value,env,*,user='alice',tenant=None):
    _,_,default,credentials,_,_,_=env
    return credentials|{HEADER:sign_packet(value,tenant=tenant or default,subject='human:'+user,
        session_id=value.get('session_id') or value['binding']['session_id'])}


def definition_body(env):
    return {'protocol':'managed-builder-definition-request-v1','session_id':env[4],'turn_id':env[5],'operator_role':'ADMIN'}


def start_body(env):
    c=env[0]
    info=c.post('/v1/builder/managed-definition',json=definition_body(env),headers=signed(definition_body(env),env))
    assert info.status_code==200,info.text
    return {'protocol':'managed-builder-start-v1','run_id':'run_'+uuid4().hex[:20],
        'binding':{'protocol':'managed-builder-input-v1','session_id':env[4],'turn_id':env[5],'operator_role':'ADMIN',
            'definition_digest':info.json()['definition_digest'],'plan_input':{
                'message':'Build a public helper.','history':[],'baseline':None,'capabilities':None}}}


def control(env,run_id,purpose='inspect'):
    return {'protocol':'managed-builder-'+purpose+'-v1','run_id':run_id,'session_id':env[4],
            'turn_id':env[5],'operator_role':'ADMIN'}


def test_actual_admission_result_projection_and_idempotency(environment):
    c,_,tenant,_,sid,tid,calls=environment
    body=start_body(environment)
    response=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert response.status_code==200,response.text
    value=response.json()
    assert response.headers['cache-control']=='no-store'
    assert value['state']=='completed' and value['complete'] and not value['replayed']
    assert value['managed_run']['agent_id']==definition.derive_id(tenant)
    assert value['result']['decision']=='clarify'
    assert value['result']['evidence']['fresh_inference'] is False
    assert value['result']['evidence']['executes_actions'] is False
    assert all(set(item)=={'seq','type','call_id','tool_name','status','summary','event_payload_digest'} for item in value['items'])
    assert 'explicit-no-native-script' not in response.text
    repeated=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert repeated.status_code==200 and repeated.json()['replayed'] is True and calls==[body['run_id']]
    packet=control(environment,body['run_id'])
    inspected=c.post('/v1/builder/managed-runs/inspect',json=packet,headers=signed(packet,environment))
    assert inspected.status_code==200 and inspected.json()['result']==value['result']
    async def actual_rows():
        async with db.SessionLocal() as s:
            run=await s.get(db.Run,body['run_id'])
            stored=await s.get(db.RunInput,body['run_id'])
            credential=await s.get(db.RunCredential,body['run_id'])
            assert run.durable is False and run.session_id==definition.runtime_session_id(sid)
            assert stored and credential is None
    c.portal.call(actual_rows)


def test_changed_binding_never_reexecutes(environment):
    c=environment[0]
    body=start_body(environment)
    assert c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment)).status_code==200
    body['binding']['plan_input']['message']='Changed intent'
    changed=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert changed.status_code==409 and len(environment[-1])==1


def test_proof_scope_and_actor_rejections(environment):
    c,provider,tenant,_,_,_,_=environment
    body=start_body(environment)
    invalid=signed(body,environment)
    body['binding']['plan_input']['message']='tampered'
    assert c.post('/v1/builder/managed-runs',json=body,headers=invalid).status_code==403
    service=bearer(provider.token({'sub':'svc','tenant':tenant,'client_id':'console-api'}))
    assert c.post('/v1/builder/managed-definition',json=definition_body(environment),headers=service).status_code==403
    assert c.post('/v1/builder/managed-definition',json=definition_body(environment),headers={}).status_code==401
    assert c.post('/v1/builder/managed-definition',json=definition_body(environment),headers=signed(definition_body(environment),environment)|{HEADER:'bad'}).status_code==403


def test_current_human_tenant_and_session_control_binding(environment):
    c,provider,tenant,_,_,_,_=environment
    body=start_body(environment)
    assert c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment)).status_code==200
    packet=control(environment,body['run_id'])
    other=bearer(provider.token({'sub':'bob','tenant':tenant}))
    other[HEADER]=sign_packet(packet,tenant=tenant,subject='human:bob',session_id=packet['session_id'])
    denied=c.post('/v1/builder/managed-runs/inspect',json=packet,headers=other)
    assert denied.status_code==404 and 'items' not in denied.json()
    packet['session_id']=uuid4().hex
    assert c.post('/v1/builder/managed-runs/inspect',json=packet,headers=signed(packet,environment)).status_code==404


@pytest.mark.parametrize('change',['caps','internal','definition','extra'])
def test_new_admission_rejects_untrusted_or_private_initial_context(environment,change):
    c=environment[0]
    body=start_body(environment)
    if change=='caps':
        from test_builder_declarative_v6_integration import body as typed_body
        body['binding']['plan_input']['capabilities']=typed_body().capabilities.model_dump(mode='json')
    elif change=='internal':
        body['binding']['plan_input']['baseline']={'system_prompt':'x','model_alias':'default-chat',
            'harness':None,'config':{'data_class':'internal'}}
    elif change=='definition':
        body['binding']['definition_digest']='0'*64
    else:
        body['binding']['actor']='admin'
    response=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert response.status_code in {409,422} and not environment[-1]


def test_actual_cancel_transitions_original_run_and_never_restarts(environment,monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    c=environment[0]
    body=start_body(environment)
    started=threading.Event()
    stopped=threading.Event()
    calls=[]
    async def blocking(rid,agent,subject,messages_value,**kwargs):
        calls.append(rid)
        async with db.SessionLocal() as s:
            await EventLog(s).transition(rid,RunState.WORKING,'controlled test wait')
            await s.commit()
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.set()
            raise
        if False:
            yield None
    monkeypatch.setattr(api.runner,'drive',blocking)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future=executor.submit(c.post,'/v1/builder/managed-runs',json=body,headers=signed(body,environment))
        assert started.wait(3)
        packet=control(environment,body['run_id'],'cancel')
        reply=c.post('/v1/builder/managed-runs/cancel',json=packet,headers=signed(packet,environment))
        assert reply.status_code==200,reply.text
        assert reply.json()['state']=='canceled' and stopped.wait(1)
        initial=future.result(timeout=3)
        assert initial.status_code==200 and initial.json()['state']=='canceled'
    repeated=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert repeated.status_code==200 and repeated.json()['state']=='canceled' and calls==[body['run_id']]


def test_late_identity_failure_does_not_return_completed_result(environment,monkeypatch):
    from fastapi import HTTPException
    c=environment[0]
    body=start_body(environment)
    async def revoked(*args):
        raise HTTPException(403,'Current identity revoked')
    monkeypatch.setattr(api,'_refresh',revoked)
    response=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert response.status_code==403 and 'result' not in response.json() and 'items' not in response.json()
    assert len(environment[-1])==1


def test_stored_input_mutation_is_not_returned_or_replayed(environment):
    c=environment[0]
    body=start_body(environment)
    assert c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment)).status_code==200
    async def mutate():
        async with db.SessionLocal() as s:
            row=await s.get(db.RunInput,body['run_id'])
            row.messages=[{'role':'user','content':'sensitive corrupted body'}]
            await s.commit()
    c.portal.call(mutate)
    packet=control(environment,body['run_id'])
    denied=c.post('/v1/builder/managed-runs/inspect',json=packet,headers=signed(packet,environment))
    assert denied.status_code in {404,409} and 'sensitive' not in denied.text
    retry=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert retry.status_code in {404,409} and len(environment[-1])==1


def test_unknown_previous_process_run_is_read_only(environment):
    c=environment[0]
    body=start_body(environment)
    async def stored_only():
        binding=body['binding']
        content=definition.initial_messages(environment[2],binding['session_id'],binding['turn_id'],'ADMIN',binding['plan_input'])
        from runtime.run import invariant
        async with db.SessionLocal() as s:
            agent=db.AgentVersion(**definition.canonical_fields(environment[2]),status='draft',rollout_percent=0,skills_lock=[])
            s.add(agent)
            await s.flush()
            await api.runner.persist_run(s,agent,'human:alice',definition.runtime_session_id(binding['session_id']),
                rollout='managed-builder:'+binding['turn_id'],initial_messages=content,durable=False,run_id=body['run_id'])
            s.add(db.RunInput(run_id=body['run_id'],messages=content,fingerprint=invariant.message_hash(content)))
            await s.commit()
    c.portal.call(stored_only)
    replay=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert replay.status_code==200 and replay.json()['state']=='submitted'
    assert replay.json()['replayed'] is True and replay.json()['complete'] is False
    assert replay.json()['result'] is None and environment[-1]==[]



@pytest.mark.parametrize('last_rejected',[False,True])
def test_candidate_only_from_last_actual_tool_result_and_terminal_digest(environment,monkeypatch,last_rejected):
    c=environment[0]
    body=start_body(environment)
    candidate={'system_prompt':'Exact scoped candidate','model_alias':'default-chat','harness':None,'config':{}}
    async def proposal_driver(rid,agent,subject,initial_messages,**kwargs):
        binding=body['binding']
        async with db.SessionLocal() as s:
            log=EventLog(s)
            await log.transition(rid,RunState.WORKING,'scripted candidate evidence')
            async def result_event(call_id,result):
                await log.append(rid,RunEventType.TOOL_REQUESTED,{'call_id':call_id,'tool':'propose_intent','input':{}})
                envelope={'protocol':'managed-builder-tool-observation-v1','run_id':rid,
                    'session_id':binding['session_id'],'turn_id':binding['turn_id'],'tenant_id':environment[2],
                    'subject':subject,'definition_digest':binding['definition_digest'],'tool_name':'propose_intent',
                    'result':result,'result_digest':api._sha(result)}
                await log.append(rid,RunEventType.TOOL_RESULT,{'call_id':call_id,'status':'ok','output':envelope})
            await result_event('first',{'candidate':candidate,'candidate_digest':api._sha(candidate),
                'confirmable':False,'executes_actions':False})
            if last_rejected:
                await result_event('second',{'candidate_rejected':True,'candidate':None,
                    'reason_code':'BUILDER_INTENT_REJECTED','confirmable':False,'executes_actions':False})
            terminal={'protocol':'managed-builder-terminal-v1','decision':'finish','question':None,
                'reason_code':None,'candidate_digest':api._sha(candidate),'executes_actions':False}
            await log.append(rid,RunEventType.MODEL_RESPONSE,{'text':json.dumps(terminal),
                'managed_builder':{'protocol':'managed-builder-model-response-v1','evidence':{'fresh_inference':False}}})
            await log.transition(rid,RunState.COMPLETED,'scripted terminal')
            await s.commit()
        if False:
            yield None
    monkeypatch.setattr(api.runner,'drive',proposal_driver)
    response=c.post('/v1/builder/managed-runs',json=body,headers=signed(body,environment))
    assert response.status_code==200,response.text
    if last_rejected:
        assert response.json()['result'] is None
    else:
        assert response.json()['result']['decision']=='propose'
        assert response.json()['result']['draft']==candidate
        assert response.json()['result']['evidence']['fresh_inference'] is False
