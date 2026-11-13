/** Strict view models for the isolated, immutable mock draft execution channel. */
export interface DraftAttempt {protocol:'isolated-draft-debug-v1';attempt_id:string;debug_id:string;source_agent:string;source_version:string;snapshot_digest:string;fingerprint:string;status:'PREPARED'|'EXECUTING'|'COMMITTED'|'FAILED_UNKNOWN'|'CANCELED';revision:number;acknowledged:boolean;execution_mode:'mock_only'|'local_real';formal_run:false;execution_started_at:string|null;result:Record<string,unknown>|null}
export interface DraftEvent {seq:number;type:string;payload:Record<string,unknown>;ts:string}
const record=(value:unknown):Record<string,unknown>=>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('调试响应格式无效');return value as Record<string,unknown>;};
const text=(value:unknown,max:number)=>{if(typeof value!=='string'||!value||value.length>max)throw new Error('调试标识无效');return value;};
export function parseDraftAttempt(value:unknown):DraftAttempt {
 const row=record(value);
 if(row.protocol!=='isolated-draft-debug-v1'||!['mock_only','local_real'].includes(String(row.execution_mode))||row.formal_run!==false||!['PREPARED','EXECUTING','COMMITTED','FAILED_UNKNOWN','CANCELED'].includes(String(row.status))||typeof row.acknowledged!=='boolean'||!Number.isSafeInteger(row.revision)||Number(row.revision)<1)throw new Error('调试执行范围或回执状态无效');
 const id=text(row.attempt_id,36);if(!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(id))throw new Error('调试登记标识无效');
 const debug=text(row.debug_id,40);if(!/^debug_[a-f0-9]+$/.test(debug))throw new Error('调试来源标识无效');
 const digest=text(row.snapshot_digest,64),fingerprint=text(row.fingerprint,64);if(!/^[a-f0-9]{64}$/.test(digest)||!/^[a-f0-9]{64}$/.test(fingerprint))throw new Error('调试快照或指纹无效');
 if(row.execution_started_at!==null&&(typeof row.execution_started_at!=='string'||!Number.isFinite(Date.parse(row.execution_started_at))))throw new Error('调试执行时间无效');
 if(row.result!==null){record(row.result);if((row.result as Record<string,unknown>).external_effect!==false)throw new Error('调试结果的无业务副作用边界无效');}
 if(row.execution_mode==='local_real'&&row.result!==null){const result=record(row.result);if(result.execution_mode!=='local_real'||result.run_id!==undefined&&(typeof result.run_id!=='string'||!/^run_[a-f0-9]{20}$/.test(result.run_id))||result.snapshot_digest!==undefined&&result.snapshot_digest!==digest)throw new Error('真实隔离Run绑定无效');}
 if(row.status==='CANCELED'&&!row.acknowledged)throw new Error('取消回执不完整');
 return {protocol:'isolated-draft-debug-v1',attempt_id:id,debug_id:debug,source_agent:text(row.source_agent,64),source_version:text(row.source_version,32),snapshot_digest:digest,fingerprint,status:row.status as DraftAttempt['status'],revision:Number(row.revision),acknowledged:row.acknowledged,execution_mode:row.execution_mode as DraftAttempt['execution_mode'],formal_run:false,execution_started_at:row.execution_started_at as string|null,result:row.result as Record<string,unknown>|null};
}
export function parseDraftLedger(value:unknown):{active:DraftAttempt|null;other_workbench_active:boolean}{const row=record(value);if(row.protocol!=='isolated-draft-debug-v1'||typeof row.other_workbench_active!=='boolean')throw new Error('调试账本范围无效');return {active:row.active===null?null:parseDraftAttempt(row.active),other_workbench_active:row.other_workbench_active};}
export function draftEvents(value:unknown,attempt:DraftAttempt,previous:DraftEvent[]=[]):DraftEvent[]{
 const body=record(value);if(body.debug_id!==attempt.debug_id||body.snapshot_digest!==attempt.snapshot_digest||!Array.isArray(body.items)||body.items.length>200)throw new Error('调试事件范围无效');
 const merged=new Map(previous.map(e=>[e.seq,e]));let last=0;
 for(const value of body.items){const row=record(value);if(!Number.isSafeInteger(row.seq)||Number(row.seq)<1||Number(row.seq)<=last||typeof row.type!=='string'||!['debug.started','text.delta','model.usage','tool.requested','tool.result','debug.completed','debug.suspended','debug.error'].includes(row.type)||typeof row.ts!=='string'||!Number.isFinite(Date.parse(row.ts)))throw new Error('调试事件序列无效');const event={seq:Number(row.seq),type:row.type,payload:record(row.payload),ts:row.ts};const known=merged.get(event.seq);if(known&&JSON.stringify(known)!==JSON.stringify(event))throw new Error('调试事件冲突');merged.set(event.seq,event);last=event.seq;}
 return [...merged.values()].sort((a,b)=>a.seq-b.seq);
}
export function debugMetrics(attempt:DraftAttempt|null):{tokens:number|null;elapsed:number|null;cost:string}{const result=attempt?.result;const usage=result?.usage as Record<string,unknown>|undefined;const tokens=usage&&Number.isSafeInteger(usage.input_tokens)&&Number(usage.input_tokens)>=0&&Number.isSafeInteger(usage.output_tokens)&&Number(usage.output_tokens)>=0?Number(usage.input_tokens)+Number(usage.output_tokens):null;const elapsed=typeof result?.elapsed_ms==='number'&&Number.isFinite(result.elapsed_ms)&&result.elapsed_ms>=0?result.elapsed_ms:null;return {tokens,elapsed,cost:attempt?.execution_mode==='local_real'?'本地真实隔离执行；费用未知，非真实账单':'不计费的本机Mock；非真实账单'};}

/** Only a completed, explicitly acknowledged actual Run can enter formal capture. */
export function draftQualityHref(attempt:DraftAttempt|null,ready:boolean):string|null {
 if(!ready||!attempt||attempt.execution_mode!=='local_real'||attempt.status!=='COMMITTED'||!attempt.acknowledged||attempt.result?.run_state!=='completed'||attempt.result?.quality_capture_supported===false||typeof attempt.result.run_id!=='string'||!/^run_[a-f0-9]{20}$/.test(attempt.result.run_id))return null;
 return '/manage/evaluations?'+new URLSearchParams({run:attempt.result.run_id,agent:attempt.source_agent,version:attempt.source_version});
}
