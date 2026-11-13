import type {ManagedProcess} from '../../src/builder-tool-process';
export function managedCancelBinding(scopeKey:string,process:ManagedProcess|null):string|null{
 const run=process?.managed_run,s=process?.scope;if(!run||!s?.session_id||!s.turn_id)return null;
 return JSON.stringify({scopeKey,scope:s,run:{run_id:run.run_id,agent_id:run.agent_id,version:run.version,definition_digest:run.definition_digest}});
}
export function canRecoverManagedCancel(value:ManagedProcess|null,scopeKey:string,original:string|null,freshRead:string|null):boolean{
 const binding=managedCancelBinding(scopeKey,value);return !!binding&&original===binding&&freshRead===binding&&(value?.phase==='running'||value?.phase==='unknown')&&['planning','unknown'].includes(value?.turn_state??'')&&value?.managed_run?.state==='working';
}
