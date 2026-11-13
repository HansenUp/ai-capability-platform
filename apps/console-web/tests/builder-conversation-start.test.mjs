import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseConversationStart,parseStartRecovery}=await import(moduleUrl(new URL('../src/builder-conversation-start.ts',import.meta.url)));
const op={user:'alice',tenant:'default',role:'ADMIN'},uuid='11111111-1111-4111-8111-111111111111',sid='a'.repeat(64),agent='agent-'+sid.slice(0,32),message='为新员工创建答疑Agent。';
const turn=(change={})=>({id:'turn-1',request_id:'start-'+uuid,state:'completed',input:{request_id:'start-'+uuid,message,expected_revision:0},result:{decision:'clarify',question:'主要回答哪方面问题？'},created_at:'2026-11-07T13:00:00+00:00',...change});
const result=(change={})=>({protocol:'builder-conversation-start-v1',request_id:uuid,session_id:sid,tenant_id:'default',user_id:'alice',agent_id:agent,version:'1',state:'completed',session:{id:sid,agent_id:agent,version:'1',revision:1},turn:turn(),replayed:false,...change});
test('仅采用原UUID/当前tenant-user的服务端会话，不以返回ID代替scope检查',()=>{
 assert.equal(parseConversationStart(result(),op,uuid,message).sessionId,sid);
 for(const change of [{tenant_id:'other'},{user_id:'other'},{request_id:'22222222-2222-4222-8222-222222222222'},{protocol:'old'}])assert.throws(()=>parseConversationStart(result(change),op,uuid,message));
});
test('服务端派生target必须与SHA会话namespace/会话正文一致，不接受模型指定target',()=>{
 for(const change of [{agent_id:'admin-agent'},{agent_id:'agent-'+uuid.replaceAll('-','')},{version:'2'},{session:{id:sid,agent_id:'other',version:'1',revision:1}},{session_id:'bad'}])assert.throws(()=>parseConversationStart(result(change),op,uuid));
});
test('规划turn须同start前缀/新建基线和原需求，不能套用其他已完成结果',()=>{
 assert.throws(()=>parseConversationStart(result({turn:turn({request_id:uuid,input:{request_id:uuid,message,expected_revision:0}})}),op,uuid,message));
 assert.throws(()=>parseConversationStart(result({turn:turn({input:{request_id:'start-'+uuid,message,expected_revision:1}})}),op,uuid,message));
 assert.throws(()=>parseConversationStart(result(),op,uuid,'different intent'));
});
test('模型failed和取消仍可有真实session，但不能与completed/unknown外层互相矛盾',()=>{
 assert.equal(parseConversationStart(result({state:'failed',turn:turn({state:'failed',result:{decision:'unavailable'}})}),op,uuid).state,'failed');
 assert.equal(parseConversationStart(result({state:'failed',turn:turn({state:'cancelled',result:null})}),op,uuid).turn.state,'cancelled');
 assert.throws(()=>parseConversationStart(result({turn:null}),op,uuid));assert.throws(()=>parseConversationStart(result({state:'failed',turn:null}),op,uuid));assert.throws(()=>parseConversationStart(result({state:'planning'}),op,uuid));
 assert.equal(parseConversationStart(result({state:'unknown',turn:null}),op,uuid).sessionId,sid);
});
test('恢复存储只保存最小UUID，不把消息、token或伪结果带入新身份',()=>{
 assert.deepEqual(parseStartRecovery({request_id:uuid,message:'private',token:'private',session_id:'model-says-success'}),{request_id:uuid});
 for(const raw of [null,[],{}, {request_id:'bad'}])assert.equal(parseStartRecovery(raw),null);
});
