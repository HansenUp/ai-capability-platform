import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {builderDataset,builderCompatibility,builderRegression,builderReport,builderQualityReference,builderQualityPending}=await import(moduleUrl(new URL('../src/builder-regression.ts',import.meta.url)));
const op={user:'alice',tenant:'default',role:'ADMIN'},scope={agentId:'agent',version:'1'},id='11111111-1111-4111-8111-111111111111',rid='22222222-2222-4222-8222-222222222222',cid='33333333-3333-4333-8333-333333333333',hash='a'.repeat(64);
const dataset=(change={})=>({dataset_id:id,agent_id:'agent',owner:'human:alice',state:'frozen',revision:2,name:'公开评测集',capture_ids:[cid],dataset_digest:hash,created_at:'2026-11-07T13:00:00+00:00',...change});
const binding=(change={})=>({tenant_id:'default',owner:'human:alice',agent_id:'agent',agent_version:'1',dataset_id:id,dataset_revision:2,dataset_digest:hash,config_digest:'b'.repeat(64),...change});
const regression=(change={})=>({regression_id:rid,status:'COMPLETED',revision:2,binding:binding(),children:[],summary:{},created_at:'2026-11-07T13:00:00+00:00',...change});
const compatibility=(change={})=>({schema:'quality-dataset-compatibility-v1',dataset_id:id,agent_id:'agent',agent_version:'1',dataset_digest:hash,config_digest:'b'.repeat(64),snapshot_digest:'c'.repeat(64),policy_digest:'d'.repeat(64),status:'ready',compatible:true,case_count:1,compatible_cases:1,reason_codes:[],cases:[{case_id:cid,compatible:true,reason_codes:[]}],next_action:'run_regression',...change});
const report=(change={})=>({report_id:'quality:'+rid,source:'runtime-quality-v1',regression_id:rid,status:'COMPLETED',selected_count:1,verified_count:1,passed_count:1,pass_rate:1,publish_eligible:true,reasons:[],binding:binding(),policy:{},...change});
test('数据集须当前所有者/Agent和原请求ID，用例绑定不能偷换',()=>{
 assert.equal(builderDataset(dataset(),op,scope,id,cid).state,'frozen');
 for(const change of [{owner:'human:bob'},{agent_id:'other'},{dataset_id:rid},{capture_ids:[rid]}])assert.throws(()=>builderDataset(dataset(change),op,scope,id,cid));
});
test('兼容性必须同冻结集/当前版本，不能借旧版本ready结果启动回归',()=>{
 assert.equal(builderCompatibility(compatibility(),dataset(),scope).config_digest,'b'.repeat(64));
 for(const change of [{dataset_digest:'e'.repeat(64)},{agent_version:'2'},{dataset_id:rid}])assert.throws(()=>builderCompatibility(compatibility(change),dataset(),scope));
 assert.throws(()=>builderCompatibility(compatibility(),dataset({state:'draft',dataset_digest:null}),scope));
});
test('回归回执重验tenant/owner/版本/数据集revision及实际候选digest',()=>{
 assert.equal(builderRegression(regression(),op,scope,dataset(),'b'.repeat(64),rid).regression_id,rid);
 for(const change of [{tenant_id:'other'},{owner:'human:bob'},{agent_version:'2'},{dataset_revision:1},{config_digest:'e'.repeat(64)}])assert.throws(()=>builderRegression(regression({binding:binding(change)}),op,scope,dataset(),'b'.repeat(64),rid));
 assert.throws(()=>builderRegression(regression({status:'MODEL_SAYS_SUCCESS'}),op,scope,dataset()));
});
test('发布报告须实际新regression与冻结分母，unknown不能自称publish_eligible',()=>{
 assert.equal(builderReport(report(),op,scope,dataset(),regression()).publish_eligible,true);
 for(const change of [{binding:binding({owner:'human:bob'})},{regression_id:id,report_id:'quality:'+id},{binding:binding({dataset_revision:1})},{status:'UNKNOWN'}])assert.throws(()=>builderReport(report(change),op,scope,dataset(),regression()));
 assert.equal(builderReport(report({status:'UNKNOWN',verified_count:0,passed_count:0,pass_rate:null,publish_eligible:false}),op,scope,dataset(),regression()).publish_eligible,false);
});
test('书签ID和实际回执ID必须一致，不可见pointer不能冒充成功数据集',()=>{
 const state=(ref)=>({protocol:'builder-quality-state-v1',session_id:'session',tenant_id:'default',user_id:'alice',bookmark_is_receipt:false,references:{dataset:ref}});
 assert.equal(builderQualityReference(state({status:'verified_current_read',reference_id:id,value:dataset()}),op,'session','dataset').dataset_id,id);
 assert.throws(()=>builderQualityReference(state({status:'verified_current_read',reference_id:rid,value:dataset()}),op,'session','dataset'));
 assert.throws(()=>builderQualityReference(state({status:'unavailable',reference_id:id,value:dataset()}),op,'session','dataset'));
});
test('未知恢复仅保存动作/UUID/实际摘要，不接受任意恢复path或缺绑定',()=>{
 const value={kind:'regression',request_id:rid,dataset_id:id,config_digest:hash,regression_id:null,capture_id:null};
 assert.deepEqual(builderQualityPending({...value,path:'/admin/override',token:'private',input:'private'}),value);
 assert.equal(builderQualityPending({...value,dataset_id:null}),null);assert.equal(builderQualityPending({...value,config_digest:null}),null);assert.equal(builderQualityPending({...value,request_id:'not-a-uuid'}),null);
});
