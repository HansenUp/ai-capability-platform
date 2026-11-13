import test from 'node:test';import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseSelectedAdmission,fetchSelectedAdmission,admissionReasonText,SELECTED_EXECUTION_TOOLS,ADMISSION_DECISION_LABELS}=await import(moduleUrl(new URL('../src/selected-admission.ts',import.meta.url)));
const scope={operator:{user:'alice',role:'ADMIN',tenant:'default'},agentId:'sel-a',version:'1',revision:3,status:'draft',tools:['ticket.get','ticket.search']};
const reply=(over={})=>({protocol:'selected-admission-v1',agent_id:'sel-a',version:'1',tenant_id:'default',subject:'human:alice',
 config_digest:'a'.repeat(64),catalog_digest:'b'.repeat(64),
 admission:{decision:'admitted',reason_code:null,tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'},{name:'ticket.search',schema_digest:'d'.repeat(64),decision:'allow'}]},
 executes_actions:true,quality_eligible:true,authorizes_actions:false,effective_tools:['ticket.get','ticket.search'],tool_mode:'selected',
 console_binding:{revision:3,status:'draft',session_revision:null},...over});
test('allow admission parses and keeps first selected tool set',()=>{
 const value=parseSelectedAdmission(reply(),scope);
 assert.equal(value.decision,'allow');assert.deepEqual(SELECTED_EXECUTION_TOOLS,['ticket.get','ticket.search']);
 assert.equal(value.binding.revision,3);assert.equal(value.tools.length,2);
 assert.equal(value.executes_actions,true);assert.equal(value.quality_eligible,true);
});
test('deny reason codes keep readable labels; unknown codes stay raw',()=>{
 assert.equal(admissionReasonText(['REVOKED']),'工具授权已撤回（撤权）');
 assert.equal(admissionReasonText(['SCHEMA_STALE']),'工具Schema已漂移，需重新核对');
 assert.equal(admissionReasonText(['SOME_UNFROZEN_CODE']),'SOME_UNFROZEN_CODE');
 assert.equal(ADMISSION_DECISION_LABELS.undetermined,'待判定');
});
test('identity or revision binding mismatch is rejected instead of adopted',()=>{
 assert.throws(()=>parseSelectedAdmission(reply({subject:'human:bob'}),scope),/不可核验/);
 assert.throws(()=>parseSelectedAdmission(reply({console_binding:{revision:4,status:'draft',session_revision:null}}),scope),/不一致/);
 assert.throws(()=>parseSelectedAdmission(reply({console_binding:{revision:3,status:'released',session_revision:null}}),scope),/不一致/);
 assert.throws(()=>parseSelectedAdmission(reply({tenant_id:'other'}),scope),/不可核验/);
});
test('session_revision mismatches are rejected on both roots instead of adopted',()=>{
 const session={...scope,sessionId:'session-abc',sessionRevision:9};
 // 会话根：回执session_revision与当前会话revision不一致，或错误地缺省为null
 assert.throws(()=>parseSelectedAdmission(reply({console_binding:{revision:3,status:'draft',session_revision:8}}),session),/不一致/);
 assert.throws(()=>parseSelectedAdmission(reply({console_binding:{revision:3,status:'draft',session_revision:null}}),session),/不一致/);
 // 版本根：不得携带任何会话revision
 assert.throws(()=>parseSelectedAdmission(reply({console_binding:{revision:3,status:'draft',session_revision:9}}),scope),/不一致/);
 const ok=parseSelectedAdmission(reply({console_binding:{revision:3,status:'draft',session_revision:9}}),session);
 assert.equal(ok.binding.session_revision,9);
});
test('tool coverage, admission decision and frozen flags are strictly validated',()=>{
 assert.throws(()=>parseSelectedAdmission(reply({admission:{decision:'admitted',reason_code:null,tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'}]}}),scope),/未覆盖/);
 assert.throws(()=>parseSelectedAdmission(reply({admission:{decision:'admitted',reason_code:null,tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'},{name:'ticket.close_batch',schema_digest:'e'.repeat(64),decision:'allow'}]}}),scope),/不一致/);
 assert.throws(()=>parseSelectedAdmission(reply({admission:{decision:'denied',reason_code:'REVOKED',tools:[]}}),scope),/判定字段无效/);
 assert.throws(()=>parseSelectedAdmission(reply({authorizes_actions:true}),scope),/资格字段异常/);
 assert.throws(()=>parseSelectedAdmission(reply({protocol:'other-v1'}),scope),/不可核验/);
});
test('non-gateway tools are outside admission coverage with explicit wording, not vague invalid',()=>{
 // echo-only：不在首版selected执行工具集，文案明确指出，不冒称判定字段无效
 assert.throws(()=>parseSelectedAdmission(reply(),{...scope,tools:['echo']}),/不在首版selected执行工具集/);
 // 含非网关名的混合scope：按冻结契约只要求覆盖网关子集（服务端200也仅覆盖网关子集）
 const mixed=parseSelectedAdmission(reply({admission:{decision:'admitted',reason_code:null,tools:[{name:'ticket.get',schema_digest:'c'.repeat(64),decision:'allow'}]},effective_tools:['ticket.get']}),{...scope,tools:['ticket.get','echo']});
 assert.equal(mixed.decision,'allow');assert.deepEqual(mixed.tools.map(tool=>tool.name),['ticket.get']);
 // 网关子集未覆盖满仍拒绝
 assert.throws(()=>parseSelectedAdmission(reply({admission:{decision:'admitted',reason_code:null,tools:[]}}),scope),/未覆盖/);
});
test('legacy 200 shapes (top-level decision, tool-level deny, checked_at) are never adopted',()=>{
 const legacy={protocol:'selected-admission-v1',agent_id:'sel-a',version:'1',tenant_id:'default',subject:'human:alice',
  binding:{revision:3,status:'draft',session_revision:null},decision:'deny',reason_codes:[],checked_at:'2026-11-11T08:00:00Z',
  tools:[{name:'ticket.get',decision:'allow',reason_codes:[]},{name:'ticket.search',decision:'deny',reason_codes:['AUTHORIZATION_REVOKED']}]};
 assert.throws(()=>parseSelectedAdmission(legacy,scope),/不一致/); // 顶层binding不被当作console_binding
 assert.throws(()=>parseSelectedAdmission({...legacy,console_binding:{revision:3,status:'draft',session_revision:null}},scope),/判定字段无效/); // 无admission对象：顶层decision/工具级deny/checked_at一概不采用
});
test('fetch classifies unrouted endpoint as unavailable and never as a pass',async()=>{
 const original=globalThis.fetch;
 const status=(code,body)=>({ok:code<400,status:code,json:async()=>body});
 try{
  for(const code of [404,405,501]){globalThis.fetch=async()=>status(code);assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'unavailable');}
  globalThis.fetch=async()=>status(500);assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'failed');
  globalThis.fetch=async()=>{throw new Error('network');};assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'failed');
  globalThis.fetch=async()=>status(403,{detail:'REVOKED: ticket authorization was revoked',code:'REVOKED'});
  const denied=await fetchSelectedAdmission(scope,'token');
  assert.equal(denied.kind,'ok');assert.equal(denied.admission.decision,'deny');assert.deepEqual(denied.admission.reason_codes,['REVOKED']);
  assert.equal(denied.admission.binding,null,'deny projection carries no fake binding revision');
  // 父接缝过渡形：Console错误体未透传code时按detail冻结前缀互验提取，仍得可读deny
  globalThis.fetch=async()=>status(403,{detail:'SCHEMA_STALE: tool schema changed'});
  const prefixOnly=await fetchSelectedAdmission(scope,'token');
  assert.equal(prefixOnly.kind,'ok');assert.equal(prefixOnly.admission.decision,'deny');assert.deepEqual(prefixOnly.admission.reason_codes,['SCHEMA_STALE']);assert.equal(prefixOnly.admission.binding,null);
  // code与detail前缀互验不一致、未知code、非JSON错误体一律failed，不猜测
  globalThis.fetch=async()=>status(403,{detail:'SCHEMA_STALE: tool schema changed',code:'REVOKED'});
  assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'failed');
  globalThis.fetch=async()=>status(409,{detail:'weird payload',code:'NOT_A_FROZEN_CODE'});
  assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'failed');
  globalThis.fetch=async()=>({ok:false,status:403,json:async()=>{throw new Error('not json');}});
  assert.equal((await fetchSelectedAdmission(scope,'token')).kind,'failed');
 }finally{globalThis.fetch=original;}
});
test('agent version root and builder session root address the same admission endpoint for dual entries',async()=>{
 const original=globalThis.fetch;const calls=[];
 const sessionPayload=reply({console_binding:{revision:3,status:'draft',session_revision:9}});
 try{
  globalThis.fetch=async(input,init)=>{calls.push({url:String(input),headers:init.headers});return {ok:true,status:200,json:async()=>calls.length===1?reply():sessionPayload};};
  const versioned=await fetchSelectedAdmission(scope,'token');
  const sessionScope={...scope,sessionId:'session-abc',sessionRevision:9};
  const sessioned=await fetchSelectedAdmission(sessionScope,'token');
  assert.equal(versioned.kind,'ok');assert.equal(sessioned.kind,'ok');
  assert.equal(calls[0].url,'/console/agents/sel-a/versions/1/selected-admission');
  assert.equal(calls[1].url,'/console/builder/sessions/session-abc/selected-admission');
  assert.equal(calls[0].headers['X-Console-User'],'alice');assert.equal(calls[0].headers['X-AI-User-Token'],'token');
 }finally{globalThis.fetch=original;}
});
