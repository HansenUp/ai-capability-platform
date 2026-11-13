import type {RunEvent} from './run-debug';
export interface Inspector {context_metering?:unknown;context_budget?:unknown;run_id:string;last_seq:number;state:string;mode:string;elapsed_ms:number|null;tokens:number|null;cost:null;state_path:string[];checkpoints:{seq:number;type:string;ts:string;restorable:boolean;restore_policy:string}[];event_scan_complete:boolean;lease_epoch:number;fault_drill:{status:string;takeover_evidence:boolean;kill_within_60s_verified:false}}
export function inspectorView(value:unknown,runId:string):Inspector {
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('运行诊断格式无效');const r=value as Inspector;
 if(r.run_id!==runId||!Number.isSafeInteger(r.last_seq)||r.last_seq<0||!Array.isArray(r.state_path)||r.state_path.some(v=>typeof v!=='string')||!Array.isArray(r.checkpoints)||r.checkpoints.length>1000||r.checkpoints.some(c=>!c||!Number.isSafeInteger(c.seq)||c.seq<1||c.seq>r.last_seq||typeof c.restorable!=='boolean'||c.restore_policy!=='latest_log_replay_only')||typeof r.event_scan_complete!=='boolean'||!['async','inline'].includes(r.mode))throw new Error('运行诊断范围或检查点无效');
 return {...r,elapsed_ms:typeof r.elapsed_ms==='number'&&Number.isSafeInteger(r.elapsed_ms)&&r.elapsed_ms>=0?r.elapsed_ms:null,tokens:typeof r.tokens==='number'&&Number.isSafeInteger(r.tokens)&&r.tokens>=0?r.tokens:null,cost:null};
}
export function eventIdempotency(event:RunEvent):string {const p=event.payload;for(const key of ['operation_id','idempotency_key','workbench_attempt_id'])if(typeof p[key]==='string')return p[key] as string;return '未提供';}
export function elapsedLabel(value:number|null|undefined):string {return typeof value==='number'&&Number.isFinite(value)&&value>=0?(value/1000).toFixed(3)+' 秒':'未知';}

// Mirrors ai_contract.run.TRANSITIONS; contract-parity test guards the seven-state topology.
export const runStateNodes = [
 {id:'submitted',x:100,y:150},{id:'working',x:330,y:150},
 {id:'auth-required',x:560,y:45},{id:'input-required',x:560,y:255},
 {id:'completed',x:790,y:150},{id:'failed',x:100,y:365},{id:'canceled',x:790,y:365},
] as const;
export const runStateTransitions: Record<string,readonly string[]> = {
 submitted:['working','canceled','failed'],working:['auth-required','input-required','completed','failed','canceled'],
 'auth-required':['working','failed','canceled'],'input-required':['working','failed','canceled'],completed:[],failed:[],canceled:[],
};
export function stateTopology(path:readonly string[]) {
 const walked = new Set(path.slice(1).map((state,i)=>path[i]+'→'+state));
 return Object.entries(runStateTransitions).flatMap(([from,targets])=>targets.map(to=>{
  const a=runStateNodes.find(n=>n.id===from)!,b=runStateNodes.find(n=>n.id===to)!;
  const dx=b.x-a.x,dy=b.y-a.y,length=Math.hypot(dx,dy),sx=a.x+dx/length*66,sy=a.y+dy/length*23,tx=b.x-dx/length*72,ty=b.y-dy/length*27;
  const bend=from==='working'?18:-18;
  return {from,to,key:from+'→'+to,walked:walked.has(from+'→'+to),d:`M ${sx} ${sy} Q ${(sx+tx)/2-dy/length*bend} ${(sy+ty)/2+dx/length*bend} ${tx} ${ty}`};
 }));
}
