import type {Operator} from './console-client';

export type LocalTargetProfile={profile_id:string;model_alias:'local-qwen';harness:'mock';config:Record<string,unknown>};
export type ProfileCatalog={available:boolean;metadata:{model_id:string;revision:string;manifest_digest:string};profiles:LocalTargetProfile[]};
function object(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
const digest=(v:unknown)=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
function json(value:unknown):string{return JSON.stringify(value,(_key,v)=>{if(typeof v==='number'&&!Number.isFinite(v))throw new Error('配置含非有限数值，未转换或保存。');return v;});}

export function parseLocalProfiles(raw:unknown,scope:{sessionId:string;agentId:string;version:string;operator:Operator}):ProfileCatalog{
 if(!object(raw)||raw.protocol!=='builder-session-model-profiles-v1'||raw.session_id!==scope.sessionId||raw.agent_id!==scope.agentId||raw.version!==scope.version||raw.tenant_id!==scope.operator.tenant||raw.user_id!==scope.operator.user||raw.complete!==false||raw.selection_is_execution_permission!==false)throw new Error('模型目录身份、目标或范围不可核验。');
 return parseCatalog(raw);
}

export function parseCreateLocalProfiles(raw:unknown,operator:Operator):ProfileCatalog{
 if(!object(raw)||raw.protocol!=='builder-create-model-profiles-v1'||raw.tenant_id!==operator.tenant||raw.user_id!==operator.user||raw.complete!==false||raw.selection_is_execution_permission!==false||['session_id','agent_id','version'].some(k=>k in raw))throw new Error('新建模型目录身份或范围不可核验。');
 return parseCatalog(raw);
}

function parseCatalog(raw:Record<string,unknown>):ProfileCatalog{
 if(typeof raw.available!=='boolean'||!Array.isArray(raw.profiles)||raw.profiles.length>1||raw.available!==(raw.profiles.length===1)||!object(raw.metadata))throw new Error('模型可用性不可核验。');
 const m=raw.metadata;
 if(typeof m.model_id!=='string'||!m.model_id||m.model_id.length>256||typeof m.revision!=='string'||!/^[a-f0-9]{40}$/.test(m.revision)||!digest(m.manifest_digest))throw new Error('模型锁信息不可核验。');
 const profiles=raw.profiles.map((p:unknown)=>parseProfile(p,m.manifest_digest));
 return {available:raw.available,metadata:m as ProfileCatalog['metadata'],profiles};
}

function parseProfile(p:unknown,manifestDigest:unknown):LocalTargetProfile{
 if(!object(p)||p.profile_id!=='local-standalone-generation-v1'||p.model_alias!=='local-qwen'||p.harness!=='mock'||!object(p.config))throw new Error('不支持的目标模型模板。');
 const c=p.config,g=c.local_generation;
 if(Object.keys(c).sort().join(',')!=='data_class,local_generation,tools'||c.data_class!=='public'||!Array.isArray(c.tools)||c.tools.length||!object(g)||Object.keys(g).sort().join(',')!=='model_digest,policy'||g.policy!=='locked-local-chat-v1'||!digest(g.model_digest)||g.model_digest!==manifestDigest)throw new Error('目标模型模板与已核模型锁不符。');
 return JSON.parse(json(p)) as LocalTargetProfile;
}

function pythonTruthy(v:unknown):boolean{
 if(v===null||v===false||v===0||v==='')return false;
 if(Array.isArray(v))return v.length>0;
 if(object(v))return Object.keys(v).length>0;
 return true;
}

export function applyLocalTargetProfile(text:string,profile:LocalTargetProfile):{model_alias:string;harness:string;config:Record<string,unknown>}{
 const value:unknown=JSON.parse(text);
 if(!object(value))throw new Error('当前配置必须是完整 JSON 对象；未修改配置。');
 if('data_class' in value&&value.data_class!=='public')throw new Error('当前数据级别不是公开；不能为选择模型自动降级。');
 if('tools' in value&&(!Array.isArray(value.tools)||value.tools.length!==0))throw new Error('本地独立生成不支持当前工具配置，请明确处理工具后再选择。');
 const present=['rag','synthetic_rag','retrieval_config','knowledge','retrieval','draft_tools','quality_tools'].filter(k=>k in value);
 const enabled=['skills','hooks','discovery','summaries','user_input','resource_mounts','model_versions'].filter(k=>k in value&&pythonTruthy(value[k]));
 if(present.length||enabled.length)throw new Error('当前配置含不兼容能力：'+[...present,...enabled].join('、')+'。不会自动删除或转换。');
 const verified=parseProfile(profile,(profile.config.local_generation as Record<string,unknown>)?.model_digest);
 return {model_alias:verified.model_alias,harness:verified.harness,config:{...JSON.parse(json(value)),...JSON.parse(json(verified.config))}};
}
