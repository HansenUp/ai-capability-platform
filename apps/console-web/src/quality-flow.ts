/** Route values are hints only. Authorization and immutable digests come from reads. */
export interface QualityHints {run:string;agent:string;version:string;last_seq:string}
const bounded=(value:unknown,max:number)=>typeof value==='string'&&value.trim().length<=max&&!/[\u0000-\u001f\u007f]/.test(value)?value.trim():'';
export function qualityHints(query:Record<string,unknown>):QualityHints {
 const seq=bounded(query.last_seq,16);
 return {run:bounded(query.run,40),agent:bounded(query.agent,64),version:bounded(query.version,32),last_seq:/^[1-9][0-9]*$/.test(seq)&&Number.isSafeInteger(Number(seq))?String(Number(seq)):''};
}
export interface QualityRunSource {run_id:string;agent_id:string;agent_version:string;last_seq:number;state:'completed'}
export function qualityRunSource(value:unknown,run:string):QualityRunSource {
 const row=value as QualityRunSource|null;
 if(!row||typeof row!=='object'||Array.isArray(row)||row.run_id!==run||!bounded(row.agent_id,64)||bounded(row.agent_id,64)!==row.agent_id||!bounded(row.agent_version,32)||bounded(row.agent_version,32)!==row.agent_version||row.state!=='completed'||!Number.isSafeInteger(row.last_seq)||row.last_seq<1)throw new Error('来源Run须为当前可读的已完成任务，且具备完整末事件序号。');
 return {run_id:row.run_id,agent_id:row.agent_id,agent_version:row.agent_version,last_seq:row.last_seq,state:'completed'};
}
export interface QualityCandidateContext {agent_id:string;agent_version:string;status:string;config_digest:string;snapshot_digest:string;rollout_percent:number}
export function qualityCandidateContext(value:unknown,agent:string,version:string):QualityCandidateContext {
 const row=value as QualityCandidateContext|null;
 if(!bounded(agent,64)||!bounded(version,32)||!row||typeof row!=='object'||Array.isArray(row)||row.agent_id!==agent||row.agent_version!==version||!['draft','published','retired'].includes(row.status)||typeof row.config_digest!=='string'||!/^[a-f0-9]{64}$/.test(row.config_digest)||typeof row.snapshot_digest!=='string'||!/^[a-f0-9]{64}$/.test(row.snapshot_digest)||!Number.isSafeInteger(row.rollout_percent)||row.rollout_percent<0||row.rollout_percent>100)throw new Error('候选版本信息范围或指纹不可核验，请重新读取当前版本。');
 return {agent_id:row.agent_id,agent_version:row.agent_version,status:row.status,config_digest:row.config_digest,snapshot_digest:row.snapshot_digest,rollout_percent:row.rollout_percent};
}
export function qualityReleaseHref(agent:string,version:string,reference:string):string {
 if(!bounded(agent,64)||!bounded(version,32)||!/^quality:[a-f0-9-]{36}$/.test(reference))throw new Error('发布导航缺少当前版本的有效质量引用。');
 return '/manage/releases?'+new URLSearchParams({agent,version,quality_ref:reference});
}
