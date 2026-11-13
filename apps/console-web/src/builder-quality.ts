import {qualityRunSource,type QualityRunSource} from './quality-flow';
import {parseQualityPreview,parseQualityCapture,type QualityPreview,type QualityCapture} from './quality-chain';
import type {Operator} from './console-client';
export type BuilderQualityScope={agentId:string;version:string;runId:string};
export type BuilderCaptureIntent={request_id:string;run_id:string;preview_digest:string};
export function builderQualitySource(raw:unknown,scope:BuilderQualityScope):QualityRunSource{
 const source=qualityRunSource(raw,scope.runId);if(source.agent_id!==scope.agentId||source.agent_version!==scope.version||source.last_seq>2000)throw new Error('质量来源与当前会话或本次捕获预算不匹配。');return source;
}
export function builderQualityPreview(raw:unknown,source:QualityRunSource,fields:string[]):QualityPreview{
 const preview=parseQualityPreview(raw);if(preview.run_id!==source.run_id||preview.source_last_seq!==source.last_seq||JSON.stringify([...preview.fields].sort())!==JSON.stringify([...fields].sort()))throw new Error('脱敏预览与本次来源或字段选择不一致。');return preview;
}
export function builderQualityCapture(raw:unknown,scope:BuilderQualityScope,intent:BuilderCaptureIntent):QualityCapture{
 const capture=parseQualityCapture(raw);if(capture.agent_id!==scope.agentId||capture.source_run_id!==scope.runId||capture.source_run_id!==intent.run_id||capture.preview_digest!==intent.preview_digest||!/^[a-f0-9-]{36}$/.test(capture.capture_id))throw new Error('固化回执与本次冻结确认不一致，请只读核对原请求。');return capture;
}
export function builderCaptureIntent(raw:unknown,runId:string):BuilderCaptureIntent|null{
 if(!raw||typeof raw!=='object'||Array.isArray(raw))return null;const value=raw as Record<string,unknown>;
 if(typeof value.request_id!=='string'||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value.request_id)||value.run_id!==runId||typeof value.preview_digest!=='string'||!/^[a-f0-9]{64}$/.test(value.preview_digest))return null;
 return {request_id:value.request_id,run_id:runId,preview_digest:value.preview_digest};
}
export function builderQualityStateCapture(raw:unknown,op:Operator,sessionId:string,scope:BuilderQualityScope):{intent:BuilderCaptureIntent;capture:QualityCapture}|null{
 if(!raw||typeof raw!=='object'||Array.isArray(raw))throw new Error('质量书签读取不可核验。');const value=raw as Record<string,unknown>;
 if(value.protocol!=='builder-quality-state-v1'||value.session_id!==sessionId||value.tenant_id!==op.tenant||value.user_id!==op.user||value.bookmark_is_receipt!==false||!value.references||typeof value.references!=='object'||Array.isArray(value.references))throw new Error('质量书签不属于当前身份或会话。');
 const reference=(value.references as Record<string,unknown>).capture;
 if(!reference||typeof reference!=='object'||Array.isArray(reference))throw new Error('质量书签缺少当前读取状态。');const item=reference as Record<string,unknown>;
 if(!['verified_current_read','no_bookmark','unavailable'].includes(String(item.status)))throw new Error('质量书签状态不可核验。');
 if(item.status!=='verified_current_read'){if(item.value!==null)throw new Error('未授权书签不能携带用例正文。');return null;}
 const capture=parseQualityCapture(item.value);if(capture.source_run_id!==scope.runId)return null;
 const intent=builderCaptureIntent({request_id:item.reference_id,run_id:capture.source_run_id,preview_digest:capture.preview_digest},scope.runId);if(!intent)throw new Error('实际固化回执缺少原请求绑定。');
 return {intent,capture:builderQualityCapture(item.value,scope,intent)};
}
