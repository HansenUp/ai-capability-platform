import type {Operator} from './console-client';
export type ManagedProcessScope={operator:Operator;requestId:string;startup?:boolean;sessionId?:string;agentId?:string;version?:string;turnId?:string};
export type ManagedProcessEvent={seq:number;type:string;call_id:string|null;tool_name:string|null;status:string|null;summary:string;event_payload_digest:string};
export type ManagedProcess={protocol:'builder-managed-process-v1';scope:{tenant_id:string;user_id:string;session_id:string|null;request_id:string;turn_request_id:string|null;turn_id:string|null;agent_id:string|null;version:string|null;startup_request_id:string|null};phase:'registering'|'registered'|'running'|'terminal'|'unknown';turn_state:null|'planning'|'unknown'|'completed'|'failed'|'cancelled';managed_run:null|{run_id:string;agent_id:string;version:string;definition_digest:string;state:string;last_seq:number};items:ManagedProcessEvent[];next_seq:number;complete:boolean;outcome:null|{decision:'propose'|'clarify'|'refuse'|'unavailable';question:string|null;proposal_action_id:string|null}};
function object(v:unknown):v is Record<string,unknown>{return !!v&&typeof v==='object'&&!Array.isArray(v);}
function text(v:unknown,max=128):v is string{return typeof v==='string'&&v.length>0&&v.length<=max;}
function nullable(v:unknown,max=128):v is string|null{return v===null||text(v,max);}
function integer(v:unknown,min=0):v is number{return typeof v==='number'&&Number.isSafeInteger(v)&&v>=min;}
function digest(v:unknown):v is string{return typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);}
function fail():never{throw new Error('受管工具过程与当前请求或身份不匹配，未采用返回内容。');}
export function managedProcessPath(scope:ManagedProcessScope,since=0):string{
 if(!integer(since)||!text(scope.requestId)||(!scope.startup&&!text(scope.sessionId)))return fail();
 return (scope.startup?'/builder/conversation-starts/'+encodeURIComponent(scope.requestId):'/builder/sessions/'+encodeURIComponent(scope.sessionId!)+'/conversation/by-request/'+encodeURIComponent(scope.requestId))+'/managed-events?since_seq='+since;
}
export function parseManagedProcess(value:unknown,expected:ManagedProcessScope,since=0):ManagedProcess{
 if(!object(value)||value.protocol!=='builder-managed-process-v1'||!object(value.scope)||!integer(since))return fail();const s=value.scope;
 if(s.tenant_id!==expected.operator.tenant||s.user_id!==expected.operator.user||s.request_id!==expected.requestId||!nullable(s.session_id)||!nullable(s.turn_request_id)||!nullable(s.turn_id)||!nullable(s.agent_id,64)||!nullable(s.version,32)||!nullable(s.startup_request_id))return fail();
 if(expected.startup){if(s.startup_request_id!==expected.requestId||(s.turn_request_id!==null&&s.turn_request_id!=='start-'+expected.requestId))return fail();}else if(s.session_id!==expected.sessionId||s.startup_request_id!==null||(s.turn_request_id!==null&&s.turn_request_id!==expected.requestId))return fail();
 if((expected.agentId!==undefined&&s.agent_id!==expected.agentId)||(expected.version!==undefined&&s.version!==expected.version)||(expected.turnId!==undefined&&s.turn_id!==expected.turnId))return fail();
 if(!['registering','registered','running','terminal','unknown'].includes(String(value.phase))||(value.turn_state!==null&&!['planning','unknown','completed','failed','cancelled'].includes(String(value.turn_state)))||!Array.isArray(value.items)||value.items.length>500||!integer(value.next_seq)||value.next_seq<since||typeof value.complete!=='boolean')return fail();
 let run:ManagedProcess['managed_run']=null;
 if(value.managed_run!==null){const r=value.managed_run;if(!object(r)||!text(r.run_id)||!text(r.agent_id,64)||!r.agent_id.startsWith('platform-builder-')||r.agent_id===s.agent_id||!text(r.version,32)||!digest(r.definition_digest)||!text(r.state,64)||!integer(r.last_seq)||r.last_seq<value.next_seq||s.session_id===null||s.turn_id===null||s.agent_id===null||s.version===null)return fail();run={run_id:r.run_id,agent_id:r.agent_id,version:r.version,definition_digest:r.definition_digest,state:r.state,last_seq:r.last_seq};}
 const nextSeq=value.next_seq as number;let last=since;const items=value.items.map(raw=>{if(!object(raw)||!integer(raw.seq,1)||raw.seq<=last||raw.seq>nextSeq||!text(raw.type,64)||!nullable(raw.call_id)||!nullable(raw.tool_name)||!nullable(raw.status,64)||!text(raw.summary,2000)||!digest(raw.event_payload_digest))return fail();last=raw.seq;return {seq:raw.seq,type:raw.type,call_id:raw.call_id,tool_name:raw.tool_name,status:raw.status,summary:raw.summary,event_payload_digest:raw.event_payload_digest};});
 if(!run&&items.length)return fail();if(value.phase==='registering'&&(value.complete||items.length||run))return fail();
 let outcome:ManagedProcess['outcome']=null;
 if(value.outcome!==null){const o=value.outcome;if(!object(o)||!['propose','clarify','refuse','unavailable'].includes(String(o.decision))||!nullable(o.question,4000)||!nullable(o.proposal_action_id)||(o.decision==='clarify'&&o.question===null)||(o.decision==='propose'&&o.proposal_action_id===null))return fail();outcome={decision:o.decision as NonNullable<ManagedProcess['outcome']>['decision'],question:o.question,proposal_action_id:o.proposal_action_id};}
 return {protocol:'builder-managed-process-v1',scope:{tenant_id:s.tenant_id as string,user_id:s.user_id as string,session_id:s.session_id,request_id:s.request_id as string,turn_request_id:s.turn_request_id,turn_id:s.turn_id,agent_id:s.agent_id,version:s.version,startup_request_id:s.startup_request_id},phase:value.phase as ManagedProcess['phase'],turn_state:value.turn_state as ManagedProcess['turn_state'],managed_run:run,items,next_seq:value.next_seq,complete:value.complete,outcome};
}
export function mergeManagedProcess(previous:ManagedProcess|null,next:ManagedProcess):ManagedProcess{
 if(!previous)return next;
 for(const key of ['tenant_id','user_id','request_id','startup_request_id'] as const)if(previous.scope[key]!==next.scope[key])return fail();
 for(const key of ['session_id','turn_request_id','turn_id','agent_id','version'] as const)if(previous.scope[key]!==null&&previous.scope[key]!==next.scope[key])return fail();
 if(previous.managed_run){if(!next.managed_run||['run_id','agent_id','version','definition_digest'].some(k=>previous.managed_run![k as keyof NonNullable<ManagedProcess['managed_run']>]!==next.managed_run![k as keyof NonNullable<ManagedProcess['managed_run']>]))return fail();}
 if(['completed','failed','cancelled'].includes(previous.turn_state??'')&&next.turn_state!==previous.turn_state)return fail();
 if(next.next_seq<previous.next_seq)return fail();const items=[...previous.items];for(const row of next.items){const old=items.find(i=>i.seq===row.seq);if(old&&JSON.stringify(old)!==JSON.stringify(row))return fail();if(!old)items.push(row);}if(items.length>1000)throw new Error('本次工具过程显示预算已满，请保留原请求标识并查看原Run；不会重新派发。');return {...next,items:items.sort((a,b)=>a.seq-b.seq)};
}
