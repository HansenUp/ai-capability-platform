import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {approvalInboxPage}=await import(moduleUrl(new URL('../src/approval-inbox.ts',import.meta.url)));
const row={run_id:'run-a',agent_id:'agent-a',state:'auth-required'};
test('审批目录保留最小定位字段，不在页面队列保留额外输入和参数',()=>assert.deepEqual(approvalInboxPage({items:[{...row,input:'private',payload:{token:'secret'}}],next_cursor:null}),{items:[row],next_cursor:null}));
test('审批目录允许真实空页和不含条目的下一页，不推断全租户数量',()=>{assert.deepEqual(approvalInboxPage({items:[],next_cursor:null}),{items:[],next_cursor:null});assert.equal(approvalInboxPage({items:[],next_cursor:'opaque'}).next_cursor,'opaque');});
for(const [name,value] of [['wrong state',{items:[{...row,state:'completed'}],next_cursor:null}],['duplicate',{items:[row,row],next_cursor:null}],['missing cursor',{items:[row]}],['invalid cursor',{items:[row],next_cursor:''}],['too many',{items:Array.from({length:21},(_,i)=>({...row,run_id:'r'+i})),next_cursor:null}],['missing run',{items:[{...row,run_id:''}],next_cursor:null}],['invalid entry',{items:[null],next_cursor:null}]])test('审批目录拒绝'+name,()=>assert.throws(()=>approvalInboxPage(value)));
test('审批目录拒绝不前进的游标，阻止无效重复翻页',()=>assert.throws(()=>approvalInboxPage({items:[row],next_cursor:'same'},'same')));
