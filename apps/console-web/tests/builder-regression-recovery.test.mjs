import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {builderRegressionRecovery}=await import(moduleUrl(new URL('../src/builder-regression.ts',import.meta.url)));
const op={tenant:'default',user:'alice',role:'ADMIN'},scope={agentId:'agent',version:'1'},request='11111111-1111-4111-8111-111111111111',dataset='22222222-2222-4222-8222-222222222222',rid='33333333-3333-4333-8333-333333333333',hash='a'.repeat(64);
const original={request_id:request,dataset_id:dataset,expected_config_digest:hash,consent:true,agent_id:'agent',agent_version:'1'};
const state=(change={})=>({protocol:'builder-regression-recovery-v1',session_id:'session',tenant_id:'default',user_id:'alice',agent_id:'agent',agent_version:'1',request_id:request,request_digest:hash,original_request:original,status:'unknown',value:null,no_effect:false,can_start_new:false,authorizes_publication:false,...change});
const receipt=(binding={})=>({regression_id:rid,status:'EXECUTING',revision:1,binding:{tenant_id:'default',owner:'human:alice',agent_id:'agent',agent_version:'1',dataset_id:dataset,config_digest:hash,...binding},children:[],summary:{},created_at:'2026-11-09T00:00:00+00:00'});
const parse=r=>builderRegressionRecovery(r,op,'session',scope);
test('服务端未知引用恢复为最小只读pending，不使用任何浏览器存储',()=>{
 assert.deepEqual(parse(state()),{pending:{kind:'regression',request_id:request,dataset_id:dataset,config_digest:hash,regression_id:null,capture_id:null},receipt:null});
 assert.equal(parse(undefined),null);
});
test('无原请求只接受完整明确空状态，未知不能带成功正文或允许重发',()=>{
 assert.deepEqual(parse(state({status:'no_request',request_id:null,request_digest:null,original_request:null,can_start_new:true})),{pending:null,receipt:null});
 for(const change of [{can_start_new:true},{value:receipt()},{no_effect:true},{authorizes_publication:true},{status:'success'},{request_digest:'short'}])assert.throws(()=>parse(state(change)));
});
test('身份/会话/目标与原请求typed字段不能从服务端引用偷换',()=>{
 for(const change of [{tenant_id:'other'},{user_id:'bob'},{session_id:'other'},{agent_version:'2'},{agent_id:'other'},{original_request:{...original,agent_version:'2'}},{original_request:{...original,consent:false}},{original_request:{...original,token:'secret'}},{original_request:{...original,dataset_id:null}}])assert.throws(()=>parse(state(change)));
});
test('真实读取回执须与原请求数据集和配置一致，EXECUTING仍由原状态机锁写',()=>{
 const r=receipt();assert.deepEqual(parse(state({status:'verified_current_read',can_start_new:false,value:r})),{pending:null,receipt:r});
 for(const binding of [{dataset_id:rid},{config_digest:'b'.repeat(64)},{owner:'human:bob'},{agent_version:'2'}])assert.throws(()=>parse(state({status:'verified_current_read',can_start_new:true,value:receipt(binding)})));
 assert.throws(()=>parse(state({status:'verified_current_read',can_start_new:true,value:r})));
 const done={...r,status:'COMPLETED'};assert.equal(parse(state({status:'verified_current_read',can_start_new:true,value:done})).receipt.status,'COMPLETED');
});
