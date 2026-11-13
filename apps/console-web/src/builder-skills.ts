import type {Operator} from './console-client';
import {parseSkillCatalog,readCapabilityFields,type SkillCatalog} from './capability-catalog';
export type BuilderSkillScope={operator:Operator;sessionId:string;agentId:string;version:string};
export function parseBuilderSkills(value:unknown,scope:BuilderSkillScope,digest:string):SkillCatalog{
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Skill目录范围不匹配。');const v=value as Record<string,unknown>;
 if(v.protocol!=='builder-session-capabilities-v1'||v.session_id!==scope.sessionId||v.tenant_id!==scope.operator.tenant||v.user_id!==scope.operator.user||v.agent_id!==scope.agentId||v.version!==scope.version||v.category!=='skills'||v.status!=='verified_current_catalog'||v.complete!==false||v.selection_is_authorization!==false)throw new Error('Skill目录范围不匹配。');
 return parseSkillCatalog(v.catalog,{agent_id:scope.agentId,version:scope.version,tenant_id:scope.operator.tenant,subject:'human:'+scope.operator.user},digest);
}
export function builderSkillsCommand(configText:string,catalog:SkillCatalog,selected:string[]):string{
 const config:unknown=JSON.parse(configText);if(!config||typeof config!=='object'||Array.isArray(config))throw new Error('当前配置不是JSON对象。');const c=config as Record<string,unknown>;
 if(['local_generation','synthetic_rag','rag','retrieval_config','knowledge','retrieval'].some(k=>k in c))throw new Error('当前独立生成或RAG配置不兼容Skill，不会自动删除配置。');
 if(!selected.length||new Set(selected).size!==selected.length)throw new Error('请选择当前目录中的只读Skill。');
 const skills=readCapabilityFields(c).skills;
 for(const key of selected){const item=catalog.items.find(s=>s.name+'@'+s.version===key);if(!item||item.risk_level!=='read'||item.requires_approval)throw new Error('所选Skill不在本次可选的只读免审批范围。');if(skills.some(s=>s.name===item.name&&s.version!==item.version))throw new Error('已配置同名不同版本Skill，请先明确处理原版本。');if(!skills.some(s=>s.name===item.name&&s.version===item.version))skills.push({name:item.name,version:item.version});}
 const command='/merge config '+JSON.stringify({skills});if(command.length>2000)throw new Error('Skill指令超过对话长度，请减少本次选择。');return command;
}
