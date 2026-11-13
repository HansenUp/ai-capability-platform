/** Resource-only navigation; query hints never carry authority or execution input. */
export interface DraftResource {agent_id:string;version:string;status?:string}
export function draftResource(value:unknown):DraftResource|null {
 if(!value||typeof value!=='object'||Array.isArray(value))return null;
 const row=value as Record<string,unknown>;
 if(typeof row.agent_id!=='string'||!row.agent_id||row.agent_id.length>64||typeof row.version!=='string'||!row.version||row.version.length>32||/[\x00-\x1f\x7f]/.test(row.agent_id+row.version))return null;
 return {agent_id:row.agent_id,version:row.version,...(typeof row.status==='string'?{status:row.status}:{})};
}
export function draftRoute(path:'/manage/draft-debug'|'/manage/releases'|'/manage/builder',value:unknown){const row=draftResource(value);return row?{path,query:{agent:row.agent_id,version:row.version}}:null;}
export function draftExitReady(state:{ready:boolean;ledgerReady:boolean;busy:boolean;pending:boolean;uncertain:boolean;otherLock:boolean;digest:string;selected:unknown;attempt:{source_agent:string;source_version:string;snapshot_digest:string;acknowledged:boolean}|null}):boolean {
 const row=draftResource(state.selected);
 if(!row||row.status!=='draft'||!state.ready||!state.ledgerReady||state.busy||state.pending||state.uncertain||state.otherLock||!/^[a-f0-9]{64}$/.test(state.digest))return false;
 return !state.attempt||(state.attempt.acknowledged&&state.attempt.source_agent===row.agent_id&&state.attempt.source_version===row.version&&state.attempt.snapshot_digest===state.digest);
}
