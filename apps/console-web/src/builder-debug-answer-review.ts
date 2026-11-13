import {parseDraftAttempt,type DraftEvent} from './draft-debug';
import type {FailedRunScope,FailedRunNewInput} from './builder-failed-run';
export type AnswerReview=FailedRunNewInput&{acknowledged:boolean;canPrepareNewInput:boolean};
/** Execution completion is not an answer verdict. Only project a currently readable original receipt. */
export function builderDebugAnswerReview(raw:unknown,scope:FailedRunScope,events:DraftEvent[],ledgerReady:boolean,uncertain:boolean):AnswerReview|null{
 if(raw===null||raw===undefined)return null;
 const row=parseDraftAttempt(raw),r=row.result;
 if(row.source_agent!==scope.agentId||row.source_version!==scope.version||!scope.sessionId)throw new Error('调试回答与当前会话目标不一致。');
 if(row.execution_mode!=='local_real'||row.status!=='COMMITTED'||r?.run_state!=='completed'||typeof r.run_id!=='string'||!/^run_[a-f0-9]{20}$/.test(r.run_id)||r.snapshot_digest!==row.snapshot_digest||r.content_available===false)return null;
 if(events.some(e=>e.type==='debug.completed'&&(e.payload.run_id!==r.run_id||e.payload.run_state!=='completed')))throw new Error('原执行终态不一致，请只读核对。');
 if(!events.some(e=>e.type==='text.delta'&&(typeof e.payload.text==='string'&&e.payload.text.length>0||typeof e.payload.delta==='string'&&e.payload.delta.length>0)))return null;
 return {sessionId:scope.sessionId,agentId:scope.agentId,version:scope.version,attemptId:row.attempt_id,runId:r.run_id,snapshotDigest:row.snapshot_digest,acknowledged:row.acknowledged,canPrepareNewInput:row.acknowledged&&ledgerReady&&!uncertain};
}
