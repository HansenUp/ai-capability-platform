import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseConversationStart,parseStartRecovery,canOpenConversationStart,canAutoHandoffConversationStart}=await import(moduleUrl(new URL('../src/builder-conversation-start.ts',import.meta.url)));
const op={user:'alice',tenant:'default',role:'ADMIN'},rid='11111111-1111-4111-8111-111111111111',sid='a'.repeat(64),agent='agent-'+sid.slice(0,32),message='为公开合成人群创建助手。';
function envelope(protocol='builder-semantic-extract-v6'){
 const turn={id:'original-turn',request_id:'start-'+rid,state:'completed',input_digest:'b'.repeat(64),input:{request_id:'start-'+rid,message,expected_revision:0,semantic_protocol:'builder-semantic-service-v1',semantic_extract_protocol:protocol},result:{decision:'clarify',question:'需要什么回答风格？'},semantic_preview:null};
 return {protocol:'builder-conversation-start-v1',request_id:rid,session_id:sid,tenant_id:op.tenant,user_id:op.user,agent_id:agent,version:'1',state:'completed',session:{id:sid,agent_id:agent,version:'1',revision:2},turn,replayed:false,planning_protocol:protocol};
}
test('新建v5/v6分支保留完整语义turn并无技术ID输入交接；不套legacy parser',()=>{
 for(const protocol of ['builder-semantic-extract-v5','builder-semantic-extract-v6','builder-semantic-extract-v7','builder-semantic-extract-v8','builder-semantic-extract-v9']){
  const raw=envelope(protocol),before=structuredClone(raw),parsed=parseConversationStart(raw,op,rid,message);
  assert.equal(parsed.planningProtocol,protocol);assert.equal(parsed.turn,null);assert.equal(parsed.semanticTurn.input_digest,raw.turn.input_digest);assert.equal(parsed.semanticTurn.result.question,raw.turn.result.question);assert.equal(canOpenConversationStart(parsed),true);assert.deepEqual(raw,before);
 }
});
test('首次响应丢失不猜协议，只接受服务端原start；已观察协议恢复禁止改版或降级',()=>{
 const raw=envelope();raw.state='unknown';raw.turn=null;
 assert.equal(parseConversationStart(raw,op,rid).planningProtocol,'builder-semantic-extract-v6');assert.equal(canOpenConversationStart(parseConversationStart(raw,op,rid)),false);
 assert.equal(parseConversationStart(raw,op,rid,undefined,undefined,'builder-semantic-extract-v6').state,'unknown');
 assert.throws(()=>parseConversationStart(raw,op,rid,undefined,undefined,'builder-semantic-extract-v5'));
 const old={...raw};delete old.planning_protocol;assert.throws(()=>parseConversationStart(old,op,rid,undefined,undefined,'builder-semantic-extract-v6'));
 assert.equal(parseConversationStart(old,op,rid).planningProtocol,undefined);
});
test('v6在途有原turn即可打开原会话，不代表规划完成或新授权',()=>{
 const raw=envelope();raw.state='planning';raw.turn.state='planning';raw.turn.result=null;
 const parsed=parseConversationStart(raw,op,rid,message);assert.equal(canOpenConversationStart(parsed),true);assert.equal(canAutoHandoffConversationStart(parsed),true);assert.equal(parsed.state,'planning');assert.equal(parsed.semanticTurn.result,null);
 raw.state='unknown';raw.turn.state='unknown';assert.equal(canOpenConversationStart(parseConversationStart(raw,op,rid)),true);
});
test('原请求/协议/新建基线/身份不匹配或缺envelope版本一律拒绝',()=>{
 for(const mutate of [r=>{r.turn.request_id='other';},r=>{r.turn.input.expected_revision=1;},r=>{r.turn.input.message='changed';},r=>{r.turn.input.semantic_extract_protocol='builder-semantic-extract-v5';},r=>{r.turn.input.planning_mode='managed-runtime-v1';},r=>{r.tenant_id='other';},r=>{r.planning_protocol='future';},r=>{delete r.planning_protocol;},r=>{r.agent_id='model-chosen';}]){const raw=envelope();mutate(raw);assert.throws(()=>parseConversationStart(raw,op,rid,message));}
 assert.throws(()=>parseConversationStart(envelope(),op,rid,message,'managed-runtime-v1'));
 assert.throws(()=>parseConversationStart(envelope(),op,rid,'/create model local-standalone-generation-v1'));
});
test('v6逻辑取消仍可显式打开，范围不假冒未创建Run/物理停止',()=>{
 const raw=envelope();raw.state='failed';raw.turn.state='cancelled';raw.turn.result={decision:'cancelled',logical_only:true,physical_stop_verified:false,creates_run:true,runtime_run_id:null,runtime_admission_status:'unknown'};
 const parsed=parseConversationStart(raw,op,rid,message);assert.equal(parsed.semanticTurn.state,'cancelled');assert.equal(canOpenConversationStart(parsed),true);assert.equal(canAutoHandoffConversationStart(parsed),false);
 assert.throws(()=>parseConversationStart({...raw,turn:{...raw.turn,result:{...raw.turn.result,creates_run:false}}},op,rid,message));
});
test('恢复只存最小request/protocol，不持久化原文token或模型声称的scope',()=>{
 const parsed=parseStartRecovery({request_id:rid,planning_protocol:'builder-semantic-extract-v6',message:'private',token:'secret',session_id:'other'});assert.deepEqual(parsed,{request_id:rid,planning_protocol:'builder-semantic-extract-v6'});
 assert.deepEqual(parseStartRecovery({request_id:rid}),{request_id:rid});assert.deepEqual(parseStartRecovery({request_id:rid,planning_mode:'managed-runtime-v1'}),{request_id:rid,planning_mode:'managed-runtime-v1'});
 for(const value of [{request_id:rid,planning_protocol:'future'},{request_id:rid,planning_mode:'managed-runtime-v1',planning_protocol:'builder-semantic-extract-v6'},{request_id:'bad',planning_protocol:'builder-semantic-extract-v6'}])assert.equal(parseStartRecovery(value),null);
});

test('只有start专属完整来源墓碑可证not_dispatched，不把generic失败/404当未派发',()=>{
 const raw=envelope();raw.state='failed';raw.turn.state='cancelled';Object.assign(raw.turn.input,{startup_zero_dispatch_v1:{protocol:'builder-semantic-startup-zero-dispatch-v1',request_id:rid,source_input_digest:raw.turn.input_digest},baseline:null,source_scope:{tenant_id:op.tenant,user_id:op.user,session_id:sid,agent_id:agent,version:'1',agent_revision:0,session_revision:2,baseline_digest:'74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b'}});raw.turn.result={decision:'cancelled',logical_only:true,physical_stop_verified:false,creates_run:false,runtime_run_id:null,runtime_admission_status:'not_dispatched'};
 const parsed=parseConversationStart(raw,op,rid,message);assert.equal(parsed.semanticTurn.result.runtime_admission_status,'not_dispatched');assert.equal(canAutoHandoffConversationStart(parsed),false);assert.equal(canOpenConversationStart(parsed),true);
 for(const mutate of [r=>{delete r.turn.input.source_scope;},r=>{r.turn.input.baseline={};},r=>{r.turn.input.source_scope.agent_revision=1;},r=>{r.turn.input.source_scope.tenant_id='foreign';},r=>{r.turn.input.semantic_managed_request_v1={run_id:'run_'+'a'.repeat(24)};},r=>{r.turn.result.runtime_admission_status='unknown';},r=>{r.turn.result.physical_stop_verified=true;},r=>{r.turn.state='failed';r.turn.result={decision:'unavailable'};}]){const value=structuredClone(raw);mutate(value);if(value.turn.state==='failed'){const failed=parseConversationStart(value,op,rid,message);assert.notEqual(failed.semanticTurn.result.runtime_admission_status,'not_dispatched');}else assert.throws(()=>parseConversationStart(value,op,rid,message));}
});

test('实际start本地结束等待handler保留pending/protocol，不换sequence或重新派发',async()=>{
 const {readFile}=await import('node:fs/promises');
 const {abortSemanticLocalWait}=await import(moduleUrl(new URL('../src/builder-semantic-intent.ts',import.meta.url)));
 const source=await readFile(new URL('../src/components/BuilderConversationStart.vue',import.meta.url),'utf8');
 const begin=source.indexOf('function endLocalWait()'),end=source.indexOf('function managedProposalReady',begin);assert.ok(begin>=0&&end>begin);
 const handlerSource=source.slice(begin,end),controller=new AbortController(),busy={value:true},localWaitEnded={value:false},pending={value:{request_id:rid,planning_protocol:'builder-semantic-extract-v6'}},remembered=[];
 const original=structuredClone(pending.value);
 const make=Function('abortSemanticLocalWait','controller','busy','localWaitEnded','pending','remember',`let sequence=7;${handlerSource};return {endLocalWait,getSequence:()=>sequence};`);
 const actual=make(abortSemanticLocalWait,controller,busy,localWaitEnded,pending,value=>{remembered.push(value);pending.value=value;});
 actual.endLocalWait();assert.equal(controller.signal.aborted,true);assert.equal(localWaitEnded.value,true);assert.equal(actual.getSequence(),7);assert.deepEqual(pending.value,original);assert.deepEqual(remembered,[]);assert.deepEqual(parseStartRecovery(pending.value),original);
 actual.endLocalWait();assert.deepEqual(pending.value,original);assert.equal(actual.getSequence(),7);
 assert.ok(source.includes('仅结束本地等待，原启动请求保持待核对；不证明Runtime或远端推理已停止。'));
});

test('v7直接新建与恢复继续显式绑定，不向旧v6降级',()=>{
 const raw=envelope('builder-semantic-extract-v7'),parsed=parseConversationStart(raw,op,rid,message);assert.equal(parsed.planningProtocol,'builder-semantic-extract-v7');assert.equal(canAutoHandoffConversationStart(parsed),true);assert.deepEqual(parseStartRecovery({request_id:rid,planning_protocol:'builder-semantic-extract-v7'}),{request_id:rid,planning_protocol:'builder-semantic-extract-v7'});assert.throws(()=>parseConversationStart(envelope(),op,rid,undefined,undefined,'builder-semantic-extract-v7'));
});

test('v8新建和恢复按服务端原协议钉住，不能按新环境降成v7',()=>{const raw=envelope('builder-semantic-extract-v8'),parsed=parseConversationStart(raw,op,rid,message);assert.equal(parsed.planningProtocol,'builder-semantic-extract-v8');assert.equal(canAutoHandoffConversationStart(parsed),true);assert.deepEqual(parseStartRecovery({request_id:rid,planning_protocol:'builder-semantic-extract-v8'}),{request_id:rid,planning_protocol:'builder-semantic-extract-v8'});assert.throws(()=>parseConversationStart(envelope('builder-semantic-extract-v7'),op,rid,undefined,undefined,'builder-semantic-extract-v8'));});

test('v9启动及恢复钉住原角色政策版本，不降回v8',()=>{const parsed=parseConversationStart(envelope('builder-semantic-extract-v9'),op,rid,message);assert.equal(parsed.planningProtocol,'builder-semantic-extract-v9');assert.equal(canAutoHandoffConversationStart(parsed),true);assert.deepEqual(parseStartRecovery({request_id:rid,planning_protocol:'builder-semantic-extract-v9'}),{request_id:rid,planning_protocol:'builder-semantic-extract-v9'});assert.throws(()=>parseConversationStart(envelope('builder-semantic-extract-v8'),op,rid,undefined,undefined,'builder-semantic-extract-v9'));});
