import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
const require=createRequire(resolve('apps/console-web/package.json'));
const ts=require('typescript');
const sourceFile=new URL('../src/cancelled-runtime-stop.ts',import.meta.url);
const source=readFileSync(sourceFile,'utf8');
const output=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022},reportDiagnostics:true});
assert.equal((output.diagnostics??[]).filter(d=>d.category===ts.DiagnosticCategory.Error).length,0);
const m=await import('data:text/javascript;base64,'+Buffer.from(output.outputText).toString('base64'));
const op={tenant:'default',user:'alice',role:'ADMIN'};
const pins={planner_manifest_digest:'b'.repeat(64),planner_resource_contract_digest:'c'.repeat(64)};
const anchor=()=>({session_id:'1'.repeat(64),turn_id:'2'.repeat(32),turn_request_id:'start-original-request',tenant_id:'default',user_id:'alice',
 target_agent_id:'target-one',target_version:'1',run_id:'run_'+'3'.repeat(32),definition_digest:'a'.repeat(64),
 agent_version:'managed-builder-v12',planning_policy:'builder-managed-tool-decision-v20'});
const preview=(state='working')=>({protocol:'builder-cancelled-stop-preview-v1',scope:{...anchor(),...pins},turn_state:'cancelled',
 status:'verified_current_read',runtime_state:state,eligible:['working','submitted'].includes(state),basis_digest:'d'.repeat(64),
 authorizes_new_run:false,inference_physically_stopped:false});
const fresh=()=>m.parseStopPreview(preview(),anchor(),op);
const ticket=()=>m.issueStopTicket(fresh(),anchor(),op,100000);

test('业务cancelled/父仍busy/过程terminal不被重标failed，独立原Run可取fresh票据',()=>{
 const p={scope:{session_id:anchor().session_id,turn_id:anchor().turn_id,turn_request_id:anchor().turn_request_id,
 tenant_id:'default',user_id:'alice',agent_id:'target-one',version:'1'},turn_state:'cancelled',phase:'terminal',parentBusy:true,
 managed_run:{run_id:anchor().run_id,definition_digest:'a'.repeat(64),version:'managed-builder-v12',state:'working'}};
 assert.deepEqual(m.anchorFromManagedProcess(p,op),anchor());
 assert.ok(ticket());assert.equal(p.turn_state,'cancelled');
 for(const state of ['planning','unknown','failed','completed'])assert.equal(m.anchorFromManagedProcess({...p,turn_state:state},op),null);
});
test('freshworking/submitted才可明确停止，终态/unknown不授权',()=>{
 for(const state of ['working','submitted'])assert.ok(m.issueStopTicket(m.parseStopPreview(preview(state),anchor(),op),anchor(),op,1));
 for(const state of ['completed','failed','canceled'])assert.equal(m.issueStopTicket(m.parseStopPreview(preview(state),anchor(),op),anchor(),op,1),null);
 const p={...preview(),status:'unknown',runtime_state:null,eligible:false};
 assert.equal(m.issueStopTicket(m.parseStopPreview(p,anchor(),op),anchor(),op,1),null);
 assert.throws(()=>m.parseStopPreview({...p,eligible:true},anchor(),op));
});
test('原owner/session/turn/target/Run/definition/profile任何错绑定不采用',()=>{
 for(const field of Object.keys(anchor())){const p=preview();p.scope[field]='wrong';assert.throws(()=>m.parseStopPreview(p,anchor(),op),field);}
 for(const who of [{...op,user:'bob'},{...op,tenant:'foreign'},{...op,role:'VIEWER'}])assert.throws(()=>m.parseStopPreview(preview(),anchor(),who));
});
test('新V12两resourcepin必需且首server核验后不得改变；legacy无新pin',()=>{
 for(const key of Object.keys(pins)){const p=preview();delete p.scope[key];assert.throws(()=>m.parseStopPreview(p,anchor(),op));}
 const initial=fresh();assert.deepEqual(m.resourcePins(initial),pins);
 for(const key of Object.keys(pins)){const p=preview();p.scope[key]='e'.repeat(64);assert.throws(()=>m.parseStopPreview(p,anchor(),op,m.resourcePins(initial)));}
 const a={...anchor(),agent_version:'managed-builder-v11',planning_policy:'builder-managed-tool-decision-v19'};
 const p={...preview(),scope:{...a}};assert.equal(m.resourcePins(m.parseStopPreview(p,a,op)),null);
 assert.throws(()=>m.parseStopPreview({...p,scope:{...a,...pins}},a,op));
});
test('未知字段/动作/凭据或物理停止断言拒绝，eligible严格boolean',()=>{
 for(const field of ['raw','token','actions','new_run'])assert.throws(()=>m.parseStopPreview({...preview(),[field]:'unsafe'},anchor(),op));
 assert.throws(()=>m.parseStopPreview({...preview(),scope:{...preview().scope,header:'unsafe'}},anchor(),op));
 for(const change of [{authorizes_new_run:true},{inference_physically_stopped:true},{eligible:1},{turn_state:'failed'},
 {basis_digest:'bad'},{status:'completed'},{runtime_state:'canceled',eligible:true}])assert.throws(()=>m.parseStopPreview({...preview(),...change},anchor(),op));
});
test('只发原Run四字段，必须新填token和严格true的人类确认',()=>{
 const t=ticket();const sent=m.takeStopTicket(t,anchor(),op,op,100001,true,true);
 assert.deepEqual(sent.body,{confirmed:true,run_id:anchor().run_id,definition_digest:'a'.repeat(64),basis_digest:'d'.repeat(64)});
 assert.equal(sent.consumed.consumed,true);assert.equal(t.consumed,false);
 for(const flag of [false,1,'true',null,undefined])assert.throws(()=>m.takeStopTicket(ticket(),anchor(),op,op,100001,flag,true));
 for(const flag of [false,1,'true',null])assert.throws(()=>m.takeStopTicket(ticket(),anchor(),op,op,100001,true,flag));
});
test('当前身份或role变化拒绝，即使新role也是admin',()=>{
 for(const who of [{...op,user:'bob'},{...op,tenant:'foreign'},{...op,role:'PLATFORM_ADMIN'}])
  assert.throws(()=>m.takeStopTicket(ticket(),anchor(),op,who,100001,true,true));
});
test('fresh票据30秒到期/时钟逆行/无效计时均不可写',()=>{
 const t=ticket();assert.equal(m.canUseStopTicket(t,anchor(),op,130000),true);
 for(const now of [130001,99999,NaN,Infinity,-1])assert.equal(m.canUseStopTicket(t,anchor(),op,now),false);
 assert.throws(()=>m.takeStopTicket(t,anchor(),op,op,130001,true,true));
});
test('发出前票据消耗，unknown不能重POST；必须新的GET后再次人类确认',()=>{
 const sent=m.takeStopTicket(ticket(),anchor(),op,op,100001,true,true);
 assert.equal(m.canUseStopTicket(sent.consumed,anchor(),op,100002),false);
 assert.throws(()=>m.takeStopTicket(sent.consumed,anchor(),op,op,100002,true,true));
 const observed=m.parseStopPreview(preview(),anchor(),op,pins);const next=m.issueStopTicket(observed,anchor(),op,110000);
 assert.throws(()=>m.takeStopTicket(next,anchor(),op,op,110001,false,true));
 assert.equal(m.takeStopTicket(next,anchor(),op,op,110001,true,true).body.run_id,anchor().run_id);
});
test('Session新revision/pending只使旧basis过期，freshbasis可继续停旧Run',()=>{
 const p=preview();p.basis_digest='f'.repeat(64);const next=m.issueStopTicket(m.parseStopPreview(p,anchor(),op,pins),anchor(),op,110000);
 const body=m.takeStopTicket(next,anchor(),op,op,110001,true,true).body;
 assert.equal(body.basis_digest,'f'.repeat(64));assert.equal(body.run_id,anchor().run_id);
 assert.equal(m.canUseStopTicket(ticket(),{...anchor(),run_id:'run_other'},op,100001),false);
});
test('真实stop结果不作新freshGET，未知保留/终态幂等不冒物理stop',()=>{
 const value={...preview('canceled'),protocol:'builder-cancelled-stop-result-v1',stop_requested:true,idempotent_terminal:false};
 const r=m.parseStopResult(value,anchor(),op,pins);assert.equal(r.inference_physically_stopped,false);
 assert.throws(()=>m.issueStopTicket(r,anchor(),op,100000));
 const terminal={...value,stop_requested:false,idempotent_terminal:true};assert.equal(m.parseStopResult(terminal,anchor(),op,pins).idempotent_terminal,true);
 assert.throws(()=>m.parseStopResult({...terminal,stop_requested:true},anchor(),op,pins));
 const unknown={...value,status:'unknown',runtime_state:null,eligible:false};assert.equal(m.parseStopResult(unknown,anchor(),op,pins).status,'unknown');
});
test('仅固定原session+turn路径，拒绝路径注入',()=>{
 assert.equal(m.stopRecoveryPath(anchor()),'/builder/sessions/'+'1'.repeat(64)+'/conversation/'+'2'.repeat(32)+'/stop-recovery');
 for(const change of [{session_id:'../other'},{turn_id:'?other'}])assert.throws(()=>m.stopRecoveryPath({...anchor(),...change}));
});
test('helper严格TypeScript与Vue脚本/模板可编译，非浏览器证明',()=>{
 const program=ts.createProgram([sourceFile.pathname],{noEmit:true,strict:true,skipLibCheck:true,target:ts.ScriptTarget.ES2022,
  module:ts.ModuleKind.ES2022,lib:['lib.es2022.d.ts','lib.dom.d.ts'],types:[]});
 const errors=ts.getPreEmitDiagnostics(program).filter(d=>d.category===ts.DiagnosticCategory.Error);
 assert.equal(errors.length,0,ts.formatDiagnosticsWithColorAndContext(errors,{getCanonicalFileName:p=>p,getCurrentDirectory:()=>process.cwd(),getNewLine:()=>String.fromCharCode(10)}));
 const {parse,compileScript,compileTemplate}=require('vue/compiler-sfc');
 const filename=new URL('../src/components/BuilderCancelledRuntimeStop.vue',import.meta.url).pathname;
 const {descriptor,errors:parseErrors}=parse(readFileSync(filename,'utf8'),{filename});assert.deepEqual(parseErrors,[]);
 const script=compileScript(descriptor,{id:'cancelled-original-stop'});const template=compileTemplate({source:descriptor.template.content,filename,id:'cancelled-original-stop',compilerOptions:{bindingMetadata:script.bindings}});
 assert.deepEqual(template.errors,[]);
});

test('V13使用同一资源pin合同，未知未来版本仍拒绝',()=>{
 const a={...anchor(),agent_version:'managed-builder-v13',planning_policy:'builder-managed-tool-decision-v21'};
 const p={...preview(),scope:{...a,...pins}};
 const value=m.parseStopPreview(p,a,op);assert.deepEqual(m.resourcePins(value),pins);
 const t=m.issueStopTicket(value,a,op,100000);assert.equal(m.takeStopTicket(t,a,op,op,100001,true,true).body.run_id,a.run_id);
 const wrong={...p,scope:{...p.scope,planner_resource_contract_digest:'e'.repeat(64)}};
 assert.throws(()=>m.parseStopPreview(wrong,a,op,pins));
 const future={...a,agent_version:'managed-builder-v999',planning_policy:'builder-managed-tool-decision-v999'};
 assert.throws(()=>m.parseStopPreview({...p,scope:{...future,...pins}},future,op));
});
