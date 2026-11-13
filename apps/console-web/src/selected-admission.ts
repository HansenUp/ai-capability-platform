/**
 * selected工具执行准入读取适配器（前端读模型）。
 *
 * 契约已由B2冻结（父接线2026-11-11对齐）：
 * - Console GET /console/agents/{a}/versions/{v}/selected-admission 与
 *   GET /console/builder/sessions/{id}/selected-admission（服务端已做身份/漂移409校验）
 * - 200回执：{protocol:"selected-admission-v1",agent_id,version,tenant_id,subject,
 *   config_digest,catalog_digest,admission:{decision:"admitted",reason_code:null,
 *   tools:[{name,schema_digest,decision:"allow"}]},executes_actions,quality_eligible,
 *   authorizes_actions:false,effective_tools,tool_mode,
 *   console_binding:{revision,status,session_revision}}
 * - 拒绝：HTTP 403/409/502，体{detail:"<CODE>: 说明",code:"<CODE>"}
 *   code∈{REVOKED,UNAVAILABLE,SCHEMA_STALE,UNSUPPORTED_TOOL}
 *   父接缝（xreview①）：Console透传需保留code；若Console错误体仅含{detail}，
 *   parseDenial按detail的"<CODE>: "冻结前缀互验提取，仍无法判定即failed，不猜测。
 * - deny投影binding=null：拒绝不携带真实版本绑定，UI不得显示"绑定 revision 0"类伪造值。
 * 端点未接（404/405/501）必须呈现"准入服务未接"，绝不伪称通过。
 */
import type {Operator} from './console-client';
import {fetchCapabilityCatalog} from './gateway-catalog';

/** 父裁决首版selected执行工具集（许可与执行资格分离，许可见工具兼容核对卡）。 */
export const SELECTED_EXECUTION_TOOLS:string[]=['ticket.get','ticket.search'];
export type AdmissionDecision='allow'|'deny'|'undetermined';
export interface SelectedAdmissionTool{name:string;decision:AdmissionDecision;reason_codes:string[]}
export interface AdmissionBinding{revision:number;status:string;session_revision:number|null}
export interface SelectedAdmission{
 protocol:'selected-admission-v1';agent_id:string;version:string;tenant_id:string;subject:string;
 binding:AdmissionBinding|null;
 decision:AdmissionDecision;reason_codes:string[];tools:SelectedAdmissionTool[];
 executes_actions:boolean;quality_eligible:boolean;
}
export type AdmissionRead={kind:'ok';admission:SelectedAdmission}|{kind:'unavailable'}|{kind:'failed';message:string};
export interface AdmissionScope{operator:Operator;agentId:string;version:string;revision:number;status:string;tools:string[];sessionId?:string;sessionRevision?:number}

const object=(value:unknown):value is Record<string,unknown>=>!!value&&typeof value==='object'&&!Array.isArray(value);
const HEX64=/^[a-f0-9]{64}$/;
const DENY_CODES=['REVOKED','UNAVAILABLE','SCHEMA_STALE','UNSUPPORTED_TOOL'] as const;
export type AdmissionDenyCode=typeof DENY_CODES[number];
const denyCodeOf=(value:unknown):AdmissionDenyCode|null=>DENY_CODES.find(code=>code===value)??null;

/** 解析B2冻结的200回执并投影为前端读模型；身份/revision绑定与判定一致性按可证伪口径严格校验。 */
export function parseSelectedAdmission(raw:unknown,scope:AdmissionScope):SelectedAdmission{
 if(!object(raw)||raw.protocol!=='selected-admission-v1'||raw.agent_id!==scope.agentId||raw.version!==scope.version||raw.tenant_id!==scope.operator.tenant||raw.subject!=='human:'+scope.operator.user)throw new Error('执行准入来源或身份不可核验，请重新读取。');
 const binding=raw.console_binding;
 if(!object(binding)||typeof binding.revision!=='number'||!Number.isSafeInteger(binding.revision)||binding.revision<1||binding.revision!==scope.revision||binding.status!==scope.status||!(binding.session_revision===null||Number.isSafeInteger(binding.session_revision))||(scope.sessionRevision!==undefined?binding.session_revision!==scope.sessionRevision:binding.session_revision!==null))throw new Error('执行准入绑定与当前已保存版本不一致，请刷新后重读。');
 const admission=raw.admission;
 if(!object(admission)||admission.decision!=='admitted'||admission.reason_code!==null||!Array.isArray(admission.tools))throw new Error('执行准入判定字段无效，未采用。');
 if(raw.authorizes_actions!==false||typeof raw.executes_actions!=='boolean'||typeof raw.quality_eligible!=='boolean')throw new Error('执行准入资格字段异常，不得视为许可，未采用。');
 // 冻结契约：准入只覆盖首版selected执行工具集（服务端200对含非网关名的scope也仅覆盖网关子集）；echo等非网关工具不在准入范围。
 const declared=scope.tools.filter(isDeclaredExecutionTool),seen:string[]=[];
 if(!declared.length)throw new Error('所选工具均不在首版selected执行工具集（'+SELECTED_EXECUTION_TOOLS.join('、')+'）内，无selected执行准入判定，未采用。');
 for(const entry of admission.tools){
  if(!object(entry)||entry.decision!=='allow'||typeof entry.name!=='string'||!entry.name||!declared.includes(entry.name)||seen.includes(entry.name)||typeof entry.schema_digest!=='string'||!HEX64.test(entry.schema_digest))throw new Error('执行准入工具明细与所选工具不一致，未采用。');seen.push(entry.name);}
 if(seen.length!==declared.length)throw new Error('执行准入未覆盖全部所选工具，未采用。');
 return {protocol:'selected-admission-v1',agent_id:raw.agent_id,version:raw.version,tenant_id:raw.tenant_id,subject:raw.subject,
  binding:{revision:binding.revision,status:binding.status,session_revision:binding.session_revision===null?null:binding.session_revision as number},
  decision:'allow',reason_codes:[],tools:seen.map(name=>({name,decision:'allow' as const,reason_codes:[]})),
  executes_actions:raw.executes_actions,quality_eligible:raw.quality_eligible};
}

/** 解析B2冻结的拒绝体（{detail:"<CODE>: 说明",code}）为可读deny读模型（binding=null，拒绝不携带真实绑定）。
 *  code与detail前缀同时存在必须互验一致；Console错误体未透传code时按detail冻结前缀提取；未知按failed处理不猜测。 */
function denyProjection(code:AdmissionDenyCode):SelectedAdmission{
 return {protocol:'selected-admission-v1',agent_id:'',version:'',tenant_id:'',subject:'',
  binding:null,decision:'deny',reason_codes:[code],
  tools:[],executes_actions:false,quality_eligible:false};
}
function parseDenial(payload:unknown):SelectedAdmission|null{
 if(!object(payload))return null;
 const detail=payload.detail;
 if(typeof detail!=='string')return null;
 const declared=typeof payload.code==='string'?denyCodeOf(payload.code):null;
 if(declared)return detail.startsWith(declared+':')?denyProjection(declared):null;
 const fromPrefix=DENY_CODES.find(code=>detail.startsWith(code+':'))??null;
 return fromPrefix?denyProjection(fromPrefix):null;
}

/** 真实HTTP读取；分类 unavailable（未接）/failed（未知，保持待判定），不抛出。 */
export async function fetchSelectedAdmission(scope:AdmissionScope,token:string,signal?:AbortSignal,timeoutMs=25000):Promise<AdmissionRead>{
 const root=scope.sessionId?'/builder/sessions/'+encodeURIComponent(scope.sessionId):'/agents/'+encodeURIComponent(scope.agentId)+'/versions/'+encodeURIComponent(scope.version);
 const active=new AbortController(),timer=setTimeout(()=>active.abort(),timeoutMs),onAbort=()=>active.abort();
 signal?.addEventListener('abort',onAbort,{once:true});
 try{
  const response=await fetch('/console'+root+'/selected-admission',{method:'GET',cache:'no-store',redirect:'error',signal:active.signal,headers:{'X-Console-User':scope.operator.user,'X-Console-Role':scope.operator.role,'X-Console-Tenant':scope.operator.tenant,'X-AI-User-Token':token}});
  if([404,405,501].includes(response.status))return {kind:'unavailable'};
  if(!response.ok){
   try{const denied=parseDenial(await response.json());if(denied)return {kind:'ok',admission:denied};}
   catch{/* 非JSON拒绝体按未知处理 */}
   return {kind:'failed',message:'HTTP '+response.status+'：执行准入读取未通过，未采用旧结果。'};}
  try{return {kind:'ok',admission:parseSelectedAdmission(await response.json(),scope)};}
  catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'执行准入读取结果未知，请只读重查。')};}
 }catch{return {kind:'failed',message:'执行准入读取失败或中断，结果未知；未采用任何旧结果。'};}
 finally{clearTimeout(timer);signal?.removeEventListener('abort',onAbort);}
}

/** B2冻结原因码可读映射；未映射码原样展示，不猜测。 */
export const ADMISSION_REASON_LABELS:Record<string,string>={
 REVOKED:'工具授权已撤回（撤权）',
 SCHEMA_STALE:'工具Schema已漂移，需重新核对',
 UNAVAILABLE:'授权服务不可用（失败关闭）',
 UNSUPPORTED_TOOL:'当前执行流程不支持该工具',
};
export const ADMISSION_DECISION_LABELS:Record<AdmissionDecision,string>={allow:'可执行',deny:'拒绝',undetermined:'待判定'};
export function admissionReasonText(list:string[]):string{return list.map(code=>ADMISSION_REASON_LABELS[code]??code).join('；');}
export function isDeclaredExecutionTool(name:string):boolean{return SELECTED_EXECUTION_TOOLS.includes(name);}

/** C2（C-CAP-05，父裁决2026-11-12）：selected 可选工具集改为从统一能力目录拉取；
 * 首版白名单 SELECTED_EXECUTION_TOOLS 仅作目录不可达 fallback 并在UI显式标注，不得冒充目录可选集。
 * 目录读取经 gateway-catalog 单点 adapter（TODO(B2-contract)：GET /console/capabilities，B2冻结契约后只改该文件）。 */
export interface SelectableCatalogTool{id:string;name:string;description:string;status:'draft'|'published'|'retired';risk_level:'read'|'write_low'|'write_high'}
export type SelectableToolsRead={kind:'ok';tools:SelectableCatalogTool[]}|{kind:'unavailable';message:string}|{kind:'failed';message:string};

/** 读取目录可选工具集（三态沿 AdmissionRead 口径：未接=unavailable，如实呈现，不伪称空目录）。 */
export async function fetchSelectableCatalogTools(op:Operator,token:string):Promise<SelectableToolsRead>{
 const read=await fetchCapabilityCatalog(op,token);
 if(read.kind!=='ok')return read;
 return {kind:'ok',tools:read.value.map(capability=>({id:capability.id,name:capability.name,description:capability.description,status:capability.status,risk_level:capability.risk_level}))};
}

export interface SelectableToolView{name:string;description:string;selectable:boolean;statusLabel:string}
export interface SelectedToolsChoice{
 source:'catalog'|'fallback-whitelist';
 tools:SelectableToolView[];
 /** 仅 fallback 携带：目录不可达原因，UI必须展示，不得静默降级。 */
 fallbackReason?:string;
}
/** 目录读取结果 → 可选工具视图。未读取（null）返回 null：不展示任何列表，不以白名单冒充目录。
 *  目录已发布工具可选；draft/retired 如实标注不可选（未发布不得显示为可用）。 */
export function selectedToolsChoice(read:SelectableToolsRead|null):SelectedToolsChoice|null{
 if(!read)return null;
 if(read.kind==='ok')return {source:'catalog',tools:read.tools.map(tool=>({name:tool.name,description:tool.description,selectable:tool.status==='published',statusLabel:tool.status==='published'?'已发布':tool.status==='draft'?'草稿（未发布，不可选）':'已退役（不可选）'}))};
 return {source:'fallback-whitelist',fallbackReason:read.message,
  tools:SELECTED_EXECUTION_TOOLS.map(name=>({name,description:'首版 selected 执行工具集条目（fallback 对照）',selectable:true,statusLabel:'白名单 fallback'}))};
}
