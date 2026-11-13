import type {Operator} from './console-client';
export type ForkScope={operator:Operator;sessionId:string;agentId:string;version:string};
export type ForkIntent={request_id:string;new_version:string;source_digest:string};
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/,sha=/^[a-f0-9]{64}$/;
function obj(v:unknown):v is Record<string,any>{return !!v&&typeof v==='object'&&!Array.isArray(v);}
function owner(v:Record<string,any>,s:ForkScope){if(v.tenant_id!==s.operator.tenant||v.user_id!==s.operator.user)throw new Error('新版本回执不属于当前用户或租户。');}
export function forkStorageKey(s:ForkScope){return 'builder.version-fork.v1:'+JSON.stringify([s.operator.tenant,s.operator.user,s.sessionId,s.agentId,s.version]);}
export function parseForkIntent(v:unknown):ForkIntent{if(!obj(v)||Object.keys(v).sort().join(',')!=='new_version,request_id,source_digest'||!uuid.test(v.request_id)||typeof v.new_version!=='string'||!v.new_version.trim()||v.new_version.length>32||!sha.test(v.source_digest))throw new Error('原复制请求记录不可核验，请保留现场并联系管理员。');return {request_id:v.request_id,new_version:v.new_version,source_digest:v.source_digest};}
export function forkSource(v:unknown,s:ForkScope):string{if(!obj(v)||v.protocol!=='builder-version-fork-source-v1'||v.session_id!==s.sessionId||v.agent_id!==s.agentId||v.version!==s.version||v.status!=='published'||!sha.test(v.source_digest))throw new Error('发布源与当前会话不一致，请重新核对。');owner(v,s);return v.source_digest;}
export function forkReceipt(v:unknown,s:ForkScope,i:ForkIntent):string{
 if(!obj(v)||v.protocol!=='builder-version-fork-v1'||v.source_session_id!==s.sessionId||v.source_digest!==i.source_digest||v.new_version!==i.new_version||v.request_id!==i.request_id||typeof v.replayed!=='boolean')throw new Error('复制回执与原请求不一致，只能继续核对原请求。');owner(v,s);
 const session=v.session,action=v.action;if(!obj(session)||typeof session.id!=='string'||!session.id||session.id===s.sessionId||session.agent_id!==s.agentId||session.version!==i.new_version||!obj(action)||typeof action.id!=='string'||!action.id)throw new Error('新版本回执目标不可核验，只能继续核对原请求。');
 if(action.state==='pending'){if(session.pending_action_id!==action.id)throw new Error('原提案不再是当前待确认提案。');}
 else if(action.state==='completed'){const result=action.result;if(session.pending_action_id===action.id||!obj(result)||result.agent_id!==s.agentId||result.version!==i.new_version||result.tenant!==s.operator.tenant||!Number.isSafeInteger(result.revision)||result.revision<1)throw new Error('原保存回执目标不可核验。');}
 else if(action.state==='cancelled'){if(session.pending_action_id===action.id)throw new Error('取消回执与当前待确认状态冲突。');}
 else throw new Error('原复制提案尚未取得可核验终态，请继续只读核对。');return session.id;
}
export function forkNoEffect(status:number,body:unknown):boolean{return [400,409,422].includes(status)&&obj(body)&&obj(body.detail)&&body.detail.no_effect===true&&['source_changed','target_exists','source_not_published'].includes(body.detail.code);}
