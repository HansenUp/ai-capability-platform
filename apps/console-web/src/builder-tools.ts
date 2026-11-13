import type {Operator} from './console-client';
import {capabilityLimit,parseCapabilityCatalog,readCapabilityFields,type CatalogTool,type CapabilityCatalog} from './capability-catalog';
export type BuilderToolCatalog=Omit<CapabilityCatalog,'tools'>&{tools:(CatalogTool&{risk_level:'read'|'write_low'|'write_high'})[]};
export type BuilderToolScope={operator:Operator;sessionId:string;agentId:string;version:string};
export function parseBuilderTools(value:unknown,scope:BuilderToolScope,query:string):BuilderToolCatalog{
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('工具目录范围不匹配。');
 const v=value as Record<string,unknown>;
 if(v.protocol!=='builder-session-capabilities-v1'||v.session_id!==scope.sessionId||v.tenant_id!==scope.operator.tenant||v.user_id!==scope.operator.user||v.agent_id!==scope.agentId||v.version!==scope.version||v.category!=='tools'||v.status!=='verified_current_catalog'||v.complete!==false||v.selection_is_authorization!==false)throw new Error('工具目录范围不匹配。');
 const raw=v.catalog as Record<string,unknown>;if(raw?.create_context===true&&(!Number.isSafeInteger(raw.session_revision)||Number(raw.session_revision)<0||raw.selection_is_authorization!==false||raw.config_digest!=='74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b'))throw new Error('未保存目标目录上下文不匹配。');if(!raw||!Array.isArray(raw.tools)||raw.tools.some(t=>!t||typeof t!=='object'||!['read','write_low','write_high'].includes((t as Record<string,unknown>).risk_level as string)))throw new Error('工具风险级别无效。');
 const parsed=parseCapabilityCatalog(v.catalog,{agent_id:scope.agentId,version:scope.version,tenant_id:scope.operator.tenant,subject:'human:'+scope.operator.user,query});
 return {...parsed,tools:parsed.tools.map((t,i)=>({...t,risk_level:(raw.tools as {risk_level:'read'|'write_low'|'write_high'}[])[i].risk_level}))};
}
export function builderToolsCommand(configText:string,catalog:BuilderToolCatalog,selected:string[]):string{
 const config:unknown=JSON.parse(configText);if(!config||typeof config!=='object'||Array.isArray(config))throw new Error('当前配置不是JSON对象。');const c=config as Record<string,unknown>;
 if(['local_generation','synthetic_rag','rag','retrieval_config','knowledge','retrieval'].some(k=>k in c))throw new Error('当前独立生成或RAG配置不兼容工具，不会自动删除配置。');
 const existing=readCapabilityFields(c).tools;
 if(!selected.length||new Set(selected).size!==selected.length||selected.some(name=>!catalog.tools.some(t=>t.name===name&&t.risk_level==='read')))throw new Error('请选择当前已核验目录中的工具。');
 const tools=[...new Set([...existing,...selected])];if(tools.length>capabilityLimit(c))throw new Error('所选工具超过当前核心工具上限。');
 const command='/merge config '+JSON.stringify({tools});if(command.length>2000)throw new Error('工具指令超过对话长度，请减少本次选择。');return command;
}
