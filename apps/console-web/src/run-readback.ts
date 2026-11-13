/** Read-back can end a UI wait only for the original, authoritative object. */
export interface ScheduleReceipt {schedule_id:string;agent_id:string;agent_version:string;due_at:string;fingerprint:string;status:string;acknowledged:boolean;run_id:string|null;automatic_execution:boolean}
export interface ScheduleWait {id:string;action:'register'|'execute'|'observe'|'acknowledge'|'cancel'|'reauthorize';agent_id:string;agent_version:string;due_at:string;fingerprint?:string}
export function matchesScheduleScope(wait:ScheduleWait,row:ScheduleReceipt):boolean {
 return ['PREPARED','EXECUTING','UNKNOWN','COMMITTED','OBSERVED','CANCELLED'].includes(row.status)&&typeof row.fingerprint==='string'&&/^[a-f0-9]{64}$/.test(row.fingerprint)&&row.schedule_id===wait.id&&row.agent_id===wait.agent_id&&row.agent_version===wait.agent_version&&Date.parse(row.due_at)===Date.parse(wait.due_at)&&(!wait.fingerprint||row.fingerprint===wait.fingerprint);
}
export function canCloseScheduleWait(wait:ScheduleWait,row:ScheduleReceipt):boolean {
 if(!matchesScheduleScope(wait,row)||!['PREPARED','EXECUTING','UNKNOWN','COMMITTED','OBSERVED','CANCELLED'].includes(row.status))return false;
 if(wait.action==='execute')return row.status!=='PREPARED'&&['EXECUTING','UNKNOWN','COMMITTED','OBSERVED','CANCELLED'].includes(row.status);
 if(wait.action==='cancel')return row.status==='CANCELLED'&&row.acknowledged===true;
 if(wait.action==='acknowledge')return row.acknowledged===true;
 if(wait.action==='reauthorize')return row.status==='PREPARED'&&row.automatic_execution===true;
 return true;
}
export function canCloseRestoreWait(wait:{run_id:string},diagnostic:{run_id:string;state:string}|null):boolean {
 return !!diagnostic&&diagnostic.run_id===wait.run_id&&['completed','failed','canceled'].includes(diagnostic.state);
}
