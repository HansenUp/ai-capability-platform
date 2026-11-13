import type {Operator} from './console-client';
import {builderQualityCapture,type BuilderCaptureIntent,type BuilderQualityScope} from './builder-quality';
import type {QualityCapture} from './quality-chain';
export type CaptureRecovery={pending:BuilderCaptureIntent|null;capture:QualityCapture|null;canStartNew:boolean;originalRunId:string|null};
const sha=/^[a-f0-9]{64}$/;
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const object=(v:unknown):v is Record<string,unknown>=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const exact=(v:Record<string,unknown>,keys:string[])=>Object.keys(v).sort().join(',')===[...keys].sort().join(',');
const canonical=(v:unknown):string=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':object(v)?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
async function digest(v:unknown):Promise<string>{return [...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(canonical(v))))].map(n=>n.toString(16).padStart(2,'0')).join('');}
function fail():never{throw new Error('原固化请求与当前身份、会话或来源不一致；请保留原请求，只读核对，不要重新固化。');}
const wireKeys=['request_id','run_id','fields','expected_last_seq','preview_digest','consent'];
const bodyKeys=[...wireKeys,'agent_id','agent_version'];
const proofKeys=['protocol','request_id','request_digest','tenant_id','subject','agent_id','agent_version','source_run_id','source_last_seq','fields'];
/** Server navigation is reauthorized, never an approval/no-effect claim or POST retry instruction. */
export async function builderCaptureRecovery(raw:unknown,op:Operator,sessionId:string,scope:BuilderQualityScope):Promise<CaptureRecovery|null>{
 if(raw===undefined)return null; // Old state envelopes retain their legacy bookmark semantics.
 if(!object(raw)||!exact(raw,['protocol','session_id','tenant_id','user_id','agent_id','agent_version','request_id','request_digest','original_request','status','value','no_effect','can_start_new','authorizes_publication'])
  ||raw.protocol!=='builder-capture-recovery-v1'||raw.session_id!==sessionId||raw.tenant_id!==op.tenant||raw.user_id!==op.user||raw.agent_id!==scope.agentId||raw.agent_version!==scope.version||raw.no_effect!==false||raw.authorizes_publication!==false)return fail();
 if(raw.status==='no_request'){
  if(raw.request_id!==null||raw.request_digest!==null||raw.original_request!==null||raw.value!==null||raw.can_start_new!==true)return fail();
  return {pending:null,capture:null,canStartNew:true,originalRunId:null};
 }
 if(!['unknown','verified_current_read'].includes(String(raw.status))||typeof raw.request_id!=='string'||!uuid.test(raw.request_id)||typeof raw.request_digest!=='string'||!sha.test(raw.request_digest)||!object(raw.original_request))return fail();
 const b=raw.original_request;
 if(!exact(b,bodyKeys)||b.request_id!==raw.request_id||b.agent_id!==scope.agentId||b.agent_version!==scope.version||b.consent!==true
  ||typeof b.run_id!=='string'||! /^[A-Za-z0-9_-]{1,40}$/.test(b.run_id)||typeof b.preview_digest!=='string'||!sha.test(b.preview_digest)
  ||typeof b.expected_last_seq!=='number'||!Number.isSafeInteger(b.expected_last_seq)||b.expected_last_seq<1||b.expected_last_seq>2000
  ||!Array.isArray(b.fields)||!['["input"]','["input","output"]'].includes(JSON.stringify(b.fields))||await digest(b)!==raw.request_digest)return fail();
 const intent={request_id:b.request_id as string,run_id:b.run_id,preview_digest:b.preview_digest};
 if(raw.status==='unknown'){
  if(raw.value!==null||raw.can_start_new!==false)return fail();
  return {pending:intent,capture:null,canStartNew:false,originalRunId:b.run_id};
 }
 if(raw.can_start_new!==true||!object(raw.value)||!object(raw.value.request_binding))return fail();
 const proof=raw.value.request_binding;
 const wire=Object.fromEntries(wireKeys.map(k=>[k,b[k]]));
 if(!exact(proof,proofKeys)||proof.protocol!=='quality-capture-request-binding-v1'||proof.request_id!==b.request_id||proof.request_digest!==await digest(wire)
  ||proof.tenant_id!==op.tenant||proof.subject!=='human:'+op.user||proof.agent_id!==scope.agentId||proof.agent_version!==scope.version||proof.source_run_id!==b.run_id||proof.source_last_seq!==b.expected_last_seq||JSON.stringify(proof.fields)!==JSON.stringify(b.fields))return fail();
 const capture=builderQualityCapture(raw.value,{...scope,runId:b.run_id},intent);
 return {pending:null,capture,canStartNew:true,originalRunId:b.run_id};
}
