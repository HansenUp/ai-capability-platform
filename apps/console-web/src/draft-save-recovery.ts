/** Read-back recovers a current draft baseline; it never proves exactly-once execution. */
export interface DraftSaveScope {user:string;role:string;tenant:string}
export interface DraftSavePayload {
 agent_id:string;version:string;system_prompt:string;model_alias:string;harness:string|null;
 config:Record<string,unknown>;expected_revision?:number;
}
export interface DraftSaveIntent {readonly scope:Readonly<DraftSaveScope>;readonly body:Readonly<DraftSavePayload>}
export interface RecoveredDraftSnapshot {
 agent_id:string;version:string;status:'draft';revision:number;system_prompt:string;model_alias:string;
 harness:string|null;config:Record<string,unknown>;
}
export type DraftSaveRecovery =
 | {status:'matched';revision:number;snapshot:RecoveredDraftSnapshot}
 | {status:'mismatch';reason:string;fields:string[]}
 | {status:'unavailable';reason:string};
const fields=['system_prompt','model_alias','harness','config'] as const;
function object(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
function canonical(value:unknown):string {
 if(value===null||typeof value==='string'||typeof value==='boolean')return JSON.stringify(value);
 if(typeof value==='number'&&Number.isFinite(value))return JSON.stringify(value);
 if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
 if(object(value)&&Object.getPrototypeOf(value)===Object.prototype)return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonical(value[key])).join(',')+'}';
 throw new Error('草稿对账包含不可核验的JSON内容');
}
function freeze<T>(value:T):T {
 if(value&&typeof value==='object'){for(const item of Object.values(value))freeze(item);Object.freeze(value);}
 return value;
}
export function freezeDraftSaveIntent(scope:DraftSaveScope,body:DraftSavePayload):DraftSaveIntent {
 // JSON-equivalent deep copy prevents later editor changes from rewriting the submitted intent.
 const payload={...body};if(payload.expected_revision===undefined)delete payload.expected_revision;
 canonical(payload);
 return freeze({scope:{user:scope.user,role:scope.role,tenant:scope.tenant},body:JSON.parse(JSON.stringify(payload)) as DraftSavePayload});
}
export function reconcileDraftSave(intent:DraftSaveIntent,currentScope:DraftSaveScope,rows:unknown):DraftSaveRecovery {
 if(!['user','role','tenant'].every(key=>typeof intent.scope[key as keyof DraftSaveScope]==='string'&&intent.scope[key as keyof DraftSaveScope]===currentScope[key as keyof DraftSaveScope]))return {status:'unavailable',reason:'工作身份已变化，请以原身份重新核对'};
 const body=intent.body,expected=body.expected_revision;
 if(!Number.isSafeInteger(expected)||expected===undefined||expected<0)return {status:'unavailable',reason:'原请求缺少可核验的版本基线，不能解除写入锁'};
 if(!Array.isArray(rows))return {status:'unavailable',reason:'草稿列表响应不可核验'};
 const matches=rows.filter(row=>object(row)&&row.agent_id===body.agent_id&&row.version===body.version);
 if(matches.length!==1)return {status:'unavailable',reason:matches.length?'目标版本响应重复，不能核对':'当前没有可见目标版本，不能证明原写入未发生'};
 const row=matches[0] as Record<string,unknown>;
 if(row.tenant!==undefined&&row.tenant!==intent.scope.tenant)return {status:'unavailable',reason:'草稿租户范围不匹配'};
 if(row.status!=='draft')return {status:'mismatch',reason:'目标已不再是可继续编辑的草稿',fields:['status']};
 if(!Number.isSafeInteger(row.revision)||(row.revision as number)<1||(row.revision as number)<expected)return {status:'unavailable',reason:'服务端草稿版本基线不可核验'};
 if(typeof row.system_prompt!=='string'||typeof row.model_alias!=='string'||(row.harness!==null&&typeof row.harness!=='string')||!object(row.config))return {status:'unavailable',reason:'服务端草稿内容结构不可核验'};
 try {
  const different=fields.filter(key=>canonical(row[key])!==canonical(body[key]));
  if(different.length)return {status:'mismatch',reason:'服务端草稿与原保存内容不一致，继续保留编辑及写入锁',fields:[...different]};
  const snapshot:RecoveredDraftSnapshot={agent_id:body.agent_id,version:body.version,status:'draft',revision:row.revision as number,system_prompt:row.system_prompt,model_alias:row.model_alias,harness:row.harness as string|null,config:JSON.parse(JSON.stringify(row.config))};
  return {status:'matched',revision:snapshot.revision,snapshot:freeze(snapshot)};
 }catch{return {status:'unavailable',reason:'草稿内容无法完整比较，继续保留写入锁'};}
}
