import {parseDraftAttempt,type DraftEvent} from './draft-debug';
import type {Operator} from './console-client';
export type FailedRunScope={operator:Operator;sessionId:string;agentId:string;version:string};
export type FailedRunNewInput={sessionId:string;agentId:string;version:string;attemptId:string;runId:string;snapshotDigest:string};
export type FailedRunView=FailedRunNewInput&{acknowledged:boolean;hasRecordedOutput:boolean;message:string;canPrepareNewInput:boolean};
const fixedReasons:Record<string,string>={
 RAG_GENERATION_CITATION_INVALID:'生成回答中的引用未通过所选来源校验，本次没有可用的最终回答。',
 RAG_GENERATION_OUTPUT_INVALID:'生成的回答未通过所需校验，本次没有可用的最终回答。',
 RAG_GENERATION_INCOMPLETE:'本次生成未完整结束，不能把已有片段当作可用的最终回答。',
 RAG_GENERATION_FAILED:'本次回答生成失败，未取得可用的最终回答。',
 RAG_GENERATION_INPUT_INVALID:'当前输入或来源未通过本次生成校验，请核对原输入与已保存配置。',
};
/** Uses the original attempt receipt, never model pins, inferred citations or a new execution ledger. */
export function builderFailedRun(raw:unknown,scope:FailedRunScope,events:DraftEvent[]=[],ledgerReady=false,uncertain=false):FailedRunView|null{
 if(raw===null||raw===undefined)return null;const row=parseDraftAttempt(raw);
 if(row.source_agent!==scope.agentId||row.source_version!==scope.version||!scope.sessionId)throw new Error('失败回执与当前会话目标不一致。');
 const result=row.result;if(row.execution_mode!=='local_real'||row.status!=='COMMITTED'||result?.run_state!=='failed'||typeof result.run_id!=='string'||!/^run_[a-f0-9]{20}$/.test(result.run_id)||result.snapshot_digest!==row.snapshot_digest||result.content_available===false)return null;
 // These are already parsed original Debug events; conflicting terminal identity must not unlock a new input.
 const terminal=events.filter(e=>e.type==='debug.completed');
 if(terminal.some(e=>e.payload.run_id!==result.run_id||e.payload.run_state!=='failed'))throw new Error('原Run终态回执不一致，请只读核对原登记。');
 const code=typeof result.run_error_code==='string'?result.run_error_code:'';
 return {sessionId:scope.sessionId,agentId:scope.agentId,version:scope.version,attemptId:row.attempt_id,runId:result.run_id,snapshotDigest:row.snapshot_digest,acknowledged:row.acknowledged,hasRecordedOutput:events.some(e=>e.type==='text.delta'&&(typeof e.payload.text==='string'&&!!e.payload.text||typeof e.payload.delta==='string'&&!!e.payload.delta)),message:fixedReasons[code]??'原Run已失败，当前没有可用的最终回答。具体原因以原Run记录为准，不能由模型配置或来源摘要推断。',canPrepareNewInput:row.acknowledged&&ledgerReady&&!uncertain};
}
