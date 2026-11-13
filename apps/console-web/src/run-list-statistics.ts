export interface ListedRun {run_id:string;agent_id:string;agent_version:string;subject:string;state:string;last_seq:number;created_at:string;mode:'async'|'inline'|null;elapsed_ms:number|null}
const states=['submitted','working','auth-required','input-required','completed','failed','canceled'];
export const safeCount=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0;
export function listRuns(value:unknown):ListedRun[]{
 if(!Array.isArray(value)||value.length>20)throw new Error('运行列表窗口无效');
 const ids=new Set<string>();return value.map(row=>{if(!row||typeof row!=='object'||['run_id','agent_id','agent_version','subject','created_at'].some(key=>typeof row[key]!=='string'||!row[key])||!safeCount(row.last_seq)||!states.includes(row.state)||ids.has(row.run_id))throw new Error('运行列表范围或序号无效');ids.add(row.run_id);return {...row,mode:['async','inline'].includes(row.mode)?row.mode:null,elapsed_ms:row.elapsed_scope==='created_to_terminal_including_wait'&&['completed','failed','canceled'].includes(row.state)&&safeCount(row.elapsed_ms)?row.elapsed_ms:null};});
}
export function rowTokens(row:ListedRun,diagnostic:unknown):number|null{
 const d=diagnostic as {run_id?:unknown;last_seq?:unknown;tokens?:unknown;event_scan_complete?:unknown}|null;
 return d?.run_id===row.run_id&&safeCount(d.last_seq)&&d.last_seq===row.last_seq&&d.event_scan_complete===true&&safeCount(d.tokens)?d.tokens:null;
}
export function pageStatistics(rows:ListedRun[]){return {count:rows.length,completed:rows.filter(r=>r.state==='completed').length,failed:rows.filter(r=>r.state==='failed').length,canceled:rows.filter(r=>r.state==='canceled').length,waiting:rows.filter(r=>['auth-required','input-required'].includes(r.state)).length,active:rows.filter(r=>['submitted','working'].includes(r.state)).length,elapsedKnown:rows.filter(r=>r.elapsed_ms!==null).length};}
