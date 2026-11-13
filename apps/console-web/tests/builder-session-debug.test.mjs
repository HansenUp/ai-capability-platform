import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseBuilderDebugSource,parseBuilderDebugAttempt,parseBuilderDebugActive}=await import(moduleUrl(new URL('../src/builder-session-debug.ts',import.meta.url)));
const target={agentId:'draft',version:'1'},digest='a'.repeat(64),id='11111111-1111-4111-8111-111111111111';
const attempt=()=>({protocol:'isolated-draft-debug-v1',attempt_id:id,debug_id:'debug_123456',source_agent:'draft',source_version:'1',snapshot_digest:digest,fingerprint:'b'.repeat(64),status:'PREPARED',revision:1,acknowledged:false,execution_mode:'local_real',formal_run:false,execution_started_at:null,result:null});
const source=()=>({protocol:'builder-debug-source-v1',agent_id:'draft',version:'1',attempt_scope:'signed_human_and_target',snapshot_digest:digest,snapshot:{agent_id:'draft',version:'1',system_prompt:'公开人设',model_alias:'default-chat',harness:'mock',config:{extension:{keep:true}}}});
const active=(change={})=>({protocol:'builder-debug-active-v1',agent_id:'draft',version:'1',attempt_scope:'signed_human_and_target',busy_other_target:false,active:attempt(),...change});
test('新source必须绑定当前target、实际snapshot与有限合法摘要',()=>{
 assert.equal(parseBuilderDebugSource(source(),target).snapshot.config.extension.keep,true);
 for(const change of [{agent_id:'other'},{version:'2'},{attempt_scope:'session_exclusive'},{snapshot_digest:'bad'},{snapshot:{...source().snapshot,agent_id:'other'}}])assert.throws(()=>parseBuilderDebugSource({...source(),...change},target));
});
test('不能读取其他target或同target但不同UUID的调试回执',()=>{
 assert.equal(parseBuilderDebugAttempt(attempt(),target,id).attempt_id,id);
 assert.throws(()=>parseBuilderDebugAttempt({...attempt(),source_agent:'other'},target));
 assert.throws(()=>parseBuilderDebugAttempt(attempt(),target,'22222222-2222-4222-8222-222222222222'));
});
test('其他目标的全局锁不能夹带其回执，当前目标锁保持不可新登记',()=>{
 assert.deepEqual(parseBuilderDebugActive(active({busy_other_target:true,active:null}),target),{active:null,previous:null,busyOther:true});
 assert.throws(()=>parseBuilderDebugActive(active({busy_other_target:true}),target));
 assert.throws(()=>parseBuilderDebugActive(active({active:{...attempt(),source_version:'2'}}),target));
 assert.equal(parseBuilderDebugActive(active(),target).active.acknowledged,false);
 assert.equal(parseBuilderDebugActive(active({active:null,previous_attempt:{...attempt(),acknowledged:true}}),target).previous.acknowledged,true);
 assert.throws(()=>parseBuilderDebugActive(active({active:null,previous_attempt:{...attempt(),source_agent:'other'}}),target));
});
test('实际执行沿用既有严格边界，不能把formal Run或有副作用结果当隔离回执',()=>{
 assert.throws(()=>parseBuilderDebugAttempt({...attempt(),formal_run:true},target));
 assert.throws(()=>parseBuilderDebugAttempt({...attempt(),status:'COMMITTED',result:{external_effect:true}},target));
 assert.throws(()=>parseBuilderDebugAttempt({...attempt(),revision:'1'},target));
});
