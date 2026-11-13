import type {Operator} from './console-client';
import {toolSelectionMode} from './tool-selection';
type Scope={operator:Operator;agentId:string;version:string;revision:number;status:string;config:Record<string,unknown>;sessionRevision?:number};
export type ToolCompatibility={tool_mode:'none'|'inherit'|'selected';effective_tools:string[];configuration_support:{status:'supported_configuration'|'unsupported'|'not_checked';reason_codes:string[]};current_authorization:{status:'not_applicable'|'not_checked'|'verified_current_read';tools:{name:string;schema_digest:string;decision:'allow'}[]};catalog_digest:string;config_digest:string};
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const hash=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const keys=(v:Record<string,unknown>,names:string[])=>Object.keys(v).sort().join(',')===[...names].sort().join(',');
export function parseToolCompatibility(raw:unknown,scope:Scope):ToolCompatibility{
 if(!object(raw)||!keys(raw,['protocol','profile','agent_id','version','tenant_id','subject','config_digest','tool_mode','effective_tools','configuration_support','current_authorization','catalog_digest','authorizes_actions','quality_eligible','executes_actions','snapshot_guaranteed','console_binding'])||raw.protocol!=='builder-tool-compatibility-v1'||raw.profile!=='bounded-local-text-v1'||raw.agent_id!==scope.agentId||raw.version!==scope.version||raw.tenant_id!==scope.operator.tenant||raw.subject!=='human:'+scope.operator.user||!hash(raw.config_digest)||!hash(raw.catalog_digest)||['authorizes_actions','quality_eligible','executes_actions','snapshot_guaranteed'].some(k=>raw[k]!==false))throw new Error('当前工具核对来源或身份不可核验，请重新读取。');
 const context=raw.console_binding;
 if(!object(context)||!keys(context,['revision','status','session_revision'])||!Number.isSafeInteger(context.revision)||(context.revision as number)<1||context.revision!==scope.revision||context.status!==scope.status||(scope.sessionRevision!==undefined?context.session_revision!==scope.sessionRevision:context.session_revision!==null))throw new Error('已保存版本或会话已变化，请先刷新页面基线。');
 const declared=toolSelectionMode(scope.config),mode=declared==='default'?'inherit':declared,names=scope.config.tools??['echo'];
 if(raw.tool_mode!==mode||!Array.isArray(raw.effective_tools)||raw.effective_tools.length>8||raw.effective_tools.some(v=>typeof v!=='string')||JSON.stringify(raw.effective_tools)!==JSON.stringify(names))throw new Error('当前工具声明与页面已保存版本不一致。');
 const effective=raw.effective_tools as string[];
 const support=raw.configuration_support,authorization=raw.current_authorization;
 if(!object(support)||!keys(support,['status','reason_codes'])||!['supported_configuration','unsupported','not_checked'].includes(String(support.status))||!Array.isArray(support.reason_codes)||support.reason_codes.some(v=>typeof v!=='string'||!v.length||v.length>160)||!object(authorization)||!keys(authorization,['status','tools'])||authorization.status!=={none:'not_applicable',inherit:'not_checked',selected:'verified_current_read'}[mode]||!Array.isArray(authorization.tools))throw new Error('工具许可与配置支持状态不可核验。');
 const rag=['synthetic_rag','rag','retrieval','retrieval_config','knowledge'].some(k=>k in scope.config);
 let expectedStatus='supported_configuration',expectedReasons:string[]=[];
 if(rag){expectedStatus='not_checked';expectedReasons=['RAG_EXECUTION_PROFILE_NOT_EVALUATED'];}
 else if(('data_class' in scope.config?scope.config.data_class:'public')!=='public'){expectedStatus='unsupported';expectedReasons=['LOCAL_TEXT_REQUIRES_PUBLIC_INPUT'];}
 else if(mode!=='none'){expectedStatus='unsupported';expectedReasons=['LOCAL_TEXT_REQUIRES_EXPLICIT_NO_TOOLS'];}
 else if(['skills','hooks','resource_mounts','discovery','summaries','user_input','draft_tools','quality_tools'].some(k=>{const v=scope.config[k];return Array.isArray(v)?v.length>0:!!v&&(!object(v)||Object.keys(v).length>0);})){expectedStatus='unsupported';expectedReasons=['LOCAL_TEXT_AUXILIARY_CONFIGURATION_UNSUPPORTED'];}
 if(support.status!==expectedStatus||JSON.stringify(support.reason_codes)!==JSON.stringify(expectedReasons))throw new Error('工具选择不能替代相应运行模式的兼容验证。');
 if(mode!=='selected'&&authorization.tools.length||mode==='selected'&&(authorization.tools.length!==raw.effective_tools.length||authorization.tools.some((v,i)=>!object(v)||!keys(v,['name','schema_digest','decision'])||v.name!==effective[i]||v.decision!=='allow'||!hash(v.schema_digest))))throw new Error('当前工具许可明细不完整。');
 return raw as unknown as ToolCompatibility;
}
