// KB质量修复批（QR06，B2路）定向反例：非法回归摘要同步异常导致 busy 永锁 + 提交前校验 + 未知写锁。
// 反例锚定（计划§3 QR06）：regressionBusy 先置、随后 adapter 本地校验同步抛错、无 catch/finally →
// busy 永不复位，后续回归全被挡；按钮只检查摘要非空。
// R-8：同文件身份/目标代次栅栏——迟到成功/错误都不得复活旧身份状态。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {moduleUrl} from './support/compile-query-modules.mjs';
const mod=await import(moduleUrl(new URL('../src/rag-kb.ts',import.meta.url)));
const {createKbGenerationFence,validateKbRegressionSubmit,submitKbRegression,startKbEvalRegression}=mod;

const EV='c1d2e3f4-a5b6-47c8-89da-0b1c2d3e4f50';
const DIGEST='a'.repeat(64);
const SHA='b'.repeat(64);
const frozen={evalset_id:EV,state:'frozen',revision:1,agent_id:'agent-a',kb_version:1,case_count:2};
const draft={...frozen,state:'draft'};
const form=(over={})=>({agent_version:'3',expected_config_digest:DIGEST,consent:true,...over});
const okReceipt=(over={})=>({regression_id:'reg-1',status:'RUNNING',revision:1,binding:{agent_id:'agent-a',agent_version:'3',dataset_id:null},children:[],summary:{},created_at:'t',...over});
const ok=(body)=>({ok:true,status:200,json:async()=>body});
const err=(status,code,detail)=>({ok:false,status,json:async()=>({code,detail})});
const deferred=()=>{let resolve,reject;const promise=new Promise((res,rej)=>{resolve=res;reject=rej;});return {promise,resolve,reject};};
function mockFetch(){
 const calls=[];
 globalThis.fetch=(url,init={})=>{const d=deferred();calls.push({url,init,deferred:d});return d.promise;};
 return calls;
}
const restore=()=>{delete globalThis.fetch;};
/** 组件端口替身：busy/idle/error/notice/stale/unknown/receipt 全部记录，便于断言"busy 必复位"。 */
function ports(){
 const log={busy:[],idle:0,error:[],notice:[],stale:[],unknown:[],receipt:[]};
 return {log,value:{
  busy:id=>log.busy.push(id),
  idle:()=>{log.idle+=1;},
  error:t=>log.error.push(t),
  notice:t=>log.notice.push(t),
  stale:t=>log.stale.push(t),
  unknown:(pending,message)=>log.unknown.push({pending,message}),
  receipt:row=>log.receipt.push(row),
 }};
}
const busyBalanced=log=>assert.equal(log.busy.length,log.idle,'每次置 busy 都必须复位（' + log.busy.length + '/' + log.idle + '）');

test('QR06：提交前完整校验——空/非hex/31位/65位/含空格摘要与未consent/未冻结一律本地拒绝且不派发',()=>{
 const cases=[
  {name:'空摘要',form:form({expected_config_digest:''}),frozen:true,match:/不能为空/},
  {name:'非hex',form:form({expected_config_digest:'z'.repeat(64)}),frozen:true,match:/0-9\/a-f/},
  {name:'大写hex',form:form({expected_config_digest:'A'.repeat(64)}),frozen:true,match:/0-9\/a-f/},
  {name:'31位',form:form({expected_config_digest:'a'.repeat(31)}),frozen:true,match:/恰好64位hex（当前 31 位/},
  {name:'65位',form:form({expected_config_digest:'a'.repeat(65)}),frozen:true,match:/恰好64位hex（当前 65 位/},
  {name:'含空格',form:form({expected_config_digest:'a'.repeat(32)+' '+'a'.repeat(31)}),frozen:true,match:/不得包含空格/},
  {name:'前后空格',form:form({expected_config_digest:' '+DIGEST}),frozen:true,match:/不得包含空格/},
  {name:'未consent',form:form({consent:false}),frozen:true,match:/consent/},
  {name:'未冻结',form:form(),frozen:false,match:/已冻结/},
  {name:'Agent版本空',form:form({agent_version:'  '}),frozen:true,match:/Agent版本/},
  {name:'Agent版本超长',form:form({agent_version:'v'.repeat(33)}),frozen:true,match:/Agent版本/},
 ];
 for(const item of cases){
  const reason=validateKbRegressionSubmit(item.frozen?frozen:draft,item.form);
  assert.ok(reason&&item.match.test(reason),'校验必须给出可读原因：'+item.name+' → '+reason);
 }
 assert.equal(validateKbRegressionSubmit(frozen,form()),null,'合法输入必须通过校验');
 assert.match(validateKbRegressionSubmit(null,form()),/评测集标识无效/);
});

test('QR06：非法摘要不派发请求、不置busy、可读错误，修正后可重试成功（只派发一次）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence('token-a');
  const p=ports();
  let dispatched=0;
  const call=async()=>{dispatched+=1;return {kind:'ok',value:okReceipt()};};
  const bad=await submitKbRegression(frozen,form({expected_config_digest:'bad'}),p.value,{fence,call});
  assert.equal(bad.kind,'blocked');
  assert.equal(dispatched,0,'非法摘要不得派发任何请求');
  assert.equal(p.log.busy.length,0,'校验失败不得置 busy（因此不存在永锁）');
  assert.match(p.log.error[0],/64位hex/);
  // 修正后重试：一次成功
  const good=await submitKbRegression(frozen,form(),p.value,{fence,call});
  assert.equal(good.kind,'ok');
  assert.equal(dispatched,1,'合法请求只派发一次');
  busyBalanced(p.log);
  assert.equal(p.log.receipt.length,2,'先 null 后回执');
  assert.equal(p.log.receipt[1].regression_id,'reg-1');
  assert.match(p.log.notice[0],/回归已提交至既有质量链/);
 }finally{restore();}
});

test('QR06：同步 throw（kbadapter本地校验异常）→ busy 复位 + 可读错误 + 不进入未知锁',async()=>{
 const fence=createKbGenerationFence('token-a');
 const p=ports();
 const call=()=>{throw new Error('期望命中须为合法文档块逐字引用');};
 const out=await submitKbRegression(frozen,form(),p.value,{fence,call});
 assert.equal(out.kind,'rejected');
 busyBalanced(p.log);
 assert.equal(p.log.unknown.length,0,'同步抛错=未派发，不得记成未知写');
 assert.match(p.log.error[0],/逐字引用/);
 assert.match(p.log.error[0],/本地校验未通过/);
});

test('QR06：HTTP 4xx → busy 复位 + 服务端拒绝如实呈现（可重试，不记未知）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence('token-a');
  const p=ports();
  const pending=submitKbRegression(frozen,form(),p.value,{fence,call:startKbEvalRegression});
  assert.equal(p.log.busy.length,1,'派发后 busy 置位');
  calls[0].deferred.resolve(err(409,'KB_EVALSET_NOT_FROZEN','evalset not frozen'));
  const out=await pending;
  assert.equal(out.kind,'rejected');
  busyBalanced(p.log);
  assert.equal(p.log.unknown.length,0);
  assert.match(p.log.error[0],/HTTP 409/);
 }finally{restore();}
});

test('QR06：HTTP 5xx → busy 复位 + 结果未知（保留原 request 绑定，不重发）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence('token-a');
  const p=ports();
  const pending=submitKbRegression(frozen,form(),p.value,{fence,requestId:()=>'req-fixed',call:startKbEvalRegression});
  calls[0].deferred.resolve(err(503,'UPSTREAM','bad gateway'));
  const out=await pending;
  assert.equal(out.kind,'unknown');
  busyBalanced(p.log);
  assert.equal(p.log.unknown.length,1,'5xx=结果未知，必须登记（不得当成失败/未发生）');
  assert.deepEqual(p.log.unknown[0].pending,{evalset_id:EV,request_id:'req-fixed'},'必须保留原 request 绑定');
  assert.match(p.log.unknown[0].message,/未自动重发/);
  assert.equal(calls.length,1,'不得自动重发');
 }finally{restore();}
});

test('QR06：网络中断/超时（无响应）→ busy 复位 + 未知 + 不重发',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence('token-a');
  const p=ports();
  const pending=submitKbRegression(frozen,form(),p.value,{fence,requestId:()=>'req-net',call:startKbEvalRegression});
  calls[0].deferred.reject(new Error('network down'));
  const out=await pending;
  assert.equal(out.kind,'unknown');
  busyBalanced(p.log);
  assert.equal(p.log.unknown[0].pending.request_id,'req-net');
  assert.equal(calls.length,1);
  // 2xx 但响应形状无效：服务端已执行 → 仍未知
  const p2=ports();
  const pending2=submitKbRegression(frozen,form(),p2.value,{fence,requestId:()=>'req-shape',call:startKbEvalRegression});
  calls[1].deferred.resolve(ok({regression_id:'x'})); // 缺 binding/status → parse 抛错
  const out2=await pending2;
  assert.equal(out2.kind,'unknown','2xx形状无效=服务端可能已执行，结果未知');
  busyBalanced(p2.log);
 }finally{restore();}
});

test('QR06/R-8：身份切换后迟到成功与迟到错误都被栅栏丢弃（不复活旧回执、不挂旧错误、busy复位）',async()=>{
 const calls=mockFetch();
 try{
  const fence=createKbGenerationFence('token-alice');
  const p=ports();
  const pending=submitKbRegression(frozen,form(),p.value,{fence,call:startKbEvalRegression});
  fence.updateIdentity('token-bob');            // 切身份
  assert.equal(calls[0].init.signal.aborted,true,'在途回归请求必须被中止');
  calls[0].deferred.resolve(ok(okReceipt()));    // 服务端忽略abort，迟到成功
  const out=await pending;
  assert.equal(out.kind,'stale');
  busyBalanced(p.log);
  assert.equal(p.log.receipt.filter(Boolean).length,0,'迟到成功不得回填旧回执');
  assert.match(p.log.stale[0],/身份或目标已变化/);
  assert.ok(!p.log.stale[0].includes('reg-1'),'stale 文案不得泄露旧身份回执');
  // 迟到错误同样不得成为新身份的错误
  const p2=ports();
  const pending2=submitKbRegression(frozen,form(),p2.value,{fence,call:startKbEvalRegression});
  fence.updateIdentity('token-carol');
  calls[1].deferred.resolve(err(403,'KB_UNAUTHORIZED','forbidden'));
  const out2=await pending2;
  assert.equal(out2.kind,'stale');
  busyBalanced(p2.log);
  assert.equal(p2.log.error.length,0,'迟到错误不得挂到新身份');
  assert.equal(p2.log.unknown.length,0);
 }finally{restore();}
});

test('QR06：未知状态下重试被拒（写锁），且收口后不重发原请求',()=>{
 const wb=readFileSync(new URL('../src/components/RagKbRecallWorkbench.vue',import.meta.url),'utf8');
 // 组件层：未知锁存在时按钮禁用 + 提交前直接返回（不派发）
 assert.match(wb,/if\(regressionBusy\.value\|\|pendingRegression\.value\)return;/,'未知/在途时必须拒绝再次提交');
 assert.match(wb,/pendingRegression\?'结果未确认（先收口）':'跑质量回归'/,'未知锁必须在按钮上可见');
 assert.match(wb,/已只读核对，收口/);
 assert.match(wb,/function acknowledgeRegression\(\)\{if\(!pendingRegression\.value\)return;pendingRegression\.value=null;/,'收口只清锁，不重发');
 assert.ok(!/acknowledgeRegression[\s\S]{0,200}submitKbRegression/.test(wb),'收口不得触发重发');
 // 本地校验在报错文案里可见（不做静默失败）
 assert.match(wb,/提交前本地校验/);
});

test('R-8：工作台文件内代次栅栏静态可用（token watcher/中止/清空六组/每个调用的stale分支）',()=>{
 const wb=readFileSync(new URL('../src/components/RagKbRecallWorkbench.vue',import.meta.url),'utf8');
 assert.match(wb,/watch\(\(\)=>props\.token[\s\S]{0,200}?flush:'sync'/,'QR02-B-recall：必须有同步 token watcher');
 assert.match(wb,/createKbGenerationFence/);
 assert.match(wb,/kbFenced\(/);
 const clearAll=wb.slice(wb.indexOf('function clearAll('),wb.indexOf("watch(()=>props.token"));
 for(const marker of ['recall.value=null','cmp.value=null','evalsets.value=null','regressionReceipt.value=null','pendingRegression.value=null','pendingCases.value=[]','error.value=','evalsetError.value=','cmpError.value='])assert.ok(clearAll.includes(marker),'clearAll 缺少 '+marker);
 const calls=(wb.match(/kbFenced\(/g)??[]).length;
 const guards=(wb.match(/kind==='stale'/g)??[]).length;
 assert.ok(guards>=calls,'每个 kbFenced 调用都必须处理 stale（'+guards+'/'+calls+'）');
 assert.ok(!/\{token:props\.token\}/.test(wb),'不得把 props.token 直传适配器（须用栅栏捕获的令牌）');
 // 同根检查：其它 KB 写/读动作也必须有 catch+finally（同步throw不锁busy）
 for(const fn of ['createEvalset','saveCasesTo','freezeEvalset','loadEvalsets','runRecall','runCompare']){
  const start=wb.indexOf('async function '+fn+'(');
  assert.ok(start>0,fn+' 缺失');
  const body=wb.slice(start,start+1600);
  assert.ok(/catch\s*\(/.test(body),fn+' 必须 catch（同步throw/HTTP失败都有出口）');
  assert.ok(/finally\{/.test(body),fn+' 必须 finally 复位 busy');
 }
});
