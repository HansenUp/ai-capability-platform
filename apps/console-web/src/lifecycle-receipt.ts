/** Read-back verifies only the current intended state; it never proves exactly-once execution. */
export interface MutationIntent {method:string;path:string;body?:unknown;description:string}
export interface VersionReceipt {agent_id:string;version:string;status:string;system_prompt:string;model_alias:string;harness:string|null;config:Record<string,unknown>;eval_run_ref:string|null;canary:{percent:number;allowlist:string[]}}
export function canonicalState(value:unknown):string {
 if(Array.isArray(value))return '['+value.map(canonicalState).join(',')+']';
 if(value&&typeof value==='object')return '{'+Object.entries(value).sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>JSON.stringify(k)+':'+canonicalState(v)).join(',')+'}';
 return JSON.stringify(value)??'undefined';
}
export function mutationObserved(intent:MutationIntent,rows:VersionReceipt[],visibility?:Record<string,unknown>):boolean {
 const body=(intent.body??{}) as Record<string,unknown>;
 if(intent.path==='/agents'){
  const row=rows.find(row=>row.agent_id===body.agent_id&&row.version===body.version);
  return !!row&&row.status==='draft'&&['system_prompt','model_alias','harness','config'].every(key=>canonicalState(row[key as keyof VersionReceipt])===canonicalState(body[key]));
 }
 if(intent.path.endsWith('/visibility'))return !!visibility&&['groups','roles','allowlist'].every(key=>canonicalState(visibility[key])===canonicalState(body[key]));
 const match=/^\/agents\/([^/]+)\/versions\/([^/]+)\/(publish|canary|rollback)$/.exec(intent.path);
 if(!match)return false;
 const row=rows.find(row=>row.agent_id===decodeURIComponent(match[1]!)&&row.version===decodeURIComponent(match[2]!));
 if(!row||row.status!=='published')return false;
 if(match[3]==='rollback')return row.canary.percent===100;
 const publish=match[3]==='publish';
 return row.canary.percent===(publish?body.canary_percent:body.percent)&&canonicalState(row.canary.allowlist)===canonicalState(publish?body.canary_allowlist:body.allowlist)&&(!publish&&!Object.hasOwn(body,'eval_run_ref')||row.eval_run_ref===(body.eval_run_ref??null));
}

/** These status codes are rejected before mutation by the Console endpoints.
 * 409 is deliberately excluded: a cross-service CAS conflict may follow a
 * successful Runtime mutation. Transport errors and malformed 2xx remain unknown. */
export function definiteLifecycleRejection(status:number):boolean {return [401,403,404,422].includes(status);}
export function requiresReleaseEvidence(kind:'publish'|'canary'|'rollback',mode:string,currentPercent:number,percent:number,reference:string):boolean {
 return percent>0&&(kind==='publish'||kind==='canary'&&(currentPercent===0||mode==='formal'||reference.startsWith('quality:')));
}
