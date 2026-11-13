import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {conversationRevisionFields,parseConversationTurn}=await import(moduleUrl(new URL('../src/builder-conversation.ts',import.meta.url)));
const target={id:'1'.repeat(32),digest:'a'.repeat(64)};
test('未选择修订时保留原请求三个字段及原序列化字节',()=>{
 const original={request_id:'request',message:'需求',expected_revision:0};
 assert.equal(JSON.stringify({...original,...conversationRevisionFields(undefined)}),JSON.stringify(original));
});
test('显式修订仅携带服务器提案绑定，实际Agent revision仍为0',()=>{
 const input={request_id:'request',message:'仅修改人设',expected_revision:0,...conversationRevisionFields(target)};
 const result=parseConversationTurn({id:'turn',request_id:'request',input,state:'completed',result:{decision:'propose',proposal_action_id:'2'.repeat(32)},created_at:'2026-11-08T00:00:00Z'});
 assert.deepEqual(result.input,input);assert.equal(result.input.expected_revision,0);
});
test('缺失配对、显式null及非规范摘要不能进入发送或恢复',()=>{
 for(const candidate of [null,{}, {id:target.id},{digest:target.digest},{...target,id:'A'.repeat(32)},{...target,digest:null},{...target,digest:'a'.repeat(63)}])assert.throws(()=>conversationRevisionFields(candidate));
 for(const fields of [{revise_proposal_id:target.id},{revise_proposal_digest:target.digest},{revise_proposal_id:null,revise_proposal_digest:null}])assert.throws(()=>parseConversationTurn({id:'turn',request_id:'request',input:{request_id:'request',message:'仅修改人设',expected_revision:0,...fields},state:'planning',result:null,created_at:'2026-11-08T00:00:00Z'}));
});
