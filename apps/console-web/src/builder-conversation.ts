import {builderInputLength} from './builder-full-input';
import type {Operator} from './console-client';

export type PlannerDecision='propose'|'clarify'|'refuse'|'unavailable';
export type ConversationTurn={
 id:string;request_id:string;state:'planning'|'completed'|'failed'|'unknown'|'cancelled';
 input:{request_id:string;message:string;expected_revision:number;planning_mode?:'managed-runtime-v1';revise_proposal_id?:string;revise_proposal_digest?:string};
 result:{decision:PlannerDecision;question?:string|null;reason?:string;proposal_action_id?:string;evidence?:Record<string,unknown>}|null;
 created_at:string;
};
export type ConversationHistory={turns:ConversationTurn[];complete:boolean};
function record(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
function text(value:unknown,limit:number):value is string{return typeof value==='string'&&value.length>0&&value.length<=limit;}
function fail():never{throw new Error('对话回执与当前会话不匹配，未采用返回内容。');}

export function parseConversationTurn(value:unknown):ConversationTurn{
 if(!record(value)||!text(value.id,128)||!text(value.request_id,128)||!text(value.created_at,100)||!Number.isFinite(Date.parse(value.created_at)))return fail();
 if(!['planning','completed','failed','unknown','cancelled'].includes(String(value.state))||!record(value.input))return fail();
 const input=value.input;
 if(input.request_id!==value.request_id||!(typeof input.message==='string'&&builderInputLength(input.message)>0&&builderInputLength(input.message)<=2000)||typeof input.expected_revision!=='number'||!Number.isSafeInteger(input.expected_revision)||input.expected_revision<0)return fail();
 const modeFields=input.planning_mode===undefined?{}:input.planning_mode==='managed-runtime-v1'?{planning_mode:'managed-runtime-v1' as const}:fail();
 const hasRevision='revise_proposal_id' in input||'revise_proposal_digest' in input;
 const revisionFields=hasRevision?conversationRevisionFields({id:input.revise_proposal_id as string,digest:input.revise_proposal_digest as string}):{};
 let result:ConversationTurn['result']=null;
 if(value.result!==null){
  if(!record(value.result)||!['propose','clarify','refuse','unavailable'].includes(String(value.result.decision)))return fail();
  const raw=value.result;
  if(raw.decision==='clarify'&&!text(raw.question,4000))return fail();
  if(raw.decision==='propose'&&!text(raw.proposal_action_id,128))return fail();
  if(raw.reason!==undefined&&typeof raw.reason!=='string')return fail();
  if(raw.question!==undefined&&raw.question!==null&&typeof raw.question!=='string')return fail();
  if(raw.evidence!==undefined&&!record(raw.evidence))return fail();
  result={decision:raw.decision as PlannerDecision,question:raw.question as string|null|undefined,
   reason:raw.reason as string|undefined,proposal_action_id:raw.proposal_action_id as string|undefined,
   evidence:raw.evidence as Record<string,unknown>|undefined};
 }
 if(value.state==='completed'&&(!result||result.decision==='unavailable'))return fail();
 if(value.state==='failed'&&result&&result.decision!=='unavailable')return fail();
 return {id:value.id,request_id:value.request_id,state:value.state as ConversationTurn['state'],
  input:{request_id:value.request_id,message:input.message,expected_revision:input.expected_revision,...revisionFields,...modeFields},result,created_at:value.created_at};
}

export function parseConversationHistory(value:unknown,sessionId:string,op:Operator):ConversationHistory{
 if(!record(value)||value.protocol!=='builder-conversation-v1'||value.session_id!==sessionId||value.tenant_id!==op.tenant||value.user_id!==op.user||!Array.isArray(value.turns)||value.turns.length>100||typeof value.complete!=='boolean')return fail();
 const turns=value.turns.map(parseConversationTurn);
 if(new Set(turns.map(t=>t.id)).size!==turns.length||new Set(turns.map(t=>t.request_id)).size!==turns.length)return fail();
 return {turns,complete:value.complete};
}

export function turnIsActive(turn:ConversationTurn):boolean{return turn.state==='planning'||turn.state==='unknown';}

export type PendingRevisionTarget={id:string;digest:string};
export function conversationRevisionFields(target:PendingRevisionTarget|undefined):{revise_proposal_id?:string;revise_proposal_digest?:string}{
 if(target===undefined)return {};
 if(!target||typeof target.id!=='string'||!/^[a-f0-9]{32}$/.test(target.id)||typeof target.digest!=='string'||!/^[a-f0-9]{64}$/.test(target.digest))return fail();
 return {revise_proposal_id:target.id,revise_proposal_digest:target.digest};
}

/** Only the server's explicit-command receipt can identify a model-free turn. */
export function isExplicitCommandEvidence(value:unknown):boolean{
 return record(value)&&value.protocol==='builder-explicit-user-command-v1'&&value.native_model_called===false&&value.fresh_inference===false&&value.model_call_scope==='planning_llm'&&value.planning_model_called===false;
}

export function conversationPlanningFields(managed:boolean,revision=false):{planning_mode?:'managed-runtime-v1'}{
 if(!managed)return {};if(revision)throw new Error('受管工具循环暂不支持修订未保存提案，请使用原修订通路。');return {planning_mode:'managed-runtime-v1'};
}
