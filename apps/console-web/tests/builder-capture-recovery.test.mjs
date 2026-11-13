import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {builderCaptureRecovery}=await import(moduleUrl(new URL('../src/builder-capture-recovery.ts',import.meta.url)));
const op={tenant:'default',user:'alice',role:'ADMIN'},scope={agentId:'target',version:'1',runId:'run_original'},sid='session';
const canonical=v=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v!==null&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
const sha=v=>createHash('sha256').update(canonical(v)).digest('hex');
const uuid='11111111-1111-4111-8111-111111111111';
function state(status='unknown'){
 const b={request_id:uuid,run_id:scope.runId,fields:['input','output'],expected_last_seq:3,preview_digest:'a'.repeat(64),consent:true,agent_id:scope.agentId,agent_version:scope.version};
 const wire=Object.fromEntries(Object.entries(b).filter(([k])=>!['agent_id','agent_version'].includes(k)));
 const receipt={capture_id:'22222222-2222-4222-8222-222222222222',agent_id:scope.agentId,source_run_id:scope.runId,input:'public',expected_output:'public',preview_digest:b.preview_digest,source_digest:'b'.repeat(64),
  request_binding:{protocol:'quality-capture-request-binding-v1',request_id:uuid,request_digest:sha(wire),tenant_id:op.tenant,subject:'human:alice',agent_id:scope.agentId,agent_version:scope.version,source_run_id:scope.runId,source_last_seq:3,fields:['input','output']}};
 return {protocol:'builder-capture-recovery-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,agent_id:scope.agentId,agent_version:scope.version,
  request_id:uuid,request_digest:sha(b),original_request:b,status,value:status==='verified_current_read'?receipt:null,no_effect:false,can_start_new:status==='verified_current_read',authorizes_publication:false};
}
test('new tab adopts original server UUID as unknown lock without browser storage or POST',async()=>{
 const result=await builderCaptureRecovery(state(),op,sid,scope);
 assert.deepEqual(result.pending,{request_id:uuid,run_id:scope.runId,preview_digest:'a'.repeat(64)});
 assert.equal(result.canStartNew,false);assert.equal(result.capture,null);
});
test('current exact request proof permits verified capture only, never publication',async()=>{
 const r=await builderCaptureRecovery(state('verified_current_read'),op,sid,scope);
 assert.equal(r.pending,null);assert.equal(r.canStartNew,true);assert.equal(r.capture.capture_id,'22222222-2222-4222-8222-222222222222');
});
test('actor session and target mismatch fail closed',async()=>{
 for(const change of [{tenant_id:'foreign'},{user_id:'bob'},{session_id:'other'},{agent_id:'other'},{agent_version:'2'},{no_effect:true},{authorizes_publication:true}]){
  await assert.rejects(builderCaptureRecovery({...state(),...change},op,sid,scope));
 }
});
test('metadata request digest and exact eight keys cannot be silently changed',async()=>{
 for(const change of [{request_id:'33333333-3333-4333-8333-333333333333'},{fields:['input']},{expected_last_seq:4},{token:'private'},{consent:1}]){
  const v=state();Object.assign(v.original_request,change);await assert.rejects(builderCaptureRecovery(v,op,sid,scope));
 }
});
test('unknown/404 cannot manufacture no effect or a receipt',async()=>{
 for(const change of [{can_start_new:true},{value:{}},{status:'not_found'},{request_digest:'0'.repeat(64)}])await assert.rejects(builderCaptureRecovery({...state(),...change},op,sid,scope));
});
test('actual receipt proof cannot switch request source sequence actor fields or digest',async()=>{
 for(const change of [{request_id:'33333333-3333-4333-8333-333333333333'},{request_digest:'0'.repeat(64)},{tenant_id:'foreign'},{subject:'human:bob'},{agent_version:'2'},{source_run_id:'another'},{source_last_seq:4},{fields:['input']},{protocol:'legacy'},{extra:true}]){
  const v=state('verified_current_read');Object.assign(v.value.request_binding,change);await assert.rejects(builderCaptureRecovery(v,op,sid,scope));
 }
 const v=state('verified_current_read');v.value.preview_digest='0'.repeat(64);await assert.rejects(builderCaptureRecovery(v,op,sid,scope));
});
test('same session unknown from another original Run still locks current Run capture',async()=>{
 const r=await builderCaptureRecovery(state(),op,sid,{...scope,runId:'run_new'});
 assert.equal(r.pending.run_id,'run_original');assert.equal(r.canStartNew,false);
});
test('empty and legacy state remain distinguishable, malformed empty is rejected',async()=>{
 assert.equal(await builderCaptureRecovery(undefined,op,sid,scope),null);
 const v=state();Object.assign(v,{status:'no_request',request_id:null,request_digest:null,original_request:null,value:null,can_start_new:true});
 assert.equal((await builderCaptureRecovery(v,op,sid,scope)).canStartNew,true);
 await assert.rejects(builderCaptureRecovery({...v,can_start_new:false},op,sid,scope));
});
