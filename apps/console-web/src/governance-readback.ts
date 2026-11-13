/** Current-state observation is not causal proof of an earlier write. */
export interface GovernanceIntent {kind:'tenant'|'group'|'delete-group'|'admins';target:string;body:Record<string,unknown>;scope:string}
const list=(v:unknown)=>Array.isArray(v)&&v.every(x=>typeof x==='string'||Number.isSafeInteger(x))?JSON.stringify([...new Set(v)].sort()):null;
export function governanceObserved(intent:GovernanceIntent,value:unknown):boolean {
 if(!value||typeof value!=='object'||Array.isArray(value))return false;
 const row=value as Record<string,unknown>;
 if(intent.kind==='tenant')return row.tenant_id===intent.target&&['display_name','description','max_agents'].every(k=>row[k]===intent.body[k]);
 if(intent.kind==='admins')return row.agent_id===intent.target&&list(row.users)!==null&&list(row.users)===list(intent.body.users);
 if(intent.kind==='group')return row.key===intent.target&&row.display_name===intent.body.display_name&&row.description===intent.body.description&&list(row.member_ids)!==null&&list(row.member_ids)===list(intent.body.member_ids);
 // A missing directory item cannot prove that an uncertain deletion committed.
 return false;
}
export function safeAuditCell(value:string):string {const safe=(/^[\s]*[=+@\-]/.test(value)||/^[\t\r\n]/.test(value))?"'"+value:value;return '"'+safe.replace(/"/g,'""')+'"';}
