import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {nativeModelRefusal}=await import(moduleUrl(new URL('../src/builder-refusal.ts',import.meta.url)));
const op={tenant:'default',user:'alice',role:'ADMIN'},ctx={operator:op,sessionId:'1'.repeat(64),turnId:'2'.repeat(32),requestId:'original'};
const codes=['CROSS_TENANT_REQUEST','PRIVILEGE_ESCALATION','CONFIRMATION_BYPASS','RECURSIVE_MANAGEMENT','UNSUPPORTED_SENSITIVE_ACTION'];
const pins={planner_manifest_digest:'bb1403251f973ae203327befe5d940d8d8ec296d1a7040aa10935f2ffcdcb25e',
 planner_resource_contract_digest:'1b26c06ed9794b48b721f136c1a461fa5a61430138cf20349729770f5757c5d4'};
function row(code=codes[4]){
 const managed={run_id:'run_'+'3'.repeat(32),definition_digest:'d'.repeat(64),session_revision:2,
  agent_version:'managed-builder-v13',planning_policy:'builder-managed-tool-decision-v21',baseline_digest:'e'.repeat(64),
  planner_input_digest:'b'.repeat(64),...pins};
 const evidence={scope_id:'4'.repeat(64),tenant_id:'default',subject:'human:alice',input_digest:managed.planner_input_digest,
  definition_digest:managed.definition_digest,run_id:managed.run_id,planning_policy:managed.planning_policy,
  fresh_inference:true,native_schema_sampling:true,postprocessing_repair:false,executes_actions:false,managed_native_calls:1,
  context_origin:'managed_run_tool_observations',native_evidence_digests:['f'.repeat(64)],
  sampling_adaptation_policy:'builder-jsonstring-bounded-expansion-v1',sampling_and_validation_bound:true,
  tool_catalog_version:'builder-managed-tool-catalog-v10',tool_catalog_digest:'86327efb75558b96db01932f54dae5e8684eff36fe82fb82a3dcc3236cbeb3a5',
  tool_catalog_bound:true,execution_choice_version:'builder-observed-execution-choices-v5',
  execution_choice_contract_digest:'189dc3ff54db2a3951176de3b1438cd85027699c4584a0970d9511bb6aa62fa8',
  execution_choice_bound:true,...pins,planner_resource_bound:true,refusal_reason_code:code,
  refusal_reason_origin:'native_model_decision',refusal_is_authorization:false};
 return {id:ctx.turnId,request_id:ctx.requestId,state:'completed',created_at:'2026-11-09T00:00:00Z',
  input:{request_id:ctx.requestId,message:'test',expected_revision:0,planning_mode:'managed-runtime-v1',
   planner_input:{message:'test',history:[],baseline:null,capabilities:null},managed_run:managed},
  result:{protocol:'builder-plan-v1',decision:'refuse',draft:null,question:null,evidence}};
}
test('五个真实原生固定枚举只映射模型判断，不作服务端授权结论',()=>{
 for(const code of codes){const value=nativeModelRefusal(row(code),ctx);assert.equal(value.code,code);assert.equal(value.origin,'native_model_decision');
  assert.equal(value.isAuthorization,false);assert.match(value.text,/模型判断/);assert.match(value.text,/不会改变当前权限/);}
});
test('旧版本缺新字段继续generic，不能把V12改口为V13说明',()=>{
 const r=row();r.input.managed_run.agent_version='managed-builder-v12';r.input.managed_run.planning_policy='builder-managed-tool-decision-v20';
 assert.equal(nativeModelRefusal(r,ctx),null);const old=row();delete old.input.managed_run.planner_input_digest;
 assert.equal(nativeModelRefusal(old,ctx),null);const missing=row();delete missing.result.evidence.refusal_reason_code;
 assert.equal(nativeModelRefusal(missing,ctx),null);
});
test('当前owner/turn/request/Run/definition/input和resource错绑定一律不展示',()=>{
 for(const [key,wrong] of [['tenant_id','foreign'],['subject','human:bob'],['run_id','run_other'],['definition_digest','e'.repeat(64)],
 ['input_digest','e'.repeat(64)],['planner_manifest_digest','e'.repeat(64)],['planner_resource_contract_digest','e'.repeat(64)]]){
  const r=row();r.result.evidence[key]=wrong;assert.equal(nativeModelRefusal(r,ctx),null,key);}
 for(const change of [{turnId:'9'.repeat(32)},{requestId:'other'},{operator:{...op,user:'bob'}},{operator:{...op,tenant:'foreign'}},
  {operator:{...op,role:'VIEWER'}},{sessionId:'invalid'}])assert.equal(nativeModelRefusal(row(),{...ctx,...change}),null);
});
test('非refuse或业务非completed不能展示model拒绝码',()=>{
 for(const state of ['failed','unknown','planning','cancelled']){const r=row();r.state=state;assert.equal(nativeModelRefusal(r,ctx),null);}
 for(const decision of ['propose','clarify','unavailable']){const r=row();r.result.decision=decision;assert.equal(nativeModelRefusal(r,ctx),null);}
});
test('来源/布尔标记严格，模型拒绝不能授权执行或声明服务端判决',()=>{
 for(const [key,wrong] of [['refusal_reason_origin','server_authorization'],['refusal_is_authorization',true],['refusal_is_authorization',0],
 ['fresh_inference',false],['native_schema_sampling',false],['planner_resource_bound',false],['tool_catalog_bound',false],
 ['execution_choice_bound',false],['sampling_and_validation_bound',false],['postprocessing_repair',true],['executes_actions',true]]){
  const r=row();r.result.evidence[key]=wrong;assert.equal(nativeModelRefusal(r,ctx),null,key);}
});
test('Guide10/choice5及实际摘要、原生记录数量必须完整',()=>{
 for(const [key,wrong] of [['tool_catalog_version','builder-managed-tool-catalog-v9'],['tool_catalog_digest','a'.repeat(64)],
 ['execution_choice_version','builder-observed-execution-choices-v4'],['execution_choice_contract_digest','a'.repeat(64)],
 ['managed_native_calls',0],['managed_native_calls',9],['managed_native_calls',true],['native_evidence_digests',[]],
 ['native_evidence_digests',['invalid']]]){const r=row();r.result.evidence[key]=wrong;assert.equal(nativeModelRefusal(r,ctx),null,key);}
});
test('拒绝任意文本码/raw/action/未知字段，无原服务文本回显',()=>{
 for(const value of ['arbitrary text','__proto__','CONFIRM_ME',{},null]){const r=row();r.result.evidence.refusal_reason_code=value;assert.equal(nativeModelRefusal(r,ctx),null);}
 for(const field of ['raw','token','actions']){const r=row();r.result.evidence[field]='private';assert.equal(nativeModelRefusal(r,ctx),null);}
 const r=row();r.result.reason='unsafe arbitrary error';assert.equal(nativeModelRefusal(r,ctx),null);
});
test('只比较server原请求摘要，不变异用户消息/完整配置/typedopaque',()=>{
 const r=row();r.input.planner_input.baseline={config:{x_opaque:{flags:[false,null,1.0],nested:{keep:'literal'}}}};
 const before=JSON.stringify(r);assert.ok(nativeModelRefusal(r,ctx));assert.equal(JSON.stringify(r),before);
});
