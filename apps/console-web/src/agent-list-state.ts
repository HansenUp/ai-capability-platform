import type {AgentVersion} from './console-client';

export interface AgentReadFailure {kind:'denied'|'timeout'|'unavailable'|'configuration';title:string;detail:string}
export type AgentConfigurationIssue='source-missing'|'tools-shape'|'skills-shape'|'redlines-shape';
const configurationMessages:Record<AgentConfigurationIssue,string>={
 'source-missing':'指定版本不可见或不存在，未填充其他版本。',
 'tools-shape':'已有 tools 配置不兼容，请使用高级配置工具，未覆盖原文。',
 'skills-shape':'已有 Skill 引用不兼容，请使用高级配置工具，未覆盖原文。',
 'redlines-shape':'已有红线配置不兼容，请使用高级配置工具，未覆盖原文。',
};
export class AgentConfigurationError extends Error {
 constructor(issue:AgentConfigurationIssue){super(configurationMessages[issue]);this.name='AgentConfigurationError';}
}
export function agentReadFailure(error:unknown):AgentReadFailure {
 if(error instanceof AgentConfigurationError)return {kind:'configuration',title:'已有配置暂不可编辑',detail:error.message};
 const status=error&&typeof error==='object'&&'status' in error?Number(error.status):null;
 if(status===401||status===403)return {kind:'denied',title:'当前身份未取得读取权限',detail:'请核对当前用户、租户和管理归属。未保留旧版本，也不会将拒绝解释为空列表。'};
 if(status===408||status===504||(error instanceof DOMException&&['TimeoutError','AbortError'].includes(error.name)))return {kind:'timeout',title:'读取超时，结果尚不可用',detail:'尚未取得可核验的版本列表。可显式重新读取；此操作不会保存、发布或创建 Run。'};
 return {kind:'unavailable',title:'暂时无法读取版本',detail:'服务、连接或返回格式未能通过核验。未保留旧数据；请检查服务后显式重新读取。'};
}
export function agentManagementRole(role:string):boolean{return ['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(role);}
export function parseAgentRows(value:unknown):AgentVersion[]{
 if(!Array.isArray(value)||value.some(row=>!row||typeof row!=='object'||typeof row.agent_id!=='string'||!row.agent_id||typeof row.version!=='string'||!row.version||typeof row.status!=='string'||typeof row.model_alias!=='string'||typeof row.system_prompt!=='string'||(row.harness!==null&&typeof row.harness!=='string')||!row.config||typeof row.config!=='object'||Array.isArray(row.config)||!row.canary||!Number.isInteger(row.canary.percent)||row.canary.percent<0||row.canary.percent>100||!Array.isArray(row.canary.allowlist)))throw new Error('invalid agent list response');
 return value as AgentVersion[];
}
