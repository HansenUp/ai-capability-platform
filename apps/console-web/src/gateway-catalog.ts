/**
 * 统一能力目录 adapter（C1/C2，B1路）。目录读写的唯一前端接缝：B2 冻结 Console 转发契约后只改本文件。
 *
 * TODO(B2-contract)：以下端点与形状按 docs/evidence/weekly-builder-delivery-20261113/capability-catalog/
 * b2-server-map.md ③ 的建议切片占位（Console 照 _gateway_proxy 转发网关既有路由，网关零改动）：
 * - GET  /console/capabilities            → GW 能力目录列表（信封 {items:[Capability]} 或裸数组均接受；行形=registry.py Capability）
 * - POST /console/capabilities            → GW POST /capabilities upsert（admin；409 name_conflict / tool_spec_violation）
 * - GET  /console/mcp/servers             → GW GET /mcp/servers（active 连接器列表）
 * - GET  /console/mcp/servers/{name}      → GW GET /mcp/servers/{name}（全部版本+探活工具，ConnectorView[]）
 * - POST /console/mcp/servers             → GW POST /mcp/servers（登记+探活+合规才激活；失败保持 inactive）
 * - POST /console/mcp/servers/{name}/probe                  → GW 立即探活 active 版本
 * - POST /console/mcp/servers/{name}/versions/{v}/activate  → GW 探活+写规范校验后激活
 * - GET/PUT /console/agents/{id}/bindings[/{cid}]           → GW section48 绑定（admin；PUT kind=core|discoverable）
 * - POST /console/skills                   → GW POST /skills multipart 字段 package（未签名 tgz；提交人 X-AI-User-Token）
 * B2 报告（b2-c1c2-implementation.md）若与此不一致，以 B2 为准并回改本文件；不写死任何假目录数据。
 *
 * 三态纪律（沿 selected-admission.ts 口径）：404/405/501=转发未接（unavailable，如实呈现"未接"，
 * 绝不伪称空目录或通过）；其他非 2xx / 网络失败 / 形状无效=failed（不自动重试、不采用旧结果）。
 */
import type {Operator} from './console-client';

export type CatalogRead<T>={kind:'ok';value:T}|{kind:'unavailable';message:string}|{kind:'failed';message:string};

const object=(value:unknown):Record<string,unknown>|null=>!value||typeof value!=='object'||Array.isArray(value)?null:value as Record<string,unknown>;
const text=(value:unknown,limit:number):string|null=>typeof value==='string'&&value.length<=limit?value:null;
const bool=(value:unknown):boolean|null=>typeof value==='boolean'?value:null;
const oneOf=<T extends string>(value:unknown,allowed:readonly T[]):T|null=>allowed.includes(value as T)?value as T:null;
const HEX64=/^[a-f0-9]{64}$/;

/** GW registry.py Capability 的前端投影（目录行；未发布/退役行如实携带状态，由UI标注不可选用）。 */
export interface CatalogCapability{
 id:string;type:'mcp_tool'|'skill'|'knowledge'|'dataset'|'model'|'composite';name:string;description:string;
 system:string;owner:string;version:string;status:'draft'|'published'|'retired';
 risk_level:'read'|'write_low'|'write_high';data_class:'public'|'internal'|'confidential';tenant:string;
 supports_dry_run:boolean;requires_idempotency_key:boolean;compensate_tool:string|null;connector:string|null;
 input_schema:Record<string,unknown>;row_version:number;
}
const CAP_TYPES=['mcp_tool','skill','knowledge','dataset','model','composite'] as const;
const CAP_STATUS=['draft','published','retired'] as const;
const RISK=['read','write_low','write_high'] as const;
const DATA_CLASS=['public','internal','confidential'] as const;

export function parseCatalogCapability(raw:unknown):CatalogCapability{
 const row=object(raw);if(!row)throw new Error('目录能力行格式无效');
 const id=text(row.id,128),name=text(row.name,128),description=text(row.description,16384);
 if(!id||!name||description===null)throw new Error('目录能力标识或描述无效');
 const type=oneOf(row.type,CAP_TYPES),status=oneOf(row.status,CAP_STATUS),risk=oneOf(row.risk_level,RISK),dataClass=oneOf(row.data_class,DATA_CLASS);
 if(!type||!status||!risk||!dataClass)throw new Error('目录能力类型/状态/风险/分级字段无效');
 const schema=object(row.input_schema);if('input_schema'in row&&schema===null)throw new Error('目录能力入参Schema无效');
 const rowVersion=typeof row.row_version==='number'&&Number.isSafeInteger(row.row_version)&&row.row_version>=0?row.row_version:null;
 if(rowVersion===null)throw new Error('目录能力行版本无效');
 const supports=bool(row.supports_dry_run),requires=bool(row.requires_idempotency_key);
 if(supports===null||requires===null)throw new Error('目录能力写规范标记无效');
 return {id,type,name,description,system:text(row.system,64)??'',owner:text(row.owner,128)??'',version:text(row.version,32)??'1.0.0',
  status,risk_level:risk,data_class:dataClass,tenant:text(row.tenant,64)??'default',
  supports_dry_run:supports,requires_idempotency_key:requires,
  compensate_tool:text(row.compensate_tool,128),connector:text(row.connector,128),
  input_schema:(schema??{}) as Record<string,unknown>,row_version:rowVersion};
}

/** GW catalog.py ConnectorVersion 投影（连接器版本/激活与健康状态）。 */
export interface CatalogConnector{
 name:string;version:string;endpoint:string;protocol:'rest'|'mcp';auth_type:'inherit'|'service';system:string;
 status:'inactive'|'active';health:'unknown'|'up'|'down';consecutive_failures:number;
 manifest_hash:string|null;activated_manifest_hash:string|null;last_probe_at:number|null;last_error:string|null;
}
export interface CatalogConnectorTool{connector:string;version:string;name:string;spec:Record<string,unknown>;read_only:boolean;errors:string[]}
export interface CatalogConnectorDetail extends CatalogConnector{tools:CatalogConnectorTool[]}

function parseConnectorBase(raw:unknown):CatalogConnector{
 const row=object(raw);if(!row)throw new Error('连接器版本格式无效');
 const name=text(row.name,128),version=text(row.version,32)??'1',endpoint=text(row.endpoint,512);
 if(!name||endpoint===null)throw new Error('连接器名称或端点无效');
 const protocol=oneOf(row.protocol,['rest','mcp'] as const),auth=oneOf(row.auth_type,['inherit','service'] as const);
 if(!protocol||!auth)throw new Error('连接器协议或认证方式无效');
 const status=oneOf(row.status,['inactive','active'] as const),health=oneOf(row.health,['unknown','up','down'] as const);
 if(!status||!health)throw new Error('连接器激活或健康状态无效');
 const failures=typeof row.consecutive_failures==='number'&&Number.isSafeInteger(row.consecutive_failures)&&row.consecutive_failures>=0?row.consecutive_failures:null;
 if(failures===null)throw new Error('连接器失败计数无效');
 for(const key of ['manifest_hash','activated_manifest_hash'] as const){const value=row[key];if(value!==null&&typeof value==='string'&&!HEX64.test(value))throw new Error('连接器manifest摘要无效');}
 if(row.last_probe_at!==null&&typeof row.last_probe_at!=='number')throw new Error('连接器探活时间无效');
 return {name,version,endpoint,protocol,auth_type:auth,system:text(row.system,64)??'',status,health,consecutive_failures:failures,
  manifest_hash:row.manifest_hash===null?null:row.manifest_hash as string,
  activated_manifest_hash:row.activated_manifest_hash===null?null:row.activated_manifest_hash as string,
  last_probe_at:row.last_probe_at===null?null:row.last_probe_at as number,
  last_error:text(row.last_error,1024)};
}
export function parseCatalogConnector(raw:unknown):CatalogConnector{return parseConnectorBase(raw);}
export function parseCatalogConnectorDetail(raw:unknown):CatalogConnectorDetail{
 const base=parseConnectorBase(raw);const row=object(raw);
 const tools=Array.isArray(row?.tools)?row.tools:[];const seen=new Set<string>();
 return {...base,tools:tools.map(item=>{const t=object(item);if(!t)throw new Error('连接器工具格式无效');
  const name=text(t.name,128),connector=text(t.connector,128)??base.name,version=text(t.version,32)??base.version;
  if(!name||seen.has(name))throw new Error('连接器工具名称无效或重复');seen.add(name);
  if(typeof t.read_only!=='boolean')throw new Error('连接器工具读写属性无效');
  if(!Array.isArray(t.errors)||t.errors.some(e=>typeof e!=='string'))throw new Error('连接器工具校验结果无效');
  const spec=object(t.spec);if(spec===null&&!('spec'in t))throw new Error('连接器工具声明无效');
  return {connector,version,name,spec:(spec??{}) as Record<string,unknown>,read_only:t.read_only,errors:[...t.errors] as string[]};})};
}

/** GW Binding（section48：core=第一级预载候选；discoverable=第二级可检索）。 */
export interface CatalogBinding{agent_id:string;capability_id:string;kind:'core'|'discoverable'}
export function parseCatalogBinding(raw:unknown):CatalogBinding{
 const row=object(raw);if(!row)throw new Error('能力绑定格式无效');
 const agent=text(row.agent_id,64),cid=text(row.capability_id,128),kind=oneOf(row.kind,['core','discoverable'] as const);
 if(!agent||!cid||!kind)throw new Error('能力绑定字段无效');
 return {agent_id:agent,capability_id:cid,kind};
}

/** GW POST /skills SubmitOut 投影（上传+服务端扫描的回执）。 */
export interface SkillSubmitReceipt{name:string;version:string;status:'submitted'|'scanned'|'scan_failed'}
export function parseSkillSubmitReceipt(raw:unknown):SkillSubmitReceipt{
 const row=object(raw);if(!row)throw new Error('Skill上传回执格式无效');
 const name=text(row.name,64),version=text(row.version,32),status=oneOf(row.status,['submitted','scanned','scan_failed'] as const);
 if(!name||!version||!status)throw new Error('Skill上传回执字段无效');
 return {name,version,status};
}

/** MCP Server 注册卡表单 → GW McpServerIn（connectors.py:198-205）。前端仅做形状校验，探活/激活由服务端判定。 */
export interface McpServerRegistration{name:string;endpoint:string;protocol:'streamable-http'|'mcp'|'rest'|'http';auth_type:'inherit'|'service';system:string;version:string}
export function mcpRegistrationInput(form:{name:string;endpoint:string;protocol:string;auth_type:string;system:string;version:string}):McpServerRegistration{
 const name=form.name.trim(),endpoint=form.endpoint.trim(),system=form.system.trim(),version=(form.version.trim()||'1');
 if(!name||name.length>128)throw new Error('连接器名称须为1-128字符');
 if(!/^https?:\/\//.test(endpoint)||endpoint.length>512||!isLoopbackHost(endpoint))
  throw new Error('端点须为 http(s) URL；本地合成验收仅允许回环地址（127.0.0.1/localhost/[::1]）');
 const protocol=oneOf(form.protocol,['streamable-http','mcp','rest','http'] as const),auth=oneOf(form.auth_type,['inherit','service'] as const);
 if(!protocol||!auth)throw new Error('协议或认证方式无效');
 if(system.length>64||version.length>32)throw new Error('业务系统或版本超长');
 return {name,endpoint,protocol,auth_type:auth,system,version};
}
function isLoopbackHost(endpoint:string):boolean{
 try{const host=new URL(endpoint).hostname;return host==='localhost'||host==='127.0.0.1'||host==='[::1]'||host==='::1';}catch{return false;}
}

/** 能力登记表单 → GW Capability upsert 请求体（registry.py；status 固定按表单选择，服务端仍做spec校验）。 */
export interface CapabilityUpsertInput extends Partial<CatalogCapability>{id:string;name:string;description:string}
export function capabilityUpsertInput(form:Record<string,string>):CapabilityUpsertInput{
 const id=form.id?.trim(),name=form.name?.trim(),description=form.description?.trim();
 if(!id||id.length>128||!name||name.length>128||!description||description.length>16384)throw new Error('能力 id / 工具名 / 描述必填且不超限');
 const risk=oneOf(form.risk_level,['read','write_low','write_high'] as const),dataClass=oneOf(form.data_class,['public','internal','confidential'] as const);
 if(!risk||!dataClass)throw new Error('风险级别或数据分级无效');
 return {id,name,description,risk_level:risk,data_class:dataClass,
  ...(form.system?.trim()?{system:form.system.trim().slice(0,64)}:{}),
  ...(form.owner?.trim()?{owner:form.owner.trim().slice(0,128)}:{}),
  ...(form.version?.trim()?{version:form.version.trim().slice(0,32)}:{}),
  ...(form.connector?.trim()?{connector:form.connector.trim().slice(0,128)}:{}),
  ...(form.compensate_tool?.trim()?{compensate_tool:form.compensate_tool.trim().slice(0,128)}:{}),
  type:'mcp_tool'};
}

const catalogHeaders=(op:Operator,token?:string):Record<string,string>=>({'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,...(token&&token.trim()?{'X-AI-User-Token':token.trim()}:{})});
const NOT_FORWARDED=[404,405,501] as const;

async function catalogFetch(path:string,init:RequestInit,op:Operator,token:string|undefined,timeoutMs=25000):Promise<Response>{
 const active=new AbortController(),timer=setTimeout(()=>active.abort(),timeoutMs);
 try{return await fetch('/console'+path,{...init,cache:'no-store',redirect:'error',signal:active.signal,headers:{...catalogHeaders(op,token),...(init.headers as Record<string,string>|undefined)}});}
 finally{clearTimeout(timer);}
}
async function errorDetail(response:Response):Promise<string>{
 try{const body=await response.json();const detail=object(body)?.detail;return typeof detail==='string'?detail.slice(0,300):'';}catch{return '';}
}
/** 读三态：转发未接（404/405/501）=unavailable；其余非2xx/异常=failed。 */
async function readJson<T>(path:string,op:Operator,token:string|undefined,parse:(raw:unknown)=>T,timeoutMs?:number):Promise<CatalogRead<T>>{
 let response:Response;
 try{response=await catalogFetch(path,{method:'GET'},op,token,timeoutMs);}
 catch{return {kind:'failed',message:'目录读取失败或中断；未采用任何旧结果。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))return {kind:'unavailable',message:'目录转发路由未接（HTTP '+response.status+'；B2契约接入前如实呈现，无目录数据）。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：目录读取未通过，未采用旧结果。')};}
 try{return {kind:'ok',value:parse(await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'目录响应形状无效，未采用。')};}
}
/** 写三态：转发未接=unavailable（未发出任何变更或已明确被拒）；2xx=ok；其余=failed（结果未知，不自动重试）。 */
async function writeJson<T>(path:string,method:'POST'|'PUT'|'DELETE',body:unknown,op:Operator,token:string|undefined,parse:(raw:unknown)=>T):Promise<CatalogRead<T>>{
 let response:Response;
 // fetch 对字符串 body 默认 text/plain，FastAPI 会按“缺 JSON body”判 422；写请求必须显式声明 application/json。
 try{response=await catalogFetch(path,{method,body:body===undefined?undefined:JSON.stringify(body),
   ...(body===undefined?{}:{headers:{'Content-Type':'application/json'}})},op,token);}
 catch{return {kind:'failed',message:'目录写入失败或中断；结果未知，请只读核对服务端状态，未自动重试。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))return {kind:'unavailable',message:'目录转发路由未接（HTTP '+response.status+'；B2契约接入前该动作不可用）。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：变更被拒绝或结果未知；请只读核对。')};}
 try{return {kind:'ok',value:parse(response.status===204?{}:await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'目录写入回执形状无效；结果未知，请只读核对。')};}
}

const capabilityList=(raw:unknown):CatalogCapability[]=>{
 const rows=Array.isArray(raw)?raw:(object(raw)?.items??null);
 if(!rows||!Array.isArray(rows))throw new Error('能力目录列表信封无效');
 return rows.map(parseCatalogCapability);
};
/** 目录能力列表（B2转发 GET /capabilities；TODO(B2-contract)）。 */
export function fetchCapabilityCatalog(op:Operator,token?:string):Promise<CatalogRead<CatalogCapability[]>>{return readJson('/capabilities',op,token,capabilityList);}
/** 第一级发现投影行（网关 to_tool_spec + tenant/system）：只有工具语义字段，没有目录状态/版本。 */
export interface AgentVisibleTool { capability_id: string; name: string; description: string; input_schema: Record<string, unknown>; risk_level: 'read' | 'write_low' | 'write_high'; data_class: string; tenant: string; system: string; supports_dry_run: boolean; requires_idempotency_key: boolean }
function visibleToolList(raw: unknown): AgentVisibleTool[] {
 const body = raw as {tools?: unknown} | null;
 if (!body || !Array.isArray(body.tools)) throw new Error('能力目录列表信封无效（缺少 tools 数组）');
 return body.tools.map((row) => {
  const r = row as Record<string, unknown>;
  const id = typeof r.capability_id === 'string' && r.capability_id ? r.capability_id : null;
  const name = typeof r.name === 'string' && r.name ? r.name : null;
  const risk = r.risk_level === 'read' || r.risk_level === 'write_low' || r.risk_level === 'write_high' ? r.risk_level : null;
  const dc = typeof r.data_class === 'string' && r.data_class ? r.data_class : null;
  if (!id || !name || !risk || !dc) throw new Error('能力目录行字段无效，未采用。');
  return { capability_id: id, name, risk_level: risk, data_class: dc,
   description: typeof r.description === 'string' ? r.description : '',
   input_schema: (r.input_schema && typeof r.input_schema === 'object' ? r.input_schema : {}) as Record<string, unknown>,
   tenant: typeof r.tenant === 'string' ? r.tenant : '', system: typeof r.system === 'string' ? r.system : '',
   supports_dry_run: r.supports_dry_run === true, requires_idempotency_key: r.requires_idempotency_key === true };
 });
}
/** 按 Agent 的第一级发现投影（网关 GET /capabilities 必须带 subject+agent）：目录页「该 Agent 可见工具」。
    与 fetchCapabilityCatalog 分开，避免改动 C-CAP-05 selected 目录既有契约。 */
export function fetchAgentVisibleCapabilities(op:Operator,token:string|undefined,target:{subject:string;agent:string}):Promise<CatalogRead<CatalogCapability[]>>{
 const query=new URLSearchParams({subject:target.subject,agent:target.agent});
 return readJson('/capabilities?'+query.toString(),op,token,capabilityList);}
export function fetchAgentVisibleTools(op:Operator,token:string|undefined,target:{subject:string;agent:string}):Promise<CatalogRead<AgentVisibleTool[]>>{
 const query=new URLSearchParams({subject:target.subject,agent:target.agent});
 return readJson('/capabilities?'+query.toString(),op,token,visibleToolList);}
/** 能力登记 upsert（B2转发 POST /capabilities；TODO(B2-contract)）。 */
export function upsertCapability(input:CapabilityUpsertInput,op:Operator,token?:string):Promise<CatalogRead<CatalogCapability>>{return writeJson('/capabilities','POST',input,op,token,parseCatalogCapability);}

const connectorList=(raw:unknown):CatalogConnector[]=>{if(!Array.isArray(raw))throw new Error('连接器列表格式无效');return raw.map(parseCatalogConnector);};
/** active 连接器列表（B2转发 GET /mcp/servers；TODO(B2-contract)）。 */
export function fetchConnectors(op:Operator,token?:string):Promise<CatalogRead<CatalogConnector[]>>{return readJson('/mcp/servers',op,token,connectorList);}
const connectorDetail=(raw:unknown):CatalogConnectorDetail[]=>{if(!Array.isArray(raw))throw new Error('连接器版本列表格式无效');return raw.map(parseCatalogConnectorDetail);};
/** 某连接器全部版本+探活工具（B2转发 GET /mcp/servers/{name}；TODO(B2-contract)）。 */
export function fetchConnectorDetail(name:string,op:Operator,token?:string):Promise<CatalogRead<CatalogConnectorDetail[]>>{return readJson('/mcp/servers/'+encodeURIComponent(name),op,token,connectorDetail);}
/** 注册 MCP Server（登记+服务端真实探活+写规范校验通过才激活；失败保持 inactive 并带回原因；TODO(B2-contract)）。 */
export function registerMcpServer(form:McpServerRegistration,op:Operator,token?:string):Promise<CatalogRead<CatalogConnector>>{return writeJson('/mcp/servers','POST',form,op,token,parseCatalogConnector);}
/** 立即探活 active 版本（TODO(B2-contract)）。 */
export function probeMcpServer(name:string,op:Operator,token?:string):Promise<CatalogRead<CatalogConnectorDetail>>{return writeJson('/mcp/servers/'+encodeURIComponent(name)+'/probe','POST',undefined,op,token,parseCatalogConnectorDetail);}
/** 探活+合规校验后激活指定版本（TODO(B2-contract)）。 */
export function activateMcpVersion(name:string,version:string,op:Operator,token?:string):Promise<CatalogRead<CatalogConnectorDetail>>{return writeJson('/mcp/servers/'+encodeURIComponent(name)+'/versions/'+encodeURIComponent(version)+'/activate','POST',undefined,op,token,parseCatalogConnectorDetail);}

const bindingList=(raw:unknown):CatalogBinding[]=>{if(!Array.isArray(raw))throw new Error('绑定列表格式无效');return raw.map(parseCatalogBinding);};
/** 某 Agent 的能力绑定（B2转发 GET /agents/{id}/bindings；TODO(B2-contract)）。 */
export function fetchAgentBindings(agentId:string,op:Operator,token?:string):Promise<CatalogRead<CatalogBinding[]>>{return readJson('/agents/'+encodeURIComponent(agentId)+'/capability-bindings',op,token,bindingList);}
/** section48 core/discoverable 绑定（admin 动作；TODO(B2-contract)）。 */
export function putAgentBinding(agentId:string,capabilityId:string,kind:'core'|'discoverable',op:Operator,token?:string):Promise<CatalogRead<CatalogBinding>>{
 return writeJson('/agents/'+encodeURIComponent(agentId)+'/capability-bindings/'+encodeURIComponent(capabilityId)+'?kind='+kind,'PUT',{agent_id:agentId,capability_id:capabilityId,kind},op,token,parseCatalogBinding);}

/** 解除能力绑定（撤权动作；网关 DELETE 204，无回执体）。 */
export async function deleteAgentBinding(agentId:string,capabilityId:string,kind:'core'|'discoverable',op:Operator,token?:string):Promise<CatalogRead<{removed:true}>>{
 const path='/agents/'+encodeURIComponent(agentId)+'/capability-bindings/'+encodeURIComponent(capabilityId)+'?kind='+kind;
 let response:Response;
 try{response=await catalogFetch(path,{method:'DELETE'},op,token);}
 catch{return {kind:'failed',message:'撤权请求失败或中断；结果未知，请只读核对绑定列表，未自动重试。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))
  return {kind:'unavailable',message:'目录转发路由未接（HTTP '+response.status+'）；撤权不可用，未产生变更。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：撤权被拒绝或结果未知；请只读核对。')};}
 return {kind:'ok',value:{removed:true}};
}

/** Skill 包上传（multipart 字段 package；提交人身份取 X-AI-User-Token；TODO(B2-contract)）。 */
export async function submitSkillPackage(file:File,op:Operator,token:string|undefined):Promise<CatalogRead<SkillSubmitReceipt>>{
 if(!/\.t(gz|ar\.gz)$/i.test(file.name))return {kind:'failed',message:'仅支持未签名 .tgz 源包；未上传任何文件。'};
 if(!token||!token.trim())return {kind:'failed',message:'Skill 上传需要提交人用户令牌（X-AI-User-Token）；未上传任何文件。'};
 const form=new FormData();form.append('package',file,file.name);
 let response:Response;
 try{response=await catalogFetch('/skills',{method:'POST',body:form},op,token);}
 catch{return {kind:'failed',message:'Skill 上传失败或中断；结果未知，请先在列表按名版本核对，未自动重试。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))return {kind:'unavailable',message:'Skill 上传转发路由未接（HTTP '+response.status+'；B2契约接入前不可提交，未上传任何包）。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：上传被拒绝；包未入库。')};}
 try{return {kind:'ok',value:parseSkillSubmitReceipt(await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'上传回执形状无效；请按名版本只读核对，未自动重试。')};}
}
