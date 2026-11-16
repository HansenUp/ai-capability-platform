// KB质量修复批（QR02，B2路）定向反例：身份/目标代次栅栏（请求中止 + 代次栅栏 + 迟到响应丢弃）。
// 证据口径=E3：受控延迟 mock fetch（**忽略 AbortSignal**，模拟前端不可物理断连），身份/目标切换。
// 反例锚定：切身份后旧 list/detail/召回可见（B1）、迟到成功回填（B2）、迟到错误挂新身份（B3）、
// 迟到响应触发后续读写（B4）、工作台状态跨身份存活（B5）、只 abort 不丢弃（N3）、重试/补拉（N4）、
// 跨身份重发写（N5）、错误分支复活旧数据（N6）、等新响应才清（N7）。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {moduleUrl} from './support/compile-query-modules.mjs';
const mod=await import(moduleUrl(new URL('../src/rag-kb.ts',import.meta.url)));
const {createKbGenerationFence,kbFenced,createKbWriteLedger,fetchKbList,fetchKbDetail,fetchKbIndexVersions,createKb,recallKb}=mod;

const KB_A='a0b1c2d3-e4f5-4607-8809-0a1b2c3d4e5f',KB_B='b1c2d3e4-f5a4-4607-8809-0a1b2c3d4e5f';
const TOKEN_A='synthetic-token-alice',TOKEN_B='synthetic-token-bob';
const SHA='a'.repeat(64);
const kbRow=(over={})=>({kb_id:KB_A,name:'Alice客服知识库A',owner:'human:alice',revision:1,active:true,document_count:2,mount_count:1,active_version:1,created_at:'2026-11-13T09:00:00Z',...over});
const ok=(body)=>({ok:true,status:200,json:async()=>body});
const err=(status,code,detail)=>({ok:false,status,json:async()=>({code,detail})});
const deferred=()=>{let resolve,reject;const promise=new Promise((res,rej)=>{resolve=res;reject=rej;});return {promise,resolve,reject};};
/** 受控延迟 fetch：记录每次调用；**忽略传入的 AbortSignal**（迟到响应仍会 resolve）。 */
function mockFetch(){
 const calls=[];
 const impl=(url,init={})=>{const d=deferred();calls.push({url,init,deferred:d});return d.promise;};
 globalThis.fetch=impl;
 return calls;
}
const restore=()=>{delete globalThis.fetch;};

test('QR02-B1/P1/N7：清空/替换令牌后旧列表数据不再可见，新身份自身读取正常且同一tick即失效',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  let list=null;                                   // 组件状态替身（只在ok时赋值）
  const pending=kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));
  assert.equal(calls.length,1);
  assert.equal(calls[0].init.headers.Authorization,'Bearer '+TOKEN_A);
  const before=fence.scope();
  assert.equal(fence.accepts(before),true);
  // 清空令牌（切身份）：同一tick内旧 scope 即失效，且在途请求被中止（逻辑取消）
  assert.equal(fence.updateIdentity(''),true);
  assert.equal(fence.accepts(before),false,'清空令牌后旧代次必须立即失效（同一tick，不等新响应）');
  assert.equal(before.signal.aborted,true,'在途请求必须被中止（AbortSignal）');
  // 服务端/代理忽略 abort：A 的响应仍然迟到到达
  calls[0].deferred.resolve(ok([kbRow()]));
  const read=await pending;
  assert.equal(read.kind,'stale');
  if(read.kind==='ok')list=read.value;
  assert.equal(list,null,'QR02-B1：迟到成功不得让旧身份数据出现在状态中（只隐藏令牌字段不算修复）');
  assert.equal(calls.length,1,'N4：丢弃不得自动重试/补拉');
  // 新身份（Bob，不同tenant）自己读取：正常返回 Bob 自己的数据
  assert.equal(fence.updateIdentity(TOKEN_B),true);
  const bobPending=kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));
  assert.equal(calls.length,2);
  assert.equal(calls[1].init.headers.Authorization,'Bearer '+TOKEN_B);
  calls[1].deferred.resolve(ok([kbRow({name:'Bob知识库B',owner:'human:bob',tenant_id:'tenant-b'})]));
  const bobRead=await bobPending;
  assert.equal(bobRead.kind,'ok','QR02-P1：Bob 以自己令牌正常读取');
  assert.equal(bobRead.value[0].name,'Bob知识库B');
  assert.equal(bobRead.value[0].owner,'human:bob');
 }finally{restore();}
});

test('QR02-B2/N3：mock忽略AbortSignal时迟到成功仍被代次栅栏丢弃（只abort不丢弃不算修复）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  let detail=null,detailRead=null;
  const pending=kbFenced(fence,({token,signal})=>fetchKbDetail(KB_A,{token,signal}));
  const scopeSignal=calls[0].init.signal;
  assert.equal(scopeSignal instanceof AbortSignal,true,'必须真的把 AbortSignal 传下去');
  fence.updateIdentity(TOKEN_B);
  assert.equal(scopeSignal.aborted,true,'中止必须发生');
  // 服务端/代理忽略 abort，迟到的成功响应仍然到达
  calls[0].deferred.resolve(ok({...kbRow(),documents:[],index_versions:[],evalsets:[]}));
  const read=await pending;
  assert.equal(read.kind,'stale','QR02-B2/N3：忽略abort的迟到成功必须由代次栅栏丢弃');
  if(read.kind==='ok'){detail=read.value;}
  assert.equal(detail,null,'旧身份详情不得回填');
  assert.equal(detailRead,null);
 }finally{restore();}
});

test('QR02-B3/N6：迟到错误不得挂到新身份，也不得复活旧数据',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  let error='',list=[{kb_id:KB_B,name:'Bob知识库B'}];   // 新身份已就位的数据
  const pending=kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));
  fence.updateIdentity(TOKEN_B);
  calls[0].deferred.resolve(err(403,'KB_UNAUTHORIZED','forbidden'));
  const read=await pending;
  assert.equal(read.kind,'stale');
  if(read.kind!=='ok'&&read.kind!=='stale')error=read.message;
  assert.equal(error,'','QR02-B3：A的迟到403不得在B身份下显示');
  assert.equal(list.length,1,'QR02-N6：错误分支不得清空/复活数据（保持 B 自己已加载的状态）');
  assert.equal(list[0].kb_id,KB_B);
 }finally{restore();}
});

test('QR02-B4：迟到 create/detail 不得触发后续读写（跨身份 openDetail / refreshVersions）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  // A 身份发起 createKb（在途）
  const createPending=kbFenced(fence,({token,signal})=>createKb({request_id:'req-a',name:'A库',chunking:{strategy:'char-fixed',size:512,overlap:64}},{token,signal}));
  // 派发后切到 B
  fence.updateIdentity(TOKEN_B);
  const callsAtSwitch=calls.length;
  calls[0].deferred.resolve(ok(kbRow()));
  const created=await createPending;
  assert.equal(created.kind,'stale');
  // 组件替身：只有 ok 才 loadList()+openDetail()；stale 必须直接返回
  if(created.kind==='ok'){await kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));}
  assert.equal(calls.length,callsAtSwitch,'B4：A的迟到create成功不得在B的令牌下继续 openDetail/loadList（请求数不得增加）');
  // detail 迟到成功同理不得触发 refreshVersions
  const detailPending=kbFenced(fence,({token,signal})=>fetchKbDetail(KB_A,{token,signal}));
  fence.updateIdentity(TOKEN_A);   // 再切一次身份，令 detail 过期
  const calls2=calls.length;
  calls[1].deferred.resolve(ok({...kbRow(),documents:[],index_versions:[],evalsets:[]}));
  const detail=await detailPending;
  assert.equal(detail.kind,'stale');
  if(detail.kind==='ok'){await kbFenced(fence,({token,signal})=>fetchKbIndexVersions(KB_A,{token,signal}));}
  assert.equal(calls.length,calls2,'B4：迟到的 detail 不得触发 refreshVersions（新身份下的后续读）');
 }finally{restore();}
});

test('QR02-P3：同一身份内切KB——旧KB的迟到详情不得覆盖新目标',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  let selected=null,detail=null;
  const aPending=kbFenced(fence,({token,signal})=>fetchKbDetail(KB_A,{token,signal}));
  fence.updateTarget(KB_B);                       // 用户切到 KB B
  selected={kb_id:KB_B};
  const bPending=kbFenced(fence,({token,signal})=>fetchKbDetail(KB_B,{token,signal}));
  // A 的迟到详情先到（顺序相反也不得覆盖）
  calls[1].deferred.resolve(ok({...kbRow({kb_id:KB_B,name:'B库'}),documents:[],index_versions:[],evalsets:[]}));
  const bRead=await bPending;
  assert.equal(bRead.kind,'ok');
  if(bRead.kind==='ok')detail=bRead.value;
  const aRead=await (async()=>{calls[0].deferred.resolve(ok({...kbRow(),documents:[],index_versions:[],evalsets:[]}));return aPending;})();
  assert.equal(aRead.kind,'stale','同一身份内旧目标(A)的迟到详情必须过期');
  if(aRead.kind==='ok')detail=aRead.value;
  assert.equal(detail.kb.kb_id,KB_B,'QR02-P3：旧KB详情不得覆盖新目标');
  assert.equal(selected.kb_id,KB_B);
 }finally{restore();}
});

test('QR02-P2：同一身份重复应用/重复刷新不清空（不得每次渲染都清空）',()=>{
 const fence=createKbGenerationFence(TOKEN_A);
 const generation=fence.generation;
 assert.equal(fence.updateIdentity(TOKEN_A),false,'同一令牌重复应用不得递增代次');
 assert.equal(fence.generation,generation,'P2：代次不变→不需要重做前序操作');
 assert.equal(fence.updateTarget(KB_A),true);
 const afterTarget=fence.generation;
 assert.equal(fence.updateTarget(KB_A),false,'重复打开同一KB不得递增代次');
 assert.equal(fence.generation,afterTarget);
 // 身份变则一定递增
 assert.equal(fence.updateIdentity(TOKEN_B),true);
 assert.ok(fence.generation>afterTarget);
});

test('QR02-N5：已派发写结果未知只登记不重发，切身份不重放（未知台账）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  const ledger=createKbWriteLedger();
  ledger.start({key:'req-1',kind:'create',request_id:'req-1',target:null,detail:'创建KB「A库」'});
  const pending=kbFenced(fence,({token,signal})=>createKb({request_id:'req-1',name:'A库',chunking:{strategy:'char-fixed',size:512,overlap:64}},{token,signal}));
  // 切身份：在途写必须转未知（不重发、不当作未发生）
  fence.updateIdentity(TOKEN_B);
  const abandoned=ledger.abandonAll();
  assert.equal(abandoned.length,1,'切身份时在途写必须转为"未知"，不得视为未发生');
  assert.equal(abandoned[0].request_id,'req-1');
  assert.equal(ledger.inflight.length,0);
  assert.equal(ledger.unknown.length,1);
  calls[0].deferred.resolve(ok(kbRow()));
  const read=await pending;
  assert.equal(read.kind,'stale');
  assert.equal(calls.length,1,'N5：不得静默重发（尤其不得在B身份下重放该写）');
  assert.equal(calls[0].init.headers.Authorization,'Bearer '+TOKEN_A,'N5：写请求只按原身份原请求发出过');
  // 迟到结果同样只登记未知，不重发
  const staleKey='req-2';
  ledger.start({key:staleKey,kind:'build-index',request_id:staleKey,target:KB_A,detail:'建索引'});
  ledger.abandon(staleKey);
  assert.equal(ledger.unknown.length,2);
  // 本人只读核对后收口
  ledger.acknowledge('req-1');
  assert.equal(ledger.unknown.length,1);
  assert.equal(calls.length,1);
 }finally{restore();}
});

test('QR02：召回读同样受代次栅栏（recall 迟到结果不得跨身份）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_A);
  const params={mode:'keyword',k:3,threshold:0,rrf_k:60,query:'退货政策'};
  const pending=kbFenced(fence,({token,signal})=>recallKb(KB_A,params,{token,signal}));
  fence.updateIdentity(TOKEN_B);
  calls[0].deferred.resolve(ok({schema:'local-synthetic-kb-search-v1',kb_id:KB_A,version:1,index_digest:SHA,query_sha256:SHA,mode:'keyword',params:{k:3,threshold:0,rrf_k:60},matched:false,results:[],algorithm:{}}));
  const read=await pending;
  assert.equal(read.kind,'stale','旧身份召回结果不得复活（B5 召回正文）');
 }finally{restore();}
});

test('QR02：非stale的同身份失败仍如实呈现failed（不得把正常失败也丢弃）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence(TOKEN_B);
  const pending=kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));
  calls[0].deferred.resolve(err(500,'BOOM','server error'));
  const read=await pending;
  assert.equal(read.kind,'failed','同身份下的真实失败必须如实failed（不因栅栏吞掉）');
  assert.match(read.message,/HTTP 500/);
 }finally{restore();}
});

test('QR02-N1/N2/N7：组件按代次同步清空六组状态并经栅栏丢弃迟到响应（源码接线）',()=>{
 const manager=readFileSync(new URL('../src/components/RagKbManager.vue',import.meta.url),'utf8');
 const wizard=readFileSync(new URL('../src/components/RagKbIngestWizard.vue',import.meta.url),'utf8');
 const page=readFileSync(new URL('../src/views/RagKnowledge.vue',import.meta.url),'utf8');
 // token(身份) watcher 且同步生效（同一tick即失效，不等新响应）
 assert.match(manager,/watch\(\(\)=>props\.token[\s\S]{0,400}?flush:'sync'/,'RagKbManager 必须有同步 token watcher（QR02-B-list）');
 assert.match(wizard,/watch\(\(\)=>props\.token[\s\S]{0,200}?flush:'sync'/,'向导必须有同步 token watcher（QR02-B-preview）');
 // 代次概念存在（QR02-B-fence）
 assert.match(manager,/createKbGenerationFence/);
 assert.match(manager,/kbFenced\(/);
 assert.match(wizard,/createKbGenerationFence/);
 assert.match(wizard,/kbFenced\(/);
 // 六组状态全部清理：list / detail+selectedKb / versions / wizard / workbench / access 表单
 const clearAll=manager.slice(manager.indexOf('function clearAll('),manager.indexOf('// 令牌（身份/租户载体）变化'));
 for(const marker of ['list.value=null','detail.value=null','detailRead.value=null','selectedKb.value=null','versions.value=[]','versionsRead.value=null','showWizard.value=false','accessSubjects.value=\'\'','accessGroups.value=\'\'','accessRoles.value=\'\'','accessMessage.value=\'\'','accessError.value=\'\'']){
  assert.ok(clearAll.includes(marker),'clearAll 缺少 '+marker);
 }
 // 工作台(recall/cmp/evalsets/receipt)内部状态随身份/目标/版本重建（卸载即销毁）——本轮按父指令不改工作台文件
 assert.match(manager,/:key="workbenchKey"/,'工作台必须按身份代次+目标KB+生效版本重建');
 assert.match(manager,/:key="wizardKey"/,'向导必须按身份代次+目标KB重建');
 assert.match(manager,/<RagKbRecallWorkbench v-if="detail&&detail\.kb\.active_version"/,'工作台只在详情就绪时渲染：clearAll 清 detail 即卸载，其召回/评测集/回执状态随之销毁（QR02-B5）');
 // 每个异步结果都在赋值前处理 stale；且所有适配器调用都走 kbFenced（无 props.token 直传）
 assert.ok(!/\{token:props\.token\}/.test(manager),'RagKbManager 不得把 props.token 直接交给适配器（须用栅栏捕获的令牌）');
 assert.ok(!/await (fetchKbList|fetchKbDetail|fetchKbIndexVersions|createKb|putKbAccess|rollbackKbIndexVersion)\(/.test(manager),'RagKbManager 的适配器调用必须经 kbFenced');
 const fencedCalls=(manager.match(/kbFenced\(/g)??[]).length;
 const staleGuards=(manager.match(/kind==='stale'/g)??[]).length;
 assert.ok(staleGuards>=fencedCalls,'每个 kbFenced 调用都必须显式处理 stale（实际 '+staleGuards+' 处/ '+fencedCalls+' 调用）');
 // 未知写在切身份时转台账且不重发
 assert.match(manager,/ledger\.abandonAll\(\)/);
 assert.match(manager,/ledger\.start\(/);
 assert.ok(!/(fetchKbList|createKb|putKbAccess|rollbackKbIndexVersion)\([^)]*\)[^;]*;\s*(fetchKbList|createKb|putKbAccess|rollbackKbIndexVersion)\(/.test(manager),'不得出现自动重发/补拉');
 // 旧单文档链语义不变（不变量：不得被前端清理改写）
 assert.match(page,/generation\+\+;controller\.abort\(\)/,'旧单文档链 generation/abort 语义必须保留');
 assert.match(page,/function invalidate\(\)\{reset\(\)/,'旧链 invalidate 语义保留');
});
