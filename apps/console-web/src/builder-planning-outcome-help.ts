import type {Operator} from './console-client';
import {parseConversationTurn} from './builder-conversation';

export type PlanningOutcomeScope={operator:Operator;sessionId:string;agentId:string;version:string;requestId:string;turnId:string};
export type PlanningOutcomeAction={sessionId:string;agentId:string;version:string;requestId:string;turnId:string;action:'read-original'|'prepare-new-input'};
export type PlanningOutcomeState={historyComplete:boolean;hasPendingProposal:boolean;blocked:boolean;composerHasText:boolean};
export type PlanningOutcomeHelp={title:string;message:string;action:PlanningOutcomeAction;canRead:boolean;canPrepare:boolean;lockReason:string};
const text=(v:unknown,max=128):v is string=>typeof v==='string'&&v.length>0&&v.length<=max;
export function planningOutcomeHelp(raw:unknown,scope:PlanningOutcomeScope,state:PlanningOutcomeState):PlanningOutcomeHelp|null{
 if(!scope||!scope.operator||![scope.operator.tenant,scope.operator.user,scope.operator.role,scope.sessionId,scope.agentId,scope.version,scope.requestId,scope.turnId].every(v=>text(v)))throw new Error('原规划请求范围不可核验。');
 if(!state||['historyComplete','hasPendingProposal','blocked','composerHasText'].some(k=>typeof state[k as keyof PlanningOutcomeState]!=='boolean'))throw new Error('原规划请求状态不可核验。');
 const turn=parseConversationTurn(raw);
 if(turn.id!==scope.turnId||turn.request_id!==scope.requestId)throw new Error('原规划回执与当前请求不匹配。');
 if(!['failed','unknown','cancelled'].includes(turn.state))return null;
 const action={sessionId:scope.sessionId,agentId:scope.agentId,version:scope.version,requestId:scope.requestId,turnId:scope.turnId,action:'read-original' as PlanningOutcomeAction['action']};
 const uncertain=turn.state==='unknown';
 const title=uncertain?'这次规划的结果仍待核对':turn.state==='cancelled'?'这次规划已逻辑停止':'这次规划没有取得可确认提案';
 const message=uncertain?'先读取这个原请求的持久回执。结果未知不能当作没有执行，也不会重新发送原请求。':turn.state==='cancelled'?'停止记录不证明模型进程已退出。原请求和工具过程继续保留；如需处理仍在运行的原Run，请使用原运行恢复入口。':'服务端记录了本轮失败。原需求、原请求和工具证据继续保留；失败原因以原记录为准，不会自动重试或替你保存配置。';
 const lockReason=state.blocked?'请先完成当前操作或原运行核对。':!state.historyComplete?'原记录尚未读完整，先核对原请求。':state.hasPendingProposal?'请先核对并明确处理当前在途、待核对或待确认状态。':state.composerHasText?'输入框已有未发送内容，先自行保留或处理；不会覆盖。':'';
 return {title,message,action,canRead:!state.blocked,canPrepare:!uncertain&&!lockReason,lockReason};
}
export function planningOutcomeAction(view:PlanningOutcomeHelp,kind:PlanningOutcomeAction['action']):PlanningOutcomeAction|null{
 if(kind==='read-original'&&!view.canRead||kind==='prepare-new-input'&&!view.canPrepare)return null;
 return {...view.action,action:kind};
}
