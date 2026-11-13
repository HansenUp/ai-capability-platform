import type {Operator} from './console-client';
import {ragReference,ragEvidence,type RagEvidence,type RagReference} from './rag-agent-flow';
import {parseDraftAttempt,type DraftAttempt} from './draft-debug';
export type BuilderDebugTarget={agentId:string;version:string};
export type BuilderDebugSource={snapshot:Record<string,unknown>;snapshot_digest:string};
const record=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
function fail():never{throw new Error('调试回执与当前会话草稿不匹配，未采用返回内容。');}
export function parseBuilderDebugSource(raw:unknown,target:BuilderDebugTarget):BuilderDebugSource{
 if(!record(raw)||raw.protocol!=='builder-debug-source-v1'||raw.agent_id!==target.agentId||raw.version!==target.version||raw.attempt_scope!=='signed_human_and_target'||typeof raw.snapshot_digest!=='string'||!/^[a-f0-9]{64}$/.test(raw.snapshot_digest)||!record(raw.snapshot))return fail();
 const snapshot=raw.snapshot;
 if(snapshot.agent_id!==target.agentId||snapshot.version!==target.version||typeof snapshot.system_prompt!=='string'||typeof snapshot.model_alias!=='string'||!(snapshot.harness===null||typeof snapshot.harness==='string')||!record(snapshot.config))return fail();
 return {snapshot,snapshot_digest:raw.snapshot_digest};
}
export function parseBuilderDebugAttempt(raw:unknown,target:BuilderDebugTarget,id?:string):DraftAttempt{
 const attempt=parseDraftAttempt(raw);
 if(attempt.source_agent!==target.agentId||attempt.source_version!==target.version||(id!==undefined&&attempt.attempt_id!==id))return fail();
 return attempt;
}
export function parseBuilderDebugActive(raw:unknown,target:BuilderDebugTarget):{active:DraftAttempt|null;previous:DraftAttempt|null;busyOther:boolean}{
 if(!record(raw)||raw.protocol!=='builder-debug-active-v1'||raw.agent_id!==target.agentId||raw.version!==target.version||raw.attempt_scope!=='signed_human_and_target'||typeof raw.busy_other_target!=='boolean'||(raw.busy_other_target&&raw.active!==null))return fail();
 return {active:raw.active===null?null:parseBuilderDebugAttempt(raw.active,target),previous:raw.previous_attempt===undefined||raw.previous_attempt===null?null:parseBuilderDebugAttempt(raw.previous_attempt,target),busyOther:raw.busy_other_target};
}

export type BuilderRunEvidence={complete:boolean;runState:string;reference:RagReference|null;evidence:RagEvidence|null;items:{seq:number;type:string;payload:Record<string,unknown>;ts:string}[]};
export function parseBuilderRunEvidence(raw:unknown,attempt:DraftAttempt,scope:{sessionId:string;operator:Operator}):BuilderRunEvidence{
 if(!record(raw)||raw.session_id!==scope.sessionId||raw.tenant_id!==scope.operator.tenant||raw.user_id!==scope.operator.user||raw.protocol!=='isolated-draft-run-evidence-v1'||raw.attempt_id!==attempt.attempt_id||raw.debug_id!==attempt.debug_id||raw.source_agent!==attempt.source_agent||raw.source_version!==attempt.source_version||raw.snapshot_digest!==attempt.snapshot_digest||raw.run_id!==attempt.result?.run_id||typeof raw.run_id!=='string'||typeof raw.run_state!=='string'||typeof raw.complete!=='boolean'||!Array.isArray(raw.items)||raw.items.length>10)return fail();
 const reference=raw.rag_reference===null?null:ragReference(raw.rag_reference);
 let prior=0;
 const items=raw.items.map((v:unknown)=>{if(!record(v)||!Number.isSafeInteger(v.seq)||Number(v.seq)<=prior||v.type!=='rag.retrieved'||!record(v.payload)||typeof v.ts!=='string'||!Number.isFinite(Date.parse(v.ts)))return fail();prior=Number(v.seq);return {seq:prior,type:'rag.retrieved',payload:v.payload,ts:v.ts};});
 if(!reference&&items.length)return fail();
 const evidence=raw.complete?ragEvidence(items,true):null;
 if(raw.complete&&reference){
  if(!evidence||evidence.document_id!==reference.document_id||evidence.version!==reference.version||evidence.sha256!==reference.sha256)return fail();
  const same=(a:unknown,b:unknown):boolean=>{if(a===null||b===null||typeof a!=='object'||typeof b!=='object')return a===b;if(Array.isArray(a)||Array.isArray(b))return Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>same(v,b[i]));const x=a as Record<string,unknown>,y=b as Record<string,unknown>;return Object.keys(x).length===Object.keys(y).length&&Object.keys(x).every(k=>k in y&&same(x[k],y[k]));};
  if(!same(evidence.search,reference.search)||!!evidence.generation!==!!reference.generation)return fail();
  if(reference.generation&&(evidence.generation?.model_digest!==reference.generation.model_digest||evidence.generation?.policy!==reference.generation.policy||!same(evidence.generation?.evaluation,reference.generation.evaluation)))return fail();
 }
 return {complete:raw.complete,runState:raw.run_state,reference,evidence,items};
}

export function redactBuilderDebugContent(attempt:DraftAttempt):DraftAttempt{
 const permitted=new Set(['protocol','execution_mode','formal_run','run_id','snapshot_digest','external_effect']);
 const result=Object.fromEntries(Object.entries(attempt.result??{}).filter(([key])=>permitted.has(key)));
 return {...attempt,result:{...result,content_available:false}};
}
