import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseConversationHistory,parseConversationTurn,turnIsActive}=await import(moduleUrl(new URL('../src/builder-conversation.ts',import.meta.url)));
const op={user:'alice',tenant:'default',role:'ADMIN'};
const turn=(change={})=>({id:'turn-1',request_id:'request-1',state:'completed',input:{request_id:'request-1',message:'公开合成需求',expected_revision:0,baseline:{private:'not projected'}},result:{decision:'clarify',question:'需要面向哪类用户？'},created_at:'2026-11-07T13:00:00+00:00',...change});
const history=(change={})=>({protocol:'builder-conversation-v1',session_id:'session-1',tenant_id:'default',user_id:'alice',turns:[turn()],complete:true,...change});
test('只采用当前会话/身份/租户的持久对话；拒绝时不披露配置正文',()=>{
 for(const change of [{session_id:'other'},{tenant_id:'other'},{user_id:'other'},{protocol:'old'}])assert.throws(()=>parseConversationHistory(history(change),'session-1',op),e=>!e.message.includes('private'));
 const parsed=parseConversationHistory(history(),'session-1',op);assert.equal(parsed.turns[0].result.question,'需要面向哪类用户？');assert.ok(!JSON.stringify(parsed).includes('private'));
});
test('模型声称已保存不能替代服务端待确认action绑定',()=>{
 assert.throws(()=>parseConversationTurn(turn({result:{decision:'propose',question:'已经保存'}})));
 assert.equal(parseConversationTurn(turn({result:{decision:'propose',proposal_action_id:'server-action-1'}})).result.proposal_action_id,'server-action-1');
});
test('完成回执不能为空或不可用，失败回执不能夹带可采用提案',()=>{
 for(const value of [turn({result:null}),turn({result:{decision:'unavailable'}}),turn({state:'failed',result:{decision:'propose',proposal_action_id:'fake'}})])assert.throws(()=>parseConversationTurn(value));
 assert.equal(parseConversationTurn(turn({state:'failed',result:{decision:'unavailable',reason:'模型未准入'}})).state,'failed');
});
test('严格revision和request绑定，不能以字符串/布尔/错请求解除未知',()=>{
 for(const revision of [true,'0',-1,1.5,Number.MAX_SAFE_INTEGER+1])assert.throws(()=>parseConversationTurn(turn({input:{request_id:'request-1',message:'公开合成需求',expected_revision:revision}})));
 assert.throws(()=>parseConversationTurn(turn({input:{request_id:'other',message:'公开合成需求',expected_revision:0}})));
});
test('planning和unknown保持活动，cancelled仅代表逻辑终态',()=>{
 for(const state of ['planning','unknown'])assert.equal(turnIsActive(parseConversationTurn(turn({state,result:null}))),true);
 assert.equal(turnIsActive(parseConversationTurn(turn({state:'cancelled',result:null}))),false);
});
test('重复回执、坏时间、空澄清和无完整性标记均失败关闭',()=>{
 assert.throws(()=>parseConversationHistory(history({turns:[turn(),turn()]}),'session-1',op));
 assert.throws(()=>parseConversationTurn(turn({created_at:'not a time'})));
 assert.throws(()=>parseConversationTurn(turn({result:{decision:'clarify',question:''}})));
 assert.throws(()=>parseConversationHistory(history({complete:undefined}),'session-1',op));
 assert.equal(parseConversationHistory(history({complete:false}),'session-1',op).complete,false);
});
