// C批 C1/C2（B1路）单测：gateway-catalog adapter 三态/解析严格性/表单校验/无假数据。
// 反例锚定：白名单冒充目录、假目录（前端常量）、转发未接伪称空目录/通过。
import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseCatalogCapability,parseCatalogConnector,parseCatalogConnectorDetail,parseCatalogBinding,parseSkillSubmitReceipt,mcpRegistrationInput,capabilityUpsertInput,fetchCapabilityCatalog,fetchConnectors,registerMcpServer,putAgentBinding,submitSkillPackage}=await import(moduleUrl(new URL('../src/gateway-catalog.ts',import.meta.url)));

const op={user:'alice',role:'TENANT_ADMIN',tenant:'tenant-a'};
const cap={id:'cap.tickets.get',type:'mcp_tool',name:'ticket.get',description:'工单查询',system:'tickets',owner:'team-a',version:'1.0.0',status:'published',risk_level:'read',data_class:'internal',tenant:'tenant-a',supports_dry_run:false,requires_idempotency_key:false,compensate_tool:null,connector:'ticket-bridge',input_schema:{type:'object'},row_version:3};
const connector={name:'ticket-bridge',version:'1',endpoint:'http://127.0.0.1:9301/mcp',protocol:'mcp',auth_type:'inherit',system:'tickets',status:'active',health:'up',consecutive_failures:0,manifest_hash:'a'.repeat(64),activated_manifest_hash:'a'.repeat(64),last_probe_at:1762900000.5,last_error:null};

test('能力行严格解析：合法行通过，缺省字段取服务端默认形，非法字段拒绝',()=>{
 const parsed=parseCatalogCapability(cap);
 assert.equal(parsed.name,'ticket.get');assert.equal(parsed.row_version,3);assert.equal(parsed.connector,'ticket-bridge');
 // 状态/类型/风险/分级为必填（网关pydantic必带）；system/owner/version/tenant缺省沿用服务端默认形，不自造
 const minimal=parseCatalogCapability({id:'cap.x',name:'x',description:'d',type:'mcp_tool',status:'published',risk_level:'read',data_class:'internal',row_version:0,supports_dry_run:false,requires_idempotency_key:false});
 assert.equal(minimal.tenant,'default');assert.equal(minimal.version,'1.0.0');assert.equal(minimal.system,'');assert.equal(minimal.connector,null);
 assert.throws(()=>parseCatalogCapability({id:'cap.x',name:'x',description:'d'}),/无效/);
 for(const [key,value] of [['status','live'],['type','magic'],['risk_level','critical'],['row_version','3'],['row_version',-1],['supports_dry_run','yes'],['id',''],['description',null]])
  assert.throws(()=>parseCatalogCapability({...cap,[key]:value}),new RegExp('无效'),'field '+key+' must be rejected');
});
test('连接器与绑定解析严格：非法状态/摘要/工具行拒绝',()=>{
 assert.equal(parseCatalogConnector(connector).status,'active');
 assert.throws(()=>parseCatalogConnector({...connector,status:'live'}),/状态无效/);
 assert.throws(()=>parseCatalogConnector({...connector,manifest_hash:'zz'}),/manifest摘要无效/);
 const detail=parseCatalogConnectorDetail({...connector,tools:[{connector:'ticket-bridge',version:'1',name:'ticket.get',spec:{},read_only:true,errors:[]}]});
 assert.equal(detail.tools.length,1);
 assert.throws(()=>parseCatalogConnectorDetail({...connector,tools:[{name:'dup'},{name:'dup'}]}),/重复|无效/);
 assert.throws(()=>parseCatalogConnectorDetail({...connector,tools:[{name:'t',read_only:'yes'}]}),/读写属性无效/);
 assert.deepEqual(parseCatalogBinding({agent_id:'a1',capability_id:'cap.x',kind:'core'}),{agent_id:'a1',capability_id:'cap.x',kind:'core'});
 assert.throws(()=>parseCatalogBinding({agent_id:'a1',capability_id:'cap.x',kind:'wild'}),/无效/);
 assert.deepEqual(parseSkillSubmitReceipt({name:'s',version:'2',status:'scanned'}),{name:'s',version:'2',status:'scanned'});
 assert.throws(()=>parseSkillSubmitReceipt({name:'s',version:'2',status:'listed'}),/无效/); // 上传回执只可能是 submitted/scanned/scan_failed
});
test('MCP注册输入校验：回环端点与形状；能力登记必填与分级',()=>{
 assert.deepEqual(mcpRegistrationInput({name:'b',endpoint:'http://127.0.0.1:9301/mcp',protocol:'streamable-http',auth_type:'inherit',system:'s',version:''}),{name:'b',endpoint:'http://127.0.0.1:9301/mcp',protocol:'streamable-http',auth_type:'inherit',system:'s',version:'1'});
 assert.throws(()=>mcpRegistrationInput({name:'b',endpoint:'http://10.0.0.5:9301/mcp',protocol:'mcp',auth_type:'inherit',system:'',version:'1'}),/回环/); // 本地合成验收仅回环
 assert.throws(()=>mcpRegistrationInput({name:'b',endpoint:'ftp://127.0.0.1/x',protocol:'mcp',auth_type:'inherit',system:'',version:'1'}),/http/);
 assert.throws(()=>mcpRegistrationInput({name:'',endpoint:'http://localhost:1/',protocol:'mcp',auth_type:'inherit',system:'',version:'1'}),/名称/);
 const upsert=capabilityUpsertInput({id:'cap.t.new',name:'ticket.new',description:'d',risk_level:'write_low',data_class:'internal',compensate_tool:'ticket.undo'});
 assert.equal(upsert.type,'mcp_tool');assert.equal(upsert.compensate_tool,'ticket.undo');
 assert.throws(()=>capabilityUpsertInput({id:'cap.t.new',name:'ticket.new',description:'d',risk_level:'extreme',data_class:'internal'}),/无效/);
 assert.throws(()=>capabilityUpsertInput({id:'',name:'x',description:'d',risk_level:'read',data_class:'internal'}),/必填/);
});
const status=(code,body)=>({ok:code<400,status:code,json:async()=>body});
const withFetch=(mock,fn)=>async()=>{const original=globalThis.fetch;globalThis.fetch=mock;try{return await fn();}finally{globalThis.fetch=original;}};
test('目录读三态：转发未接=unavailable（不伪称空目录）；5xx/网络/形状无效=failed；ok=权威行',async()=>{
 await withFetch(async()=>status(404),async()=>{assert.equal((await fetchCapabilityCatalog(op)).kind,'unavailable');})();
 for(const code of [405,501])await withFetch(async()=>status(code),async()=>{assert.equal((await fetchConnectors(op,'t')).kind,'unavailable');})();
 await withFetch(async()=>status(500,{detail:'boom'}),async()=>{const read=await fetchCapabilityCatalog(op);assert.equal(read.kind,'failed');assert.match(read.message,/HTTP 500/);})();
 await withFetch(async()=>{throw new Error('network');},async()=>{assert.equal((await fetchCapabilityCatalog(op)).kind,'failed');})();
 await withFetch(async()=>status(200,{items:[cap]}),async()=>{const read=await fetchCapabilityCatalog(op);assert.equal(read.kind,'ok');assert.deepEqual(read.value.map(c=>c.name),['ticket.get']);})();
 await withFetch(async()=>status(200,[{...cap,status:'weird'}]),async()=>{const read=await fetchCapabilityCatalog(op);assert.equal(read.kind,'failed');assert.match(read.message,/无效/);})(); // 裸数组信封可，但行仍严格校验
 await withFetch(async()=>status(200,{nope:true}),async()=>{assert.equal((await fetchCapabilityCatalog(op)).kind,'failed');})(); // 信封无效不猜
});
test('写动作：未接=unavailable；409/403带detail=failed如实；成功解析回执',async()=>{
 const reg=mcpRegistrationInput({name:'b',endpoint:'http://127.0.0.1:9/mcp',protocol:'mcp',auth_type:'inherit',system:'',version:'1'});
 await withFetch(async()=>status(404),async()=>{assert.equal((await registerMcpServer(reg,op)).kind,'unavailable');})();
 await withFetch(async()=>status(409,{detail:'name_conflict: exists'}),async()=>{const read=await registerMcpServer(reg,op);assert.equal(read.kind,'failed');assert.match(read.message,/name_conflict/);})();
 await withFetch(async()=>status(201,connector),async()=>{const read=await registerMcpServer(reg,op);assert.equal(read.kind,'ok');assert.equal(read.value.status,'active');})();
 let captured;
 await withFetch(async(input,init)=>{captured={url:String(input),method:init.method,body:init.body,headers:init.headers};return status(200,{agent_id:'a1',capability_id:'cap.x',kind:'core'});},async()=>{const read=await putAgentBinding('a1','cap.x','core',op,'tok');assert.equal(read.kind,'ok');assert.match(captured.url,/\/console\/agents\/a1\/capability-bindings\/cap\.x\?kind=core$/);assert.equal(captured.method,'PUT');assert.equal(captured.headers['X-Console-Tenant'],'tenant-a');assert.equal(captured.headers['X-AI-User-Token'],'tok');})();
});
test('Skill上传：multipart字段package+提交人令牌；非tgz/无令牌不发请求；未接如实',async()=>{
 const file=new File([new Uint8Array([1,2])],'skill-a.tgz',{type:'application/gzip'});
 let captured;
 const ok=await withFetch(async(input,init)=>{captured={url:String(input),body:init.body,headers:init.headers};return status(201,{name:'skill-a',version:'1',status:'scanned'});},async()=>submitSkillPackage(file,op,'submitter-tok'))();
 assert.equal(ok.kind,'ok');assert.equal(ok.value.status,'scanned');
 assert.ok(captured.body instanceof FormData,'upload must be multipart FormData');
 assert.equal(captured.body.get('package').name,'skill-a.tgz');
 assert.equal(captured.headers['X-AI-User-Token'],'submitter-tok');
 const badType=await submitSkillPackage(new File([],'skill-a.zip'),op,'tok');
 assert.equal(badType.kind,'failed');assert.match(badType.message,/tgz/);
 const noToken=await submitSkillPackage(file,op,'');
 assert.equal(noToken.kind,'failed');assert.match(noToken.message,/令牌/);
 const notRouted=await withFetch(async()=>status(404),async()=>submitSkillPackage(file,op,'tok'))();
 assert.equal(notRouted.kind,'unavailable');assert.match(notRouted.message,/未接/);
});
test('无假数据：adapter不含任何目录常量；不可用态不带占位行',async()=>{
 const source=await import('node:fs').then(fs=>fs.readFileSync(new URL('../src/gateway-catalog.ts',import.meta.url),'utf8'));
 assert.doesNotMatch(source,/ticket\.get'|'ticket\.search/,'adapter不得内嵌工具白名单常量（fallback只在selected-admission显式标注）');
 await withFetch(async()=>status(404),async()=>{const read=await fetchCapabilityCatalog(op);assert.equal(read.kind,'unavailable');assert.equal('value'in read&&Array.isArray(read.value)?read.value.length:-1,-1,'unavailable不得携带value');})();
});

// ---- 第一级发现投影（网关 GET /capabilities 的 tools 信封）----
// 反例锚定：把 {subject,agent,tools:[]} 当 {items:[]} 解析 → 目录恒空；缺 subject/agent 的裸请求被后端 422。
test('fetchAgentVisibleTools：解析 tools 信封并逐行严格校验', async () => {
  const { fetchAgentVisibleTools } = await import(moduleUrl(new URL('../src/gateway-catalog.ts', import.meta.url)));
  const calls = [];
  const row = { capability_id: 'cap.ticket.get', name: 'ticket.get', description: '查询工单', input_schema: {}, risk_level: 'read', data_class: 'public', tenant: 'default', system: 'ticket', supports_dry_run: false, requires_idempotency_key: false };
  globalThis.fetch = async (url) => { calls.push(String(url)); return status(200, { subject: 'human:alice', agent: 'demo', tools: [row], limit: 20 }); };
  const read = await fetchAgentVisibleTools(op, 'tok', { subject: 'human:alice', agent: 'demo' });
  assert.equal(read.kind, 'ok');
  assert.deepEqual(read.value.map((r) => r.name), ['ticket.get']);
  assert.match(calls[0], /subject=human%3Aalice/);
  assert.match(calls[0], /agent=demo/);

  globalThis.fetch = async () => status(200, { subject: 'human:alice', agent: 'demo', tools: [{ name: 'x' }] });
  const invalid = await fetchAgentVisibleTools(op, 'tok', { subject: 'human:alice', agent: 'demo' });
  assert.equal(invalid.kind, 'failed'); // 行缺 capability_id/risk_level/data_class → 不猜
  assert.match(invalid.message, /无效/);

  globalThis.fetch = async () => status(200, { items: [] });
  const wrongEnvelope = await fetchAgentVisibleTools(op, 'tok', { subject: 'human:alice', agent: 'demo' });
  assert.equal(wrongEnvelope.kind, 'failed'); // items 信封不是发现投影的权威形状
  assert.match(wrongEnvelope.message, /信封无效/);
});
