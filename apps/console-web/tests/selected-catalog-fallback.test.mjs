// C2（C-CAP-05）单测：selected 可选工具集目录化 + fallback 语义（selected-admission.ts 扩展）。
// 反例锚定：白名单冒充目录（未读取/不可用时静默展示白名单）；未发布显示为可选；fallback无标注。
import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {selectedToolsChoice,fetchSelectableCatalogTools,SELECTED_EXECUTION_TOOLS}=await import(moduleUrl(new URL('../src/selected-admission.ts',import.meta.url)));

const op={user:'alice',role:'ADMIN',tenant:'default'};
const published={id:'cap.tickets.get',type:'mcp_tool',name:'ticket.get',description:'工单查询',system:'tickets',owner:'',version:'1.0.0',status:'published',risk_level:'read',data_class:'internal',tenant:'default',supports_dry_run:false,requires_idempotency_key:false,compensate_tool:null,connector:null,input_schema:{},row_version:1};
const draft={...published,id:'cap.draft.x',name:'draft.tool',status:'draft'};
const retired={...published,id:'cap.retired.x',name:'retired.tool',status:'retired'};

test('未读取（null）不展示任何清单：不以白名单冒充目录',()=>{
 assert.equal(selectedToolsChoice(null),null);
});
test('目录ok：published可选，draft/retired如实标注不可选',()=>{
 const read={kind:'ok',tools:[{id:'cap.tickets.get',name:'ticket.get',description:'工单查询',status:'published',risk_level:'read'},{id:'cap.draft.x',name:'draft.tool',description:'d',status:'draft',risk_level:'read'},{id:'cap.retired.x',name:'retired.tool',description:'r',status:'retired',risk_level:'read'}]};
 const choice=selectedToolsChoice(read);
 assert.equal(choice.source,'catalog');
 const byName=Object.fromEntries(choice.tools.map(t=>[t.name,t]));
 assert.equal(byName['ticket.get'].selectable,true);
 assert.equal(byName['draft.tool'].selectable,false);assert.match(byName['draft.tool'].statusLabel,/未发布/);
 assert.equal(byName['retired.tool'].selectable,false);assert.match(byName['retired.tool'].statusLabel,/退役/);
 assert.equal(choice.fallbackReason,undefined,'catalog来源不携带fallback标注');
});
test('目录不可达：降级为首版白名单fallback并携带必须展示的原因',()=>{
 for(const read of [{kind:'unavailable',message:'目录转发路由未接（HTTP 404…）'},{kind:'failed',message:'HTTP 500：目录读取未通过'}]){
  const choice=selectedToolsChoice(read);
  assert.equal(choice.source,'fallback-whitelist');
  assert.deepEqual(choice.tools.map(t=>t.name),SELECTED_EXECUTION_TOOLS,'fallback集合=首版selected白名单（回归对照保留）');
  assert.ok(choice.tools.every(t=>t.selectable));
  assert.ok(choice.tools.every(t=>/fallback/i.test(t.statusLabel)),'每个fallback条目必须自带fallback标注');
  assert.equal(choice.fallbackReason,read.message,'降级原因必须透传给UI展示');
 }
});
test('fetchSelectableCatalogTools投影目录行并透传三态',async()=>{
 const original=globalThis.fetch;
 try{
  globalThis.fetch=async()=>({ok:true,status:200,json:async()=>({items:[published,draft]})});
  const ok=await fetchSelectableCatalogTools(op,'tok');
  assert.equal(ok.kind,'ok');assert.deepEqual(ok.tools.map(t=>t.name),['ticket.get','draft.tool']);
  for(const code of [404,405,501]){globalThis.fetch=async()=>({ok:code<400,status:code,json:async()=>({})});const read=await fetchSelectableCatalogTools(op,'tok');assert.equal(read.kind,'unavailable');assert.ok(!('tools'in read));}
  globalThis.fetch=async()=>({ok:false,status:500,json:async()=>({detail:'boom'})});
  assert.equal((await fetchSelectableCatalogTools(op,'tok')).kind,'failed');
  globalThis.fetch=async()=>({ok:true,status:200,json:async()=>({items:[{...published,status:'weird'}]})});
  const invalid=await fetchSelectableCatalogTools(op,'tok');
  assert.equal(invalid.kind,'failed');assert.match(invalid.message,/无效/); // 行形状无效不猜、不当空目录
 }finally{globalThis.fetch=original;}
});
test('旧准入契约不受扩展影响：白名单与首版覆盖语义保持',()=>{
 assert.deepEqual(SELECTED_EXECUTION_TOOLS,['ticket.get','ticket.search']);
});
