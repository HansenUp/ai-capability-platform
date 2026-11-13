/** Strict projections for the approval surface; no inferred impact or usage. */
export interface VisibleEvent {seq:number;type:string;payload:Record<string,unknown>}
export interface ExpiryPending {run_id:string;last_seq:number;scope_id:string;subject:string;calls:{call_id:string;params_hash:string}[]}
export function visibleUsage(events:VisibleEvent[],lastSeq:number):number|null {
 if(!events.length||events.at(-1)?.seq!==lastSeq||events.some((event,index)=>event.seq!==index+1))return null;
 const responses=events.filter(event=>event.type==='model.response');if(!responses.length)return null;
 let total=0;
 for(const event of responses){const usage=event.payload.usage;if(!usage||typeof usage!=='object'||Array.isArray(usage))return null;const value=usage as Record<string,unknown>;
  for(const key of ['input_tokens','output_tokens']){const count=value[key];if(!Number.isSafeInteger(count)||Number(count)<0)return null;total+=Number(count);if(!Number.isSafeInteger(total))return null;}}
 return total;
}
export interface ApprovalHistoryRow {run_id:string;call_id:string;outcome:string;at:string}
export function approvalHistoryPage(value:unknown,previousCursor:string|null=null):{items:ApprovalHistoryRow[];next_cursor:string|null}{
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('审批历史响应无效');const row=value as Record<string,unknown>;
 if(!Array.isArray(row.items)||row.items.length>20||(row.next_cursor!==null&&(typeof row.next_cursor!=='string'||!row.next_cursor||row.next_cursor.length>512||row.next_cursor===previousCursor)))throw new Error('审批历史分页无效');
 const items=row.items.map((item:unknown)=>{if(!item||typeof item!=='object'||Array.isArray(item))throw new Error('审批历史条目无效');const r=item as Record<string,unknown>;
  if(['run_id','call_id','outcome','at'].some(key=>typeof r[key]!=='string'||!r[key]||String(r[key]).length>128)||!Number.isFinite(Date.parse(String(r.at))))throw new Error('审批历史字段无效');
  return {run_id:r.run_id,call_id:r.call_id,outcome:r.outcome,at:r.at} as ApprovalHistoryRow;});return {items,next_cursor:row.next_cursor as string|null};
}
export function expiryObserved(pending:ExpiryPending|null,run:{run_id:string;state:string;last_seq:number}|null,events:VisibleEvent[],scope:string|undefined):boolean {
 if(!pending||!run||scope!==pending.scope_id||run.run_id!==pending.run_id||run.state!=='failed'||run.last_seq<=pending.last_seq||events.at(-1)?.seq!==run.last_seq||events.some((event,index)=>event.seq!==index+1))return false;
 const later=events.filter(event=>event.seq>pending.last_seq);
 return pending.calls.length>0&&later.some(event=>event.type==='run.error'&&event.payload.code==='APPROVAL_WAIT_EXPIRED'&&event.payload.actor===pending.subject)&&pending.calls.every(call=>later.some(event=>event.type==='tool.rejected'&&event.payload.call_id===call.call_id&&event.payload.params_hash===call.params_hash&&event.payload.reason==='APPROVAL_WAIT_EXPIRED'&&event.payload.approver===pending.subject));
}
