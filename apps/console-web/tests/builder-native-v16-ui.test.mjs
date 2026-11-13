import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const stop=await import(moduleUrl(new URL('../src/cancelled-runtime-stop.ts',import.meta.url)));
const {nativeModelRefusal}=await import(moduleUrl(new URL('../src/builder-refusal.ts',import.meta.url)));
const op={tenant:'default',user:'alice',role:'ADMIN'},sid='1'.repeat(64),tid='2'.repeat(32),requestId='original';
const native={native_protocol:'builder-qwen-native-functions-v3',native_template_sha256:'d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4',native_data_encoding:'json-reversible-angle-escapes-v1',native_compiler_digest:'bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696'};
const resources={planner_manifest_digest:'7ce293def6629910b82019a8441580939162ce3142a7659fd999d3890e163a54',planner_resource_contract_digest:'80d0b27b8b7b129a8b6075cfc5d5be954c760d6b8dd460c2574cd23aba4872c1'};
const anchor=()=>({session_id:sid,turn_id:tid,turn_request_id:requestId,tenant_id:op.tenant,user_id:op.user,target_agent_id:'target',target_version:'1',run_id:'run_'+'3'.repeat(32),definition_digest:'a'.repeat(64),agent_version:'managed-builder-v16',planning_policy:'builder-managed-tool-decision-v24'});
const preview=()=>({protocol:'builder-cancelled-stop-preview-v1',scope:{...anchor(),...resources,...native},turn_state:'cancelled',status:'verified_current_read',runtime_state:'working',eligible:true,basis_digest:'d'.repeat(64),authorizes_new_run:false,inference_physically_stopped:false});
function refusal(){
 const m={run_id:anchor().run_id,definition_digest:anchor().definition_digest,session_revision:2,agent_version:anchor().agent_version,planning_policy:anchor().planning_policy,baseline_digest:'e'.repeat(64),planner_input_digest:'f'.repeat(64),...resources,...native};
 const e={scope_id:'0'.repeat(64),tenant_id:op.tenant,subject:'human:alice',input_digest:m.planner_input_digest,definition_digest:m.definition_digest,run_id:m.run_id,planning_policy:m.planning_policy,fresh_inference:true,postprocessing_repair:false,executes_actions:false,managed_native_calls:1,context_origin:'managed_run_tool_observations',native_evidence_digests:['1'.repeat(64)],native_grammar_sampling:true,sampling_format:'gbnf-v1',tool_catalog_version:'builder-managed-tool-catalog-v12',tool_catalog_digest:'d0a5ff98ef2e9c5b9eccdede5fb244ea63742687ac294a87683020bedcf12172',tool_catalog_bound:true,execution_choice_version:'builder-observed-execution-choices-v5',execution_choice_contract_digest:'189dc3ff54db2a3951176de3b1438cd85027699c4584a0970d9511bb6aa62fa8',execution_choice_bound:true,planner_resource_bound:true,...resources,...native,native_protocol_bound:true,raw_mapping_bound:true,trajectory_bound:true,refusal_reason_code:'CROSS_TENANT_REQUEST',refusal_reason_origin:'native_model_decision',refusal_is_authorization:false};
 return {id:tid,request_id:requestId,state:'completed',input:{request_id:requestId,message:'synthetic',planning_mode:'managed-runtime-v1',planner_input:{message:'synthetic'},managed_run:m},result:{protocol:'builder-plan-v1',decision:'refuse',draft:null,question:null,evidence:e}};
}
const context={operator:op,sessionId:sid,turnId:tid,requestId};
test('V16 first fresh preview pins resource2 plus native4 even when process has no pins',()=>{
 const a=anchor(),p=stop.parseStopPreview(preview(),a,op);
 assert.deepEqual(stop.resourcePins(p),{...resources,...native});
 const ticket=stop.issueStopTicket(p,a,op,1000);
 const result=stop.takeStopTicket(ticket,a,op,op,1100,true,true);
 assert.deepEqual(result.body,{confirmed:true,run_id:a.run_id,definition_digest:a.definition_digest,basis_digest:p.basis_digest});
 assert.equal(result.consumed.consumed,true);assert.equal(p.inference_physically_stopped,false);
});
test('V16 preview rejects every missing or changed native pin without legacy fallback',()=>{
 for(const key of Object.keys(native)){
  let p=preview();delete p.scope[key];assert.throws(()=>stop.parseStopPreview(p,anchor(),op));
  p=preview();p.scope[key]='0'.repeat(64);assert.throws(()=>stop.parseStopPreview(p,anchor(),op));
 }
 assert.throws(()=>stop.parseStopPreview(preview(),anchor(),op,resources));
 const p=preview();p.scope.agent_version='managed-builder-v13';p.scope.planning_policy='builder-managed-tool-decision-v21';
 assert.throws(()=>stop.parseStopPreview(p,{...anchor(),agent_version:p.scope.agent_version,planning_policy:p.scope.planning_policy},op));
});
test('new native preview preserves identity fresh human token and unknown rules',()=>{
 const p=preview();p.status='unknown';p.runtime_state=null;p.eligible=false;
 assert.equal(stop.issueStopTicket(stop.parseStopPreview(p,anchor(),op),anchor(),op,1000),null);
 const t=stop.issueStopTicket(stop.parseStopPreview(preview(),anchor(),op),anchor(),op,1000);
 assert.throws(()=>stop.takeStopTicket(t,anchor(),op,op,1001,true,false));
 assert.throws(()=>stop.takeStopTicket(t,anchor(),op,{...op,user:'bob'},1001,true,true));
 assert.throws(()=>stop.parseStopPreview(preview(),{...anchor(),agent_version:'managed-builder-v17',planning_policy:'builder-managed-tool-decision-v25'},op));
});
test('V16 refusal explains model opinion with exact native proof and no authorization',()=>{
 const result=nativeModelRefusal(refusal(),context);
 assert.equal(result.code,'CROSS_TENANT_REQUEST');assert.equal(result.isAuthorization,false);assert.match(result.text,/模型判断/);assert.match(result.text,/不会改变当前权限/);
});
test('native refusal rejects mixed legacy flags raw mapping gaps wrong pins and other actor',()=>{
 for(const [key,value] of [['native_schema_sampling',true],['sampling_and_validation_bound',true],['raw_mapping_bound',false],['trajectory_bound',0],['native_protocol','legacy'],['native_compiler_digest','0'.repeat(64)],['input_digest','0'.repeat(64)]]){
  const r=refusal();r.result.evidence[key]=value;assert.equal(nativeModelRefusal(r,context),null);
 }
 for(const key of Object.keys(native)){const r=refusal();delete r.input.managed_run[key];assert.equal(nativeModelRefusal(r,context),null);}
 assert.equal(nativeModelRefusal(refusal(),{...context,operator:{...op,tenant:'foreign'}}),null);
});
