import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {builderQualitySource,builderQualityPreview,builderQualityCapture,builderCaptureIntent,builderQualityStateCapture}=await import(moduleUrl(new URL('../src/builder-quality.ts',import.meta.url)));
const scope={agentId:'agent',version:'1',runId:'run_'+'a'.repeat(20)},hash='a'.repeat(64),uuid='11111111-1111-4111-8111-111111111111';
const source=()=>({run_id:scope.runId,agent_id:'agent',agent_version:'1',state:'completed',last_seq:12});
const preview=()=>({run_id:scope.runId,preview_digest:hash,source_digest:'b'.repeat(64),source_last_seq:12,redaction_policy_version:'synthetic-redact-v1',fields:['input','output'],input:'公开输入',expected_output:'公开答案',warnings:[]});
const intent={request_id:uuid,run_id:scope.runId,preview_digest:hash};
const capture=()=>({capture_id:uuid,agent_id:'agent',source_run_id:scope.runId,input:'公开输入',expected_output:'公开答案',preview_digest:hash});
test('必须是当前会话的已完成实际Run且在明确捕获预算内',()=>{
 assert.equal(builderQualitySource(source(),scope).last_seq,12);
 for(const change of [{agent_id:'other'},{agent_version:'2'},{run_id:'debug_123'},{state:'working'},{last_seq:2001}])assert.throws(()=>builderQualitySource({...source(),...change},scope));
});
test('脱敏预览不能换Run/事件或静默增减用户选择的字段',()=>{
 assert.equal(builderQualityPreview(preview(),source(),['output','input']).input,'公开输入');
 for(const change of [{run_id:'other'},{source_last_seq:13},{fields:['input']},{fields:['input','input']}])assert.throws(()=>builderQualityPreview({...preview(),...change},source(),['input','output']));
});
test('实际固化回执须绑定原Run/agent/preview，不接受模型成功声明',()=>{
 assert.equal(builderQualityCapture(capture(),scope,intent).capture_id,uuid);
 for(const change of [{source_run_id:'other'},{agent_id:'other'},{preview_digest:'b'.repeat(64)},{capture_id:'model-says-success'}])assert.throws(()=>builderQualityCapture({...capture(),...change},scope,intent));
});
test('浏览器恢复记录只投影最小请求绑定，不携带凭据且不能跨Run采用',()=>{
 assert.deepEqual(builderCaptureIntent({...intent,token:'private',input:'private'},scope.runId),intent);
 assert.equal(builderCaptureIntent({...intent,run_id:'other'},scope.runId),null);assert.equal(builderCaptureIntent({...intent,request_id:'bad'},scope.runId),null);
});
test('服务端书签须当前身份重读实际回执，pointer和unavailable不授成功',()=>{
 const op={user:'alice',tenant:'default',role:'ADMIN'};
 const state=(reference)=>({protocol:'builder-quality-state-v1',session_id:'session',tenant_id:'default',user_id:'alice',bookmark_is_receipt:false,references:{capture:reference}});
 assert.equal(builderQualityStateCapture(state({status:'verified_current_read',reference_id:uuid,value:capture()}),op,'session',scope).capture.capture_id,uuid);
 assert.equal(builderQualityStateCapture(state({status:'no_bookmark',value:null}),op,'session',scope),null);
 assert.throws(()=>builderQualityStateCapture(state({status:'unavailable',reference_id:uuid,value:capture()}),op,'session',scope));
 assert.throws(()=>builderQualityStateCapture({...state({status:'verified_current_read',reference_id:uuid,value:capture()}),tenant_id:'other'},op,'session',scope));
});
