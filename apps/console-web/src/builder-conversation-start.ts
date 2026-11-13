import type {Operator} from './console-client';
import {parseConversationTurn,type ConversationTurn} from './builder-conversation';
import {object,parseSemanticTurn,type SemanticTurn} from './builder-semantic-intent';
export type SemanticStartProtocol='builder-semantic-extract-v5'|'builder-semantic-extract-v6'|'builder-semantic-extract-v7'|'builder-semantic-extract-v8'|'builder-semantic-extract-v9';
export type StartRecovery={request_id:string;planning_mode?:'managed-runtime-v1';planning_protocol?:SemanticStartProtocol};
export type ConversationStart={requestId:string;sessionId:string;agentId:string;version:'1';state:'completed'|'planning'|'failed'|'unknown';turn:ConversationTurn|null;semanticTurn?:SemanticTurn|null;planningProtocol?:SemanticStartProtocol;replayed:boolean;planningMode?:'managed-runtime-v1'};
const uuid=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value);
const semanticProtocol=(value:unknown):value is SemanticStartProtocol=>value==='builder-semantic-extract-v5'||value==='builder-semantic-extract-v6'||value==='builder-semantic-extract-v7'||value==='builder-semantic-extract-v8'||value==='builder-semantic-extract-v9';
function fail():never{throw new Error('搭建启动回执与当前用户或原请求不匹配，未采用返回会话。');}
export function parseConversationStart(raw:unknown,op:Operator,requestId:string,message?:string,expectedMode?:'managed-runtime-v1',expectedProtocol?:SemanticStartProtocol):ConversationStart{
 if(!uuid(requestId)||!object(raw))return fail();const value=raw;
 if(value.protocol!=='builder-conversation-start-v1'||value.request_id!==requestId||value.tenant_id!==op.tenant||value.user_id!==op.user||typeof value.session_id!=='string'||!/^[a-f0-9]{64}$/.test(value.session_id)||value.agent_id!=='agent-'+value.session_id.slice(0,32)||value.version!=='1'||!['completed','planning','failed','unknown'].includes(String(value.state))||typeof value.replayed!=='boolean'||!object(value.session))return fail();
 const session=value.session;if(session.id!==value.session_id||session.agent_id!==value.agent_id||session.version!=='1'||!Number.isSafeInteger(session.revision)||Number(session.revision)<1)return fail();
 if(value.planning_protocol!==undefined&&!semanticProtocol(value.planning_protocol)||expectedProtocol!==undefined&&value.planning_protocol!==expectedProtocol)return fail();
 let turn:ConversationTurn|null=null,semanticTurn:SemanticTurn|null=null;
 if(semanticProtocol(value.planning_protocol)){
  if(expectedMode!==undefined||message?.trimStart().startsWith('/'))return fail();
  if(value.turn!==null){
   semanticTurn=parseSemanticTurn(value.turn,{sessionId:value.session_id,agentId:value.agent_id as string,version:'1',expectedRevision:0,operator:op});
   if(semanticTurn.input.semantic_extract_protocol!==value.planning_protocol||semanticTurn.input.planning_mode!==undefined)return fail();
  }
 }else {if(object(value.turn)&&object(value.turn.input)&&(value.turn.input.semantic_protocol!==undefined||value.turn.input.semantic_extract_protocol!==undefined))return fail();turn=value.turn===null?null:parseConversationTurn(value.turn);}
 const original=semanticTurn??turn;
 if(original&&(original.request_id!=='start-'+requestId||original.input.expected_revision!==0||(message!==undefined&&original.input.message!==message)))return fail();
 if(turn&&(message!==undefined||expectedMode!==undefined)&&turn.input.planning_mode!==expectedMode)return fail();
 if(value.state==='completed'&&original?.state!=='completed'||value.state==='planning'&&original&&original.state!=='planning'||value.state==='failed'&&(!original||!['failed','cancelled'].includes(original.state))||value.state==='unknown'&&original&&['completed','failed','cancelled'].includes(original.state))return fail();
 return {requestId,sessionId:value.session_id,agentId:value.agent_id as string,version:'1',state:value.state as ConversationStart['state'],turn,replayed:value.replayed,...(turn?.input.planning_mode?{planningMode:turn.input.planning_mode}:{}),...(semanticProtocol(value.planning_protocol)?{planningProtocol:value.planning_protocol,semanticTurn}:{})};
}
export function parseStartRecovery(raw:unknown):StartRecovery|null{
 if(!object(raw)||!uuid(raw.request_id)||(raw.planning_mode!==undefined&&raw.planning_mode!=='managed-runtime-v1')||(raw.planning_protocol!==undefined&&!semanticProtocol(raw.planning_protocol))||(raw.planning_mode!==undefined&&raw.planning_protocol!==undefined))return null;
 return {request_id:raw.request_id,...(raw.planning_mode==='managed-runtime-v1'?{planning_mode:'managed-runtime-v1' as const}:{}),...(semanticProtocol(raw.planning_protocol)?{planning_protocol:raw.planning_protocol}:{})};
}
export function canOpenConversationStart(value:ConversationStart|null){return !!value&&!!(value.semanticTurn||!(['planning','unknown'].includes(value.state)&&value.turn===null));}

export function canAutoHandoffConversationStart(value:ConversationStart|null){return canOpenConversationStart(value)&&(value?.semanticTurn??value?.turn)?.state!=='cancelled';}
