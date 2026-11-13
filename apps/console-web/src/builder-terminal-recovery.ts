/** Current-human proof tickets for closing only an original failed/canceled managed Turn. */
export type TerminalOperator={tenant:string;user:string;role:string};
export const TERMINAL_SCOPE_KEYS=['tenant_id','user_id','session_id','turn_id','agent_id','version','run_id','definition_digest','agent_version','planning_policy','planner_manifest_digest','planner_resource_contract_digest','native_protocol','native_template_sha256','native_data_encoding','native_compiler_digest'] as const;
export type TerminalAnchor=Record<typeof TERMINAL_SCOPE_KEYS[number],string>;
export type TerminalTicket={anchor_key:string;received_at:number;basis_digest:string;consumed:boolean};
export const TERMINAL_FRESH_MS=30000;
export function terminalOperatorAllowed(op:TerminalOperator){return ['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(op.role);}
export function sameTerminalOperator(a:TerminalOperator,b:TerminalOperator){return a.tenant===b.tenant&&a.user===b.user&&a.role===b.role;}
function fail():never{throw new Error('未取得当前身份下同一原运行的可信终态依据，请重新只读核对。');}
export function terminalHash(v:unknown):v is string{return typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);}
export function terminalObject(v:unknown):v is Record<string,unknown>{return !!v&&typeof v==='object'&&!Array.isArray(v);}
export function terminalAnchorKey(anchor:TerminalAnchor,op:TerminalOperator){return JSON.stringify([op.tenant,op.user,op.role,...TERMINAL_SCOPE_KEYS.map(k=>anchor[k])]);}
export function validateTerminalAnchor(anchor:TerminalAnchor,op:TerminalOperator):void{
 if(!terminalOperatorAllowed(op)||anchor.tenant_id!==op.tenant||anchor.user_id!==op.user||TERMINAL_SCOPE_KEYS.some(k=>typeof anchor[k]!=='string'||!anchor[k].length||anchor[k].length>128||/[\u0000-\u001f]/.test(anchor[k])))fail();
 if(!/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(anchor.session_id)||!/^[a-f0-9]{32}$/.test(anchor.turn_id)||!/^run_[A-Za-z0-9_-]{1,124}$/.test(anchor.run_id)||anchor.agent_id.startsWith('platform-builder-'))fail();
 for(const key of ['definition_digest','planner_manifest_digest','planner_resource_contract_digest','native_template_sha256','native_compiler_digest'] as const)if(!terminalHash(anchor[key]))fail();
}
export function terminalRecoveryPath(anchor:TerminalAnchor):string{
 if(!/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(anchor.session_id)||!/^[a-f0-9]{32}$/.test(anchor.turn_id))fail();
 return '/builder/sessions/'+encodeURIComponent(anchor.session_id)+'/conversation/'+encodeURIComponent(anchor.turn_id)+'/terminal-recovery';
}
export function terminalScope(value:unknown,anchor:TerminalAnchor,op:TerminalOperator):TerminalAnchor{
 validateTerminalAnchor(anchor,op);if(!terminalObject(value)||Object.keys(value).length!==TERMINAL_SCOPE_KEYS.length||TERMINAL_SCOPE_KEYS.some(k=>value[k]!==anchor[k]))fail();return {...value}as TerminalAnchor;
}
export function terminalTicket(anchor:TerminalAnchor,op:TerminalOperator,basis:string,now:number):TerminalTicket{
 validateTerminalAnchor(anchor,op);if(!terminalHash(basis)||!Number.isSafeInteger(now)||now<0)fail();return {anchor_key:terminalAnchorKey(anchor,op),received_at:now,basis_digest:basis,consumed:false};
}
export function terminalTicketUsable(ticket:TerminalTicket|null,anchor:TerminalAnchor,op:TerminalOperator,now:number):boolean{
 try{validateTerminalAnchor(anchor,op);return !!ticket&&ticket.consumed===false&&Number.isSafeInteger(ticket.received_at)&&ticket.received_at>=0&&Number.isSafeInteger(now)&&now>=ticket.received_at&&now-ticket.received_at<=TERMINAL_FRESH_MS&&terminalHash(ticket.basis_digest)&&ticket.anchor_key===terminalAnchorKey(anchor,op);}catch{return false;}
}
export function consumeTerminalTicket(ticket:TerminalTicket|null,anchor:TerminalAnchor,op:TerminalOperator,current:TerminalOperator,now:number,confirmed:unknown,newToken:unknown){
 if(!sameTerminalOperator(op,current)||confirmed!==true||newToken!==true||!terminalTicketUsable(ticket,anchor,op,now))fail();
 return {ticket:{...ticket!,consumed:true},body:{confirmed:true as const,run_id:anchor.run_id,definition_digest:anchor.definition_digest,basis_digest:ticket!.basis_digest}};
}
export type TerminalProof={protocol:'builder-managed-terminal-recovery-v1';scope:TerminalAnchor;source_basis_digest:string;runtime_terminal_digest:string;basis_digest:string;previous_result_digest:string;runtime_state:'failed'|'canceled';turn_state:'failed'|'cancelled';result:{decision:'unavailable';failure_code:'BUILDER_MANAGED_LOOP_FAILED';reason:string};authorizes_new_run:false;executes_actions:false;inference_physically_stopped:false};
export type TerminalPreview={protocol:'builder-managed-terminal-recovery-preview-v1';status:'verified_current_read'|'unknown'|'already_closed';eligible:boolean;scope:Record<string,string>;turn_state:string;proof:TerminalProof|null;authorizes_new_run:false;executes_actions:false;inference_physically_stopped:false};
export type TerminalResult={protocol:'builder-managed-terminal-recovery-result-v1';status:'reconciled'|'already_closed';scope:Record<string,string>;turn_state:string;proof:TerminalProof|null;changed:boolean;authorizes_new_run:false;executes_actions:false;inference_physically_stopped:false};
const BASIC=['tenant_id','user_id','session_id','turn_id','agent_id','version']as const;
const FLAGS=['authorizes_new_run','executes_actions','inference_physically_stopped']as const;
function exact(value:Record<string,unknown>,keys:readonly string[]){return Object.keys(value).length===keys.length&&keys.every(k=>Object.hasOwn(value,k));}
function safeFlags(value:Record<string,unknown>){if(FLAGS.some(k=>value[k]!==false))fail();}
function basic(value:unknown,anchor:TerminalAnchor,op:TerminalOperator):Record<string,string>{validateTerminalAnchor(anchor,op);if(!terminalObject(value)||!exact(value,BASIC)||BASIC.some(k=>value[k]!==anchor[k]))fail();return {...value}as Record<string,string>;}
function closed(state:unknown){return ['completed','failed','cancelled'].includes(String(state));}
export function parseTerminalProof(value:unknown,anchor:TerminalAnchor,op:TerminalOperator):TerminalProof{
 if(!terminalObject(value)||!exact(value,['protocol','scope','source_basis_digest','runtime_terminal_digest','basis_digest','previous_result_digest','runtime_state','turn_state','result',...FLAGS])||value.protocol!=='builder-managed-terminal-recovery-v1')fail();
 terminalScope(value.scope,anchor,op);safeFlags(value);
 for(const key of ['source_basis_digest','runtime_terminal_digest','basis_digest','previous_result_digest'])if(!terminalHash(value[key]))fail();
 if(!['failed','canceled'].includes(String(value.runtime_state))||value.turn_state!==(value.runtime_state==='failed'?'failed':'cancelled'))fail();
 const result=value.result;if(!terminalObject(result)||!exact(result,['decision','failure_code','reason'])||result.decision!=='unavailable'||result.failure_code!=='BUILDER_MANAGED_LOOP_FAILED'||typeof result.reason!=='string'||result.reason.length>1000)fail();
 return structuredClone(value)as TerminalProof;
}
export function parseTerminalPreview(value:unknown,anchor:TerminalAnchor,op:TerminalOperator):TerminalPreview{
 if(!terminalObject(value)||!exact(value,['protocol','status','eligible','scope','turn_state','proof',...FLAGS])||value.protocol!=='builder-managed-terminal-recovery-preview-v1')fail();
 basic(value.scope,anchor,op);safeFlags(value);
 if(value.status==='verified_current_read'){
  if(value.eligible!==true||!['planning','unknown'].includes(String(value.turn_state)))fail();parseTerminalProof(value.proof,anchor,op);
 }else if(value.status==='unknown'){
  if(value.eligible!==false||value.proof!==null||!['planning','unknown'].includes(String(value.turn_state)))fail();
 }else if(value.status==='already_closed'){
  if(value.eligible!==false||value.proof!==null||!closed(value.turn_state))fail();
 }else fail();
 return structuredClone(value)as TerminalPreview;
}
export function parseTerminalResult(value:unknown,anchor:TerminalAnchor,op:TerminalOperator,expected:TerminalProof|null):TerminalResult{
 if(!terminalObject(value)||!exact(value,['protocol','status','scope','turn_state','proof','changed',...FLAGS])||value.protocol!=='builder-managed-terminal-recovery-result-v1')fail();
 basic(value.scope,anchor,op);safeFlags(value);
 if(value.status==='already_closed'){if(value.changed!==false||value.proof!==null||!closed(value.turn_state))fail();}
 else if(value.status==='reconciled'){
  if(!expected||value.changed!==true)fail();const proof=parseTerminalProof(value.proof,anchor,op);
  const canonical=(v:unknown):string=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':terminalObject(v)?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
  if(canonical(proof)!==canonical(expected)||value.turn_state!==proof.turn_state)fail();
 }else fail();
 return structuredClone(value)as TerminalResult;
}
