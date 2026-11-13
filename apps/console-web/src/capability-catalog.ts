/** The catalog is an explicitly scoped, policy-filtered search, never a global permission grant. */
export interface CatalogScope { agent_id:string; version:string; tenant_id:string; subject:string; query:string }
export interface CatalogTool {id:string;name:string;description:string;decision:'allow'|'require_approval';supports_dry_run:boolean;requires_idempotency_key:boolean;system?:string}
export interface CapabilityCatalog extends CatalogScope {source:'gateway_policy_search';tools:CatalogTool[];limit:number;degraded:boolean;complete:false;snapshot_guaranteed:false;config_digest:string;checked_at:string;skills:{status:'not_supported';reason:string;items:[]}}
function record(value:unknown):Record<string,unknown>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('授权目录响应格式无效');return value as Record<string,unknown>;}
function text(value:unknown,limit:number){if(typeof value!=='string'||!value.trim()||value.length>limit)throw new Error('授权目录字段无效');return value;}
export function parseCapabilityCatalog(value:unknown,scope:CatalogScope):CapabilityCatalog {
 const body=record(value);
 for(const key of ['agent_id','version','tenant_id','subject','query'] as const)if(body[key]!==scope[key])throw new Error('授权目录身份、版本或查询范围不匹配');
 if(body.source!=='gateway_policy_search'||body.complete!==false||body.snapshot_guaranteed!==false||typeof body.degraded!=='boolean'||!Number.isInteger(body.limit)||Number(body.limit)<1||Number(body.limit)>20||!Array.isArray(body.tools)||body.tools.length>Number(body.limit))throw new Error('授权目录来源或完整性信息无效');
 const names=new Set<string>(),ids=new Set<string>();
 const tools=body.tools.map(value=>{const row=record(value);const id=text(row.id,256),name=text(row.name,256);if(names.has(name)||ids.has(id)||!['allow','require_approval'].includes(String(row.decision))||typeof row.description!=='string'||row.description.length>16384||typeof row.supports_dry_run!=='boolean'||typeof row.requires_idempotency_key!=='boolean')throw new Error('授权工具状态或条目无效');names.add(name);ids.add(id);return {id,name,description:row.description,decision:row.decision as CatalogTool['decision'],supports_dry_run:row.supports_dry_run,requires_idempotency_key:row.requires_idempotency_key,...(typeof row.system==='string'&&row.system.length<=128?{system:row.system}:{})};});
 const skills=record(body.skills);if(skills.status!=='not_supported'||typeof skills.reason!=='string'||!Array.isArray(skills.items)||skills.items.length)throw new Error('Skill授权目录契约尚不支持');
 const digest=text(body.config_digest,128),checked=text(body.checked_at,128);if(!/^[a-f0-9]{64}$/.test(digest)||!Number.isFinite(Date.parse(checked)))throw new Error('授权目录摘要或读取时间无效');
 return {...scope,source:'gateway_policy_search',tools,limit:Number(body.limit),degraded:body.degraded,complete:false,snapshot_guaranteed:false,config_digest:digest,checked_at:checked,skills:{status:'not_supported',reason:skills.reason,items:[]}};
}
export interface CapabilityFields {tools:string[];skills:Record<string,unknown>[];redlines:string[]}
/** Preserve absence/default semantics and custom limits unless that exact field is edited. */
export function mergeCapabilityEdits(config:Record<string,unknown>,before:CapabilityFields,after:CapabilityFields):Record<string,unknown>{
 const result={...config};
 for(const key of ['tools','skills'] as const)if(JSON.stringify(before[key])!==JSON.stringify(after[key]))result[key]=JSON.parse(JSON.stringify(after[key]));
 if(JSON.stringify(before.redlines)!==JSON.stringify(after.redlines)){
  const old=config.redlines;if(old!==undefined&&(!old||typeof old!=='object'||Array.isArray(old)))throw new Error('已有红线配置格式不兼容，未覆盖原文');
  result.redlines={...(old as Record<string,unknown>|undefined),deny_tools:[...after.redlines]};
 }
 return result;
}
export function capabilityLimit(config:Record<string,unknown>):number {
 if(config.core_tool_limit===undefined)return 20;
 if(!Number.isInteger(config.core_tool_limit)||Number(config.core_tool_limit)<0)throw new Error('已有核心工具上限无效，请先修正高级配置');
 return Math.min(20,Number(config.core_tool_limit));
}

export function readCapabilityFields(config:Record<string,unknown>):CapabilityFields {
 const tools=config.tools,skills=config.skills,redlines=config.redlines;
 if(tools!==undefined&&(!Array.isArray(tools)||tools.some(v=>typeof v!=='string')))throw new Error('已有 tools 配置不兼容');
 if(skills!==undefined&&(!Array.isArray(skills)||skills.some(v=>!v||typeof v!=='object'||typeof v.name!=='string'||typeof v.version!=='string')))throw new Error('已有 Skill 引用不兼容');
 if(redlines!==undefined&&(!redlines||typeof redlines!=='object'||Array.isArray(redlines)))throw new Error('已有红线配置不兼容');
 const deny=(redlines as Record<string,unknown>|undefined)?.deny_tools;
 if(deny!==undefined&&(!Array.isArray(deny)||deny.some(v=>typeof v!=='string')))throw new Error('已有红线工具配置不兼容');
 return {tools:tools===undefined?[]:[...(tools as string[])],skills:skills===undefined?[]:JSON.parse(JSON.stringify(skills)),redlines:deny===undefined?[]:[...(deny as string[])]};
}

export interface SkillScope {agent_id:string;version:string;tenant_id:string;subject:string}
export interface SelectableSkill {name:string;version:string;manifest_sha256:string;risk_level:'read'|'write_low'|'write_high';capabilities:string[];requires_approval:boolean}
export interface SkillCatalog extends SkillScope {source:'gateway_skill_policy';config_digest:string;items:SelectableSkill[];limit:number;complete:false;snapshot_guaranteed:false;checked_at:string;selection_status:'verified_matches'|'no_verified_matches'}
export function parseSkillCatalog(value:unknown,scope:SkillScope,expectedDigest:string):SkillCatalog {
 const body=record(value);for(const key of ['agent_id','version','tenant_id','subject'] as const)if(body[key]!==scope[key])throw new Error('Skill目录身份或版本范围不匹配');
 if(body.source!=='gateway_skill_policy'||body.config_digest!==expectedDigest||!/^[a-f0-9]{64}$/.test(expectedDigest)||body.complete!==false||body.snapshot_guaranteed!==false||!Number.isInteger(body.limit)||Number(body.limit)<1||Number(body.limit)>20||!Array.isArray(body.items)||body.items.length>Number(body.limit)||!['verified_matches','no_verified_matches'].includes(String(body.selection_status)))throw new Error('Skill目录来源、快照或完整性无效');
 const seen=new Set<string>();const items=body.items.map(value=>{const row=record(value);const name=text(row.name,64),version=text(row.version,32),hash=text(row.manifest_sha256,64);if(!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(name)||!/^[A-Za-z0-9][A-Za-z0-9_.+-]*$/.test(version)||!/^[a-f0-9]{64}$/.test(hash)||!['read','write_low','write_high'].includes(String(row.risk_level))||typeof row.requires_approval!=='boolean'||!Array.isArray(row.capabilities)||row.capabilities.length>50||row.capabilities.some(c=>typeof c!=='string'||!c||c.length>128)||new Set(row.capabilities).size!==row.capabilities.length||seen.has(name+'@'+version))throw new Error('Skill目录条目或依赖无效');seen.add(name+'@'+version);return {name,version,manifest_sha256:hash,risk_level:row.risk_level as SelectableSkill['risk_level'],capabilities:[...row.capabilities] as string[],requires_approval:row.requires_approval};});
 if((items.length>0)!==(body.selection_status==='verified_matches'))throw new Error('Skill目录匹配状态无效');const checked=text(body.checked_at,128);if(!Number.isFinite(Date.parse(checked)))throw new Error('Skill目录读取时间无效');
 return {...scope,source:'gateway_skill_policy',config_digest:expectedDigest,items,limit:Number(body.limit),complete:false,snapshot_guaranteed:false,checked_at:checked,selection_status:body.selection_status as SkillCatalog['selection_status']};
}
