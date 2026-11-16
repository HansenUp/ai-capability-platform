/**
 * 能力工厂 F3 adapter（Schema 同步评审 / 调用测试台 / Skill 沙箱试跑）——前端唯一接缝。
 *
 * 端点与形状**已按 B2 实装对齐**（2026-11-13，网关 connectors.py/invoke_test.py/skill_sandbox.py
 * + Console capability_factory_f3_proxy_v1.py）：
 * - POST /console/mcp/servers/{name}/schema-sync                → 快照 SchemaSyncRecord（pending）
 * - GET  /console/mcp/servers/{name}/schema-sync                → SchemaSyncRecord[]
 * - POST /console/mcp/servers/{name}/schema-sync/review         → {sync, updated_capability_ids}
 * - POST /console/capabilities/{cid}/invoke-test                → InvokeTestOut（test_invocation 恒 true）
 * - GET  /console/capabilities/{cid}/invoke-tests               → InvokeTestRecord[]
 * - POST /console/skills/{n}/versions/{v}/sandbox-run           → SandboxRunOut
 * - GET  /console/skills/{n}/versions/{v}/sandbox-runs          → SkillSandboxRecord[]
 *
 * 三态纪律（沿 gateway-catalog.ts / selected-admission.ts）：404/405/501=转发未接（unavailable，
 * 如实呈现"未接"，绝不伪称空结果或成功）；其他非 2xx / 网络失败 / 形状无效=failed（不自动重试、
 * 不采用旧结果、不编造 diff/输出/审计）。前端只做展示投影与形状校验，判定一律以服务端为准。
 */
import type {Operator} from './console-client';

export type F3Read<T>={kind:'ok';value:T}|{kind:'unavailable';message:string}|{kind:'failed';message:string};

const object=(value:unknown):Record<string,unknown>|null=>!value||typeof value!=='object'||Array.isArray(value)?null:value as Record<string,unknown>;
const text=(value:unknown,limit:number):string|null=>typeof value==='string'&&value.length<=limit?value:null;
const optText=(value:unknown,limit:number):string|null=>value===null||value===undefined?'':(text(value,limit)??(value===undefined||value===null?'':(typeof value==='string'?value:null)));
const HEX64=/^[a-f0-9]{64}$/;
const integer=(value:unknown):number|null=>typeof value==='number'&&Number.isSafeInteger(value)?value:null;

// ---- Schema 同步快照与 diff（F3-MCP-01..03）----

export interface SchemaParamChange{param:string;kind:string;old:unknown;new:unknown}
export interface SchemaToolRef{name:string;schema:Record<string,unknown>}
export interface SchemaChangedTool{name:string;changes:SchemaParamChange[]}
export interface SchemaDiff{
 added:SchemaToolRef[];changed:SchemaChangedTool[];removed:SchemaToolRef[];baseline_empty:boolean;
}
export interface SchemaSyncRecord{
 id:string;connector:string;connector_version:string;base_manifest_hash:string|null;
 tools:Record<string,unknown>[];tools_digest:string;diff:SchemaDiff;
 status:'pending'|'confirmed'|'rejected';created_at:number;
 reviewed_at:number|null;reviewed_by:string|null;review_note:string|null;
}

const schemaToolRefs=(raw:unknown):SchemaToolRef[]=>{
 if(!Array.isArray(raw))throw new Error('Schema 快照工具清单无效');
 return raw.map(item=>{const row=object(item);const name=row?text(row.name,128):null;
  if(!row||!name)throw new Error('Schema 工具条目无效');
  const schema=object(row.schema);if('schema' in row&&schema===null)throw new Error('Schema 工具入参无效');
  return {name,schema:(schema??{}) as Record<string,unknown>};});
};
const schemaChanged=(raw:unknown):SchemaChangedTool[]=>{
 if(!Array.isArray(raw))throw new Error('Schema 变更清单无效');
 return raw.map(item=>{const row=object(item);const name=row?text(row.name,128):null;
  if(!row||!name)throw new Error('Schema 变更条目无效');
  const changes=Array.isArray(row.changes)?row.changes:null;
  if(changes===null)throw new Error('Schema 参数变更清单无效');
  return {name,changes:changes.map(ch=>{const c=object(ch);const param=c?text(c.param,128):null;const kind=c?text(c.kind,64):null;
   if(!c||!param||!kind)throw new Error('Schema 参数变更项无效');
   return {param,kind,old:c.old??null,new:c.new??null};})};});
};
export function parseSchemaDiff(raw:unknown):SchemaDiff{
 const row=object(raw);if(!row)throw new Error('Schema diff 格式无效');
 if(typeof row.baseline_empty!=='boolean')throw new Error('Schema diff 基线标记无效');
 return {added:schemaToolRefs(row.added),changed:schemaChanged(row.changed),removed:schemaToolRefs(row.removed),baseline_empty:row.baseline_empty};
}
export function parseSchemaSyncRecord(raw:unknown):SchemaSyncRecord{
 const row=object(raw);if(!row)throw new Error('Schema 快照格式无效');
 const id=text(row.id,64),connector=text(row.connector,128),version=text(row.connector_version,32),digest=text(row.tools_digest,64);
 const status=row.status;const st=status==='pending'||status==='confirmed'||status==='rejected'?status:null;
 if(!id||!connector||!version||!digest||!HEX64.test(digest)||!st)throw new Error('Schema 快照标识/状态/摘要无效');
 if(!Array.isArray(row.tools))throw new Error('Schema 快照工具清单无效');
 const base=row.base_manifest_hash;if(base!==null&&(typeof base!=='string'||!HEX64.test(base)))throw new Error('Schema 快照基线摘要无效');
 const createdAt=typeof row.created_at==='number'?row.created_at:null;if(createdAt===null)throw new Error('Schema 快照时间无效');
 const reviewedAt=row.reviewed_at===null?null:(typeof row.reviewed_at==='number'?row.reviewed_at:null);
 return {id,connector,connector_version:version,base_manifest_hash:base as string|null,
  tools:row.tools.map(t=>{const o=object(t);if(!o)throw new Error('Schema 快照工具无效');return o;}),
  tools_digest:digest,diff:parseSchemaDiff(row.diff),status:st,created_at:createdAt,reviewed_at:reviewedAt,
  reviewed_by:row.reviewed_by===null?null:text(row.reviewed_by,256),review_note:row.review_note===null?null:text(row.review_note,512)};
}

/** 手动同步（真实拉取 server Schema → pending 快照 + diff；失败 409 原样呈现）。 */
export function startSchemaSync(name:string,op:Operator):Promise<F3Read<SchemaSyncRecord>>{
 return f3Write('/mcp/servers/'+encodeURIComponent(name)+'/schema-sync','POST',undefined,op,parseSchemaSyncRecord);
}
/** 快照历史（pending 存在=漂移待评审期）。 */
export function fetchSchemaSyncs(name:string,op:Operator):Promise<F3Read<SchemaSyncRecord[]>>{
 return f3Read('/mcp/servers/'+encodeURIComponent(name)+'/schema-sync',op,raw=>{
  if(!Array.isArray(raw))throw new Error('Schema 快照列表格式无效');return raw.map(parseSchemaSyncRecord);});
}
export interface SchemaReviewReceipt{sync:SchemaSyncRecord;updated_capability_ids:string[]}
/** 评审（confirm 才更新能力定义；reject 保持旧版）。expected_sync_id 乐观并发由服务端判定 409。 */
export function reviewSchemaSync(name:string,decision:'confirm'|'reject',expectedSyncId:string,note:string,op:Operator):Promise<F3Read<SchemaReviewReceipt>>{
 return f3Write('/mcp/servers/'+encodeURIComponent(name)+'/schema-sync/review','POST',
  {decision,expected_sync_id:expectedSyncId,...(note.trim()?{note:note.trim().slice(0,512)}:{})},op,raw=>{
   const row=object(raw);if(!row)throw new Error('Schema 评审回执格式无效');
   const ids=Array.isArray(row.updated_capability_ids)?row.updated_capability_ids:null;
   if(ids===null||ids.some(x=>typeof x!=='string'))throw new Error('Schema 评审回执更新清单无效');
   return {sync:parseSchemaSyncRecord(row.sync),updated_capability_ids:ids as string[]};});
}

// ---- 调用测试台（F3-MCP-05/06）----

export interface InvokeTestOutcome{
 ok:boolean;status_code:number;output:unknown;preview:Record<string,unknown>;
 duration_ms:number;test_invocation:boolean;audit_id:string;capability_id:string;
}
export function parseInvokeTestOutcome(raw:unknown):InvokeTestOutcome{
 const row=object(raw);if(!row)throw new Error('试跑回执格式无效');
 if(typeof row.ok!=='boolean'||typeof row.test_invocation!=='boolean')throw new Error('试跑回执结果标记无效');
 const code=integer(row.status_code),duration=typeof row.duration_ms==='number'?row.duration_ms:null;
 const audit=text(row.audit_id,64),cid=text(row.capability_id,128);
 if(code===null||duration===null||!audit||!cid)throw new Error('试跑回执状态/耗时/审计引用无效');
 const preview=object(row.preview);if(preview===null)throw new Error('试跑脱敏预览无效');
 return {ok:row.ok,status_code:code,output:row.output??null,preview,duration_ms:duration,
  test_invocation:row.test_invocation,audit_id:audit,capability_id:cid};
}
/** 发起一次试跑（真实通道；写级须 dryRunDeclared 且能力声明 supports_dry_run——服务端二次判定）。 */
export function runInvokeTest(capabilityId:string,args:Record<string,unknown>,dryRunDeclared:boolean,op:Operator,userToken:string|undefined):Promise<F3Read<InvokeTestOutcome>>{
 if(!userToken||!userToken.trim())return Promise.resolve({kind:'failed',message:'测试台需要终端用户令牌（网关以用户身份做 PDP 判定）；未发起任何调用。'});
 return f3Write('/capabilities/'+encodeURIComponent(capabilityId)+'/invoke-test','POST',
  {arguments:args,dry_run_declared:dryRunDeclared},op,parseInvokeTestOutcome,userToken);
}
export interface InvokeTestRecord{
 id:string;capability_id:string;tool:string;actor:string;operator:string;
 risk_level:'read'|'write_low'|'write_high';dry_run_declared:boolean;
 status_code:number;ok:boolean;duration_ms:number;output_digest:string|null;
 error_code:string|null;created_at:number;
}
export function parseInvokeTestRecord(raw:unknown):InvokeTestRecord{
 const row=object(raw);if(!row)throw new Error('试跑审计行格式无效');
 const id=text(row.id,64),cid=text(row.capability_id,128),tool=text(row.tool,128);
 const risk=row.risk_level==='read'||row.risk_level==='write_low'||row.risk_level==='write_high'?row.risk_level:null;
 const code=integer(row.status_code),duration=typeof row.duration_ms==='number'?row.duration_ms:null;
 const createdAt=typeof row.created_at==='number'?row.created_at:null;
 if(!id||!cid||!tool||!risk||code===null||duration===null||createdAt===null||typeof row.ok!=='boolean'||typeof row.dry_run_declared!=='boolean')
  throw new Error('试跑审计行字段无效');
 return {id,capability_id:cid,tool,actor:text(row.actor,256)??'',operator:text(row.operator,256)??'',risk_level:risk,
  dry_run_declared:row.dry_run_declared,status_code:code,ok:row.ok,duration_ms:duration,
  output_digest:row.output_digest===null?null:text(row.output_digest,64),error_code:row.error_code===null?null:text(row.error_code,64),created_at:createdAt};
}
/** 试跑审计（append-only，最新在前）。 */
export function fetchInvokeTests(capabilityId:string,op:Operator):Promise<F3Read<InvokeTestRecord[]>>{
 return f3Read('/capabilities/'+encodeURIComponent(capabilityId)+'/invoke-tests',op,raw=>{
  if(!Array.isArray(raw))throw new Error('试跑审计列表格式无效');return raw.map(parseInvokeTestRecord);});
}

// ---- Skill 沙箱试跑（F3-SKL-01/02）----

export interface SandboxRunOutcome{
 audit_id:string;name:string;version:string;mode:'code'|'instructional';executable:boolean;
 output:Record<string,unknown>;exit_code:number|null;timed_out:boolean;duration_ms:number;
 sandbox_level:string;network_isolated:boolean;s9_state_touched:boolean;
 skill_md_excerpt:string|null;sample_cases:Record<string,unknown>[];
}
export function parseSandboxRunOutcome(raw:unknown):SandboxRunOutcome{
 const row=object(raw);if(!row)throw new Error('沙箱回执格式无效');
 const audit=text(row.audit_id,64),name=text(row.name,64),version=text(row.version,32);
 const mode=row.mode==='code'||row.mode==='instructional'?row.mode:null;
 if(!audit||!name||!version||!mode||typeof row.executable!=='boolean'||typeof row.timed_out!=='boolean'
  ||typeof row.network_isolated!=='boolean'||typeof row.s9_state_touched!=='boolean')
  throw new Error('沙箱回执字段无效');
 const duration=typeof row.duration_ms==='number'?row.duration_ms:null;if(duration===null)throw new Error('沙箱回执耗时无效');
 const output=object(row.output);if(output===null)throw new Error('沙箱回执输出无效');
 const exit=row.exit_code===null?null:integer(row.exit_code);
 const cases=Array.isArray(row.sample_cases)?row.sample_cases:null;
 if(cases===null)throw new Error('沙箱回执样例无效');
 return {audit_id:audit,name,version,mode,executable:row.executable,output,
  exit_code:exit,timed_out:row.timed_out,duration_ms:duration,
  sandbox_level:text(row.sandbox_level,64)??'process-isolated',network_isolated:row.network_isolated,
  s9_state_touched:row.s9_state_touched,skill_md_excerpt:text(row.skill_md_excerpt,2000),
  sample_cases:cases.map(c=>{const o=object(c);if(!o)throw new Error('沙箱样例无效');return o;})};
}
/** 沙箱试跑（有 scripts/ 真实隔离执行，无则如实不可执行）。 */
export function runSkillSandbox(name:string,version:string,sampleInput:string,entrypoint:string,op:Operator):Promise<F3Read<SandboxRunOutcome>>{
 return f3Write('/skills/'+encodeURIComponent(name)+'/versions/'+encodeURIComponent(version)+'/sandbox-run','POST',
  {...(sampleInput?{sample_input:sampleInput.slice(0,8000)}:{}),...(entrypoint.trim()?{entrypoint:entrypoint.trim().slice(0,256)}:{})},
  op,parseSandboxRunOutcome);
}
export interface SkillSandboxRecord{
 id:string;name:string;version:string;mode:'code'|'instructional';entrypoint:string|null;
 exit_code:number|null;timed_out:boolean;duration_ms:number;error_code:string|null;operator:string;created_at:number;
}
export function parseSkillSandboxRecord(raw:unknown):SkillSandboxRecord{
 const row=object(raw);if(!row)throw new Error('沙箱审计行格式无效');
 const id=text(row.id,64),name=text(row.name,64),version=text(row.version,32);
 const mode=row.mode==='code'||row.mode==='instructional'?row.mode:null;
 const duration=typeof row.duration_ms==='number'?row.duration_ms:null;
 const createdAt=typeof row.created_at==='number'?row.created_at:null;
 if(!id||!name||!version||!mode||duration===null||createdAt===null||typeof row.timed_out!=='boolean')throw new Error('沙箱审计行字段无效');
 return {id,name,version,mode,entrypoint:row.entrypoint===null?null:text(row.entrypoint,256),
  exit_code:row.exit_code===null?null:integer(row.exit_code),timed_out:row.timed_out,duration_ms:duration,
  error_code:row.error_code===null?null:text(row.error_code,64),operator:text(row.operator,256)??'',created_at:createdAt};
}
/** 沙箱审计（append-only，最新在前）。 */
export function fetchSandboxRuns(name:string,version:string,op:Operator):Promise<F3Read<SkillSandboxRecord[]>>{
 return f3Read('/skills/'+encodeURIComponent(name)+'/versions/'+encodeURIComponent(version)+'/sandbox-runs',op,raw=>{
  if(!Array.isArray(raw))throw new Error('沙箱审计列表格式无效');return raw.map(parseSkillSandboxRecord);});
}

// ---- HTTP 三态（沿 gateway-catalog.ts 口径；测试台额外带终端用户令牌）----

const headers=(op:Operator,userToken?:string):Record<string,string>=>(
 {'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,
  ...(userToken&&userToken.trim()?{'X-AI-User-Token':userToken.trim()}:{})});
const NOT_FORWARDED=[404,405,501] as const;

async function f3Fetch(path:string,init:RequestInit,op:Operator,userToken?:string,timeoutMs=25000):Promise<Response>{
 const active=new AbortController(),timer=setTimeout(()=>active.abort(),timeoutMs);
 try{return await fetch('/console'+path,{...init,cache:'no-store',redirect:'error',signal:active.signal,
  headers:{...headers(op,userToken),...(init.headers as Record<string,string>|undefined)}});}
 finally{clearTimeout(timer);}
}
async function errorDetail(response:Response):Promise<string>{
 try{const detail=object(await response.json())?.detail;return typeof detail==='string'?detail.slice(0,300):'';}catch{return '';}
}
async function f3Read<T>(path:string,op:Operator,parse:(raw:unknown)=>T):Promise<F3Read<T>>{
 let response:Response;
 try{response=await f3Fetch(path,{method:'GET'},op);}
 catch{return {kind:'failed',message:'读取失败或中断；未采用任何旧结果。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))
  return {kind:'unavailable',message:'F3 转发路由未接（HTTP '+response.status+'）；如实呈现"未接"，无数据。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：读取未通过，未采用旧结果。')};}
 try{return {kind:'ok',value:parse(await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'响应形状无效，未采用。')};}
}
async function f3Write<T>(path:string,method:'POST',body:unknown,op:Operator,parse:(raw:unknown)=>T,userToken?:string):Promise<F3Read<T>>{
 let response:Response;
 // fetch 对字符串 body 默认 text/plain，FastAPI 会按“缺 JSON body”判 422（页面曾因此一律失败）。
 try{response=await f3Fetch(path,{method,body:body===undefined?undefined:JSON.stringify(body),
   ...(body===undefined?{}:{headers:{'Content-Type':'application/json'}})},op,userToken);}
 catch{return {kind:'failed',message:'请求失败或中断；结果未知，请只读核对服务端审计，未自动重试。'};}
 if(NOT_FORWARDED.includes(response.status as 404|405|501))
  return {kind:'unavailable',message:'F3 转发路由未接（HTTP '+response.status+'）；该动作不可用，未产生变更。'};
 if(!response.ok){const detail=await errorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'：被拒绝或结果未知；请只读核对。')};}
 try{return {kind:'ok',value:parse(await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'回执形状无效；结果未知，请只读核对。')};}
}

// ---- 纯函数层（判据反例锚点，先于 UI 实现）----

/** JSON Schema → 表单字段（不猜类型、不造默认值；非 object 返回空 = 原始 JSON 兜底）。 */
export interface SchemaField{name:string;label:string;type:'string'|'number'|'integer'|'boolean'|'object'|'array'|'unknown';required:boolean;description:string;hasDefault:boolean}
export function schemaFormFields(schema:Record<string,unknown>):SchemaField[]{
 const props=object(schema.properties);if(schema.type!=='object'||!props)return [];
 const required=Array.isArray(schema.required)?new Set(schema.required.filter(x=>typeof x==='string') as string[]):new Set<string>();
 return Object.entries(props).map(([name,raw])=>{
  const spec=object(raw);
  const type=['string','number','integer','boolean','object','array'].includes(String(spec?.type))?spec?.type as SchemaField['type']:'unknown';
  return {name,label:name,type,required:required.has(name),description:(spec?text(spec.description,1024):null)??'',hasDefault:!!spec&&'default' in spec};});
}
/** 试跑发起前守卫（写级必须显式声明 dry_run 且能力声明支持；服务端仍二次判定）。 */
export function invokeGate(capability:{risk_level:'read'|'write_low'|'write_high';supports_dry_run:boolean},dryRunDeclared:boolean):
 {allowed:true}|{allowed:false;reason:string}{
 if(capability.risk_level==='read')return {allowed:true};
 if(!capability.supports_dry_run)return {allowed:false,reason:'该能力未声明 supports_dry_run：测试台不可发起写级试跑（服务端同样拒绝）。'};
 if(!dryRunDeclared)return {allowed:false,reason:'写级能力必须在测试台显式声明 dry_run=true（影响预演，不产生业务写）。'};
 return {allowed:true};
}
/** diff 摘要（UI 首行展示；不做判定，判定以服务端 diff 为准）。 */
export function diffSummary(diff:SchemaDiff):string{
 if(diff.baseline_empty&&diff.added.length===0&&diff.changed.length===0&&diff.removed.length===0)return '首次同步（基线为空）';
 return '新增 '+diff.added.length+' / 变更 '+diff.changed.length+' / 删除 '+diff.removed.length;
}
