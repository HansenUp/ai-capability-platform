/** Staged only: current server authorization for stopping one cancelled Turn's original Run. */
export type StopOperator = {tenant:string;user:string;role:string};
export type NativePins={native_protocol:string;native_template_sha256:string;native_data_encoding:string;native_compiler_digest:string};
export type ResourcePins = {planner_manifest_digest:string;planner_resource_contract_digest:string}&Partial<NativePins>;
export type StopAnchor = {
 session_id:string;turn_id:string;turn_request_id:string;tenant_id:string;user_id:string;
 target_agent_id:string;target_version:string;run_id:string;definition_digest:string;
 agent_version:string;planning_policy:string;
 planner_manifest_digest?:string;planner_resource_contract_digest?:string;
 native_protocol?:string;native_template_sha256?:string;native_data_encoding?:string;native_compiler_digest?:string;
};
export type StopScope = StopAnchor;
export type RuntimeState = 'submitted'|'working'|'completed'|'failed'|'canceled';
export type StopPreview = {protocol:'builder-cancelled-stop-preview-v1';scope:StopScope;turn_state:'cancelled';
 status:'verified_current_read'|'unknown';runtime_state:RuntimeState|null;eligible:boolean;basis_digest:string;
 authorizes_new_run:false;inference_physically_stopped:false};
export type StopResult = Omit<StopPreview,'protocol'> & {protocol:'builder-cancelled-stop-result-v1';stop_requested:boolean;idempotent_terminal:boolean};
export type StopTicket = {preview:StopPreview;anchor_key:string;received_at:number;consumed:boolean};
const PROFILES:Record<string,string> = {
 'managed-builder-v1':'builder-managed-tool-decision-v9','managed-builder-v2':'builder-managed-tool-decision-v10',
 'managed-builder-v3':'builder-managed-tool-decision-v11','managed-builder-v4':'builder-managed-tool-decision-v12',
 'managed-builder-v5':'builder-managed-tool-decision-v13','managed-builder-v6':'builder-managed-tool-decision-v14',
 'managed-builder-v7':'builder-managed-tool-decision-v15','managed-builder-v8':'builder-managed-tool-decision-v16',
 'managed-builder-v9':'builder-managed-tool-decision-v17','managed-builder-v10':'builder-managed-tool-decision-v18',
 'managed-builder-v11':'builder-managed-tool-decision-v19','managed-builder-v12':'builder-managed-tool-decision-v20',
 'managed-builder-v13':'builder-managed-tool-decision-v21','managed-builder-v14':'builder-managed-tool-decision-v22','managed-builder-v15':'builder-managed-tool-decision-v23','managed-builder-v16':'builder-managed-tool-decision-v24','managed-builder-v17':'builder-managed-staged-decision-v1','managed-builder-v18':'builder-managed-staged-decision-v2','managed-builder-v19':'builder-managed-staged-decision-v3','managed-builder-v20':'builder-managed-staged-decision-v4','managed-builder-v21':'builder-managed-staged-decision-v5','managed-builder-v22':'builder-managed-staged-decision-v6','managed-builder-v25':'builder-managed-staged-decision-v9',
};
const RESOURCE_PROFILES=new Set(['managed-builder-v12','managed-builder-v13','managed-builder-v14','managed-builder-v15','managed-builder-v16','managed-builder-v17','managed-builder-v18','managed-builder-v19','managed-builder-v20','managed-builder-v21','managed-builder-v22','managed-builder-v25']);
const NATIVE_CONTRACTS:Record<string,NativePins>={'managed-builder-v14':{native_protocol:'builder-qwen-native-functions-v2',native_template_sha256:'d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4',native_data_encoding:'json-reversible-angle-escapes-v1',native_compiler_digest:'bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696'}};
NATIVE_CONTRACTS['managed-builder-v15']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-qwen-native-functions-v3'};
NATIVE_CONTRACTS['managed-builder-v16']={...NATIVE_CONTRACTS['managed-builder-v15']};
NATIVE_CONTRACTS['managed-builder-v17']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v1'};
NATIVE_CONTRACTS['managed-builder-v18']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v2'};
NATIVE_CONTRACTS['managed-builder-v19']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v3'};
NATIVE_CONTRACTS['managed-builder-v20']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v4'};
NATIVE_CONTRACTS['managed-builder-v21']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v5'};
const NATIVE_KEYS=['native_protocol','native_template_sha256','native_data_encoding','native_compiler_digest'] as const;
const SCOPE_KEYS = ['session_id','turn_id','turn_request_id','tenant_id','user_id','target_agent_id','target_version',
 'run_id','definition_digest','agent_version','planning_policy'] as const;
const RESOURCE_KEYS = ['planner_manifest_digest','planner_resource_contract_digest'] as const;
const COMMON_KEYS = ['protocol','scope','turn_state','status','runtime_state','eligible','basis_digest',
 'authorizes_new_run','inference_physically_stopped'];
export const FRESH_READ_MS = 30000;
function fail():never {throw new Error('未取得当前身份下同一原运行的可信停止依据，请重新只读核对。');}
function object(v:unknown):v is Record<string,unknown>{return !!v&&typeof v==='object'&&!Array.isArray(v);}
function exact(v:Record<string,unknown>,keys:readonly string[]):boolean{return Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));}
function text(v:unknown,max=128):v is string{return typeof v==='string'&&v.length>0&&v.length<=max&&!/[\u0000-\u001f]/.test(v);}
function digest(v:unknown):v is string{return typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);}
function clock(v:unknown):v is number{return typeof v==='number'&&Number.isSafeInteger(v)&&v>=0;}
export function allowedStopOperator(op:StopOperator):boolean{return ['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(op.role);}
export function sameStopOperator(a:StopOperator,b:StopOperator):boolean{return a.tenant===b.tenant&&a.user===b.user&&a.role===b.role;}
export function stopAnchorKey(anchor:StopAnchor,op:StopOperator):string{
 return JSON.stringify([op.tenant,op.user,op.role,...SCOPE_KEYS.map(k=>anchor[k]),...RESOURCE_KEYS.map(k=>anchor[k]??null),...(NATIVE_CONTRACTS[anchor.agent_version]?NATIVE_KEYS.map(k=>anchor[k]??null):[])]);
}
function checkedAnchor(anchor:StopAnchor,op:StopOperator):void{
 if(!allowedStopOperator(op)||anchor.tenant_id!==op.tenant||anchor.user_id!==op.user
  ||SCOPE_KEYS.some(k=>!text(anchor[k],k==='target_agent_id'?64:k==='target_version'?32:128))
  ||!/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(anchor.session_id)||!/^[a-f0-9]{32}$/.test(anchor.turn_id)
  ||!/^[A-Za-z0-9_-]{1,40}$/.test(anchor.run_id)||!digest(anchor.definition_digest)
  ||PROFILES[anchor.agent_version]!==anchor.planning_policy||anchor.target_agent_id.startsWith('platform-builder-'))fail();
 const present=RESOURCE_KEYS.filter(k=>anchor[k]!==undefined);
 if(present.length&&(!RESOURCE_PROFILES.has(anchor.agent_version)||present.length!==2||present.some(k=>!digest(anchor[k]))))fail();
 const nativePresent=NATIVE_KEYS.filter(k=>anchor[k]!==undefined),native=NATIVE_CONTRACTS[anchor.agent_version];
 if(nativePresent.length&&(!native||nativePresent.length!==4||nativePresent.some(k=>anchor[k]!==native[k])))fail();
}
export function anchorFromManagedProcess(value:unknown,op:StopOperator):StopAnchor|null{
 if(!object(value)||value.turn_state!=='cancelled'||!object(value.scope)||!object(value.managed_run))return null;
 const s=value.scope,r=value.managed_run;
 const a={session_id:s.session_id,turn_id:s.turn_id,turn_request_id:s.turn_request_id,tenant_id:s.tenant_id,user_id:s.user_id,
  target_agent_id:s.agent_id,target_version:s.version,run_id:r.run_id,definition_digest:r.definition_digest,
  agent_version:r.version,planning_policy:typeof r.version==='string'?PROFILES[r.version]:undefined} as StopAnchor;
 for(const key of [...RESOURCE_KEYS,...NATIVE_KEYS])if(Object.hasOwn(r,key))a[key]=r[key] as string;
 try{checkedAnchor(a,op);return a;}catch{return null;}
}
function scope(value:unknown,anchor:StopAnchor,op:StopOperator,pinned:ResourcePins|null):StopScope{
 checkedAnchor(anchor,op);
 if(!object(value))return fail();
 const keys:string[]=[...SCOPE_KEYS];if(RESOURCE_PROFILES.has(anchor.agent_version))keys.push(...RESOURCE_KEYS);
 const native=NATIVE_CONTRACTS[anchor.agent_version];if(native)keys.push(...NATIVE_KEYS);
 if(!exact(value,keys)||SCOPE_KEYS.some(k=>value[k]!==anchor[k]))return fail();
 if(RESOURCE_PROFILES.has(anchor.agent_version)){
  for(const key of RESOURCE_KEYS)if(!digest(value[key])||(anchor[key]!==undefined&&value[key]!==anchor[key])
   ||(pinned!==null&&value[key]!==pinned[key]))return fail();
 }else if(pinned!==null)return fail();
 if(native)for(const key of NATIVE_KEYS)if(value[key]!==native[key]||(anchor[key]!==undefined&&value[key]!==anchor[key])||(pinned!==null&&value[key]!==pinned[key]))return fail();
 return {...value} as StopScope;
}
function common(value:unknown,anchor:StopAnchor,op:StopOperator,pinned:ResourcePins|null,isResult:boolean):StopPreview|StopResult{
 const protocol=isResult?'builder-cancelled-stop-result-v1':'builder-cancelled-stop-preview-v1';
 if(!object(value)||value.protocol!==protocol||!exact(value,[...COMMON_KEYS,...(isResult?['stop_requested','idempotent_terminal']:[])]))return fail();
 const bound=scope(value.scope,anchor,op,pinned);
 if(value.turn_state!=='cancelled'||!['verified_current_read','unknown'].includes(String(value.status))
  ||(value.runtime_state!==null&&!['submitted','working','completed','failed','canceled'].includes(String(value.runtime_state)))
  ||typeof value.eligible!=='boolean'||!digest(value.basis_digest)||value.authorizes_new_run!==false
  ||value.inference_physically_stopped!==false||(value.status==='verified_current_read'&&value.runtime_state===null)
  ||(value.eligible&&(value.status!=='verified_current_read'||!['working','submitted'].includes(String(value.runtime_state)))))return fail();
 if(isResult&&(typeof value.stop_requested!=='boolean'||typeof value.idempotent_terminal!=='boolean'
  ||(value.idempotent_terminal&&(value.status!=='verified_current_read'||!['completed','failed','canceled'].includes(String(value.runtime_state))
   ||value.stop_requested))))return fail();
 return {...value,scope:bound} as StopPreview|StopResult;
}
export function parseStopPreview(value:unknown,anchor:StopAnchor,op:StopOperator,pinned:ResourcePins|null=null):StopPreview{
 return common(value,anchor,op,pinned,false) as StopPreview;
}
export function parseStopResult(value:unknown,anchor:StopAnchor,op:StopOperator,pinned:ResourcePins|null):StopResult{
 return common(value,anchor,op,pinned,true) as StopResult;
}
export function resourcePins(value:StopPreview|StopResult):ResourcePins|null{
 const s=value.scope;return RESOURCE_PROFILES.has(s.agent_version)?{
  planner_manifest_digest:s.planner_manifest_digest!,planner_resource_contract_digest:s.planner_resource_contract_digest!,
  ...(NATIVE_CONTRACTS[s.agent_version]?Object.fromEntries(NATIVE_KEYS.map(k=>[k,s[k]])):{}),
 }:null;
}
export function issueStopTicket(preview:StopPreview,anchor:StopAnchor,op:StopOperator,now:number):StopTicket|null{
 if(!clock(now))return fail();parseStopPreview(preview,anchor,op,resourcePins(preview));
 if(preview.status!=='verified_current_read'||!preview.eligible||!['working','submitted'].includes(preview.runtime_state!))return null;
 return {preview:structuredClone(preview),anchor_key:stopAnchorKey(anchor,op),received_at:now,consumed:false};
}
export function canUseStopTicket(ticket:StopTicket|null,anchor:StopAnchor,op:StopOperator,now:number):boolean{
 if(!ticket||ticket.consumed||!clock(now)||!clock(ticket.received_at)||now<ticket.received_at
  ||now-ticket.received_at>FRESH_READ_MS||ticket.anchor_key!==stopAnchorKey(anchor,op))return false;
 try{checkedAnchor(anchor,op);parseStopPreview(ticket.preview,anchor,op,resourcePins(ticket.preview));return ticket.preview.eligible;}catch{return false;}
}
export function takeStopTicket(ticket:StopTicket|null,anchor:StopAnchor,op:StopOperator,currentOp:StopOperator,
 now:number,confirmed:unknown,tokenEnteredAgain:unknown):{consumed:StopTicket;body:{confirmed:true;run_id:string;definition_digest:string;basis_digest:string}}{
 if(!sameStopOperator(op,currentOp)||confirmed!==true||tokenEnteredAgain!==true||!canUseStopTicket(ticket,anchor,op,now))return fail();
 return {consumed:{...ticket!,consumed:true},body:{confirmed:true,run_id:anchor.run_id,
  definition_digest:anchor.definition_digest,basis_digest:ticket!.preview.basis_digest}};
}
export function stopRecoveryPath(anchor:StopAnchor):string{
 if(!/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(anchor.session_id)||!/^[a-f0-9]{32}$/.test(anchor.turn_id))return fail();
 return '/builder/sessions/'+encodeURIComponent(anchor.session_id)+'/conversation/'+encodeURIComponent(anchor.turn_id)+'/stop-recovery';
}

NATIVE_CONTRACTS['managed-builder-v22']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v6'};

NATIVE_CONTRACTS['managed-builder-v25']={...NATIVE_CONTRACTS['managed-builder-v14'],native_protocol:'builder-staged-native-functions-v9',native_data_encoding:'builder-prompt-shared-json-v1+json-reversible-angle-escapes-v1'};
