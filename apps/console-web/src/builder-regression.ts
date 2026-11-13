import type {Operator} from './console-client';
import {parseQualityDataset,parseQualityCompatibility,assertQualityCompatibilityScope,parseQualityRegression,parseQualityReport,assertQualityReportScope,type QualityDataset,type QualityCompatibility,type QualityRegression,type QualityReport} from './quality-chain';
export type BuilderRegressionScope={agentId:string;version:string};
const uuid=(value:string)=>/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value);
export function builderDataset(raw:unknown,op:Operator,scope:BuilderRegressionScope,expectedId?:string,expectedCapture?:string):QualityDataset{
 const row=parseQualityDataset(raw);if(!uuid(row.dataset_id)||row.capture_ids.some(id=>!uuid(id))||row.agent_id!==scope.agentId||row.owner!=='human:'+op.user||(expectedId!==undefined&&row.dataset_id!==expectedId)||(expectedCapture!==undefined&&!row.capture_ids.includes(expectedCapture)))throw new Error('数据集与当前用户、Agent或原请求不一致。');return row;
}
export function builderCompatibility(raw:unknown,dataset:QualityDataset,scope:BuilderRegressionScope):QualityCompatibility{
 const row=parseQualityCompatibility(raw);assertQualityCompatibilityScope(row,{agent_id:scope.agentId,agent_version:scope.version,config_digest:row.config_digest,dataset});return row;
}
export function builderRegression(raw:unknown,op:Operator,scope:BuilderRegressionScope,dataset:QualityDataset,expectedDigest?:string,expectedId?:string):QualityRegression{
 const row=parseQualityRegression(raw),b=row.binding;if(!['EXECUTING','UNKNOWN','CANCEL_REQUESTED','COMPLETED','CANCELLED','STOPPED_PARTIAL','REJECTED_NO_EFFECT'].includes(row.status))throw new Error('未知回归状态，保持读取原任务，不采用其报告。');
 if(!uuid(row.regression_id)||(expectedId!==undefined&&row.regression_id!==expectedId)||b.tenant_id!==op.tenant||b.owner!=='human:'+op.user||b.agent_id!==scope.agentId||b.agent_version!==scope.version||dataset.state!=='frozen'||b.dataset_id!==dataset.dataset_id||b.dataset_revision!==dataset.revision||b.dataset_digest!==dataset.dataset_digest||typeof b.config_digest!=='string'||!/^[a-f0-9]{64}$/.test(b.config_digest)||(expectedDigest!==undefined&&b.config_digest!==expectedDigest))throw new Error('回归与当前用户、目标版本或冻结数据集不一致。');return row;
}
export function builderReport(raw:unknown,op:Operator,scope:BuilderRegressionScope,dataset:QualityDataset,regression:QualityRegression):QualityReport{
 const row=parseQualityReport(raw);if(!/^quality:[a-f0-9-]{36}$/.test(row.report_id)||row.binding.tenant_id!==op.tenant||row.binding.owner!=='human:'+op.user)throw new Error('质量报告标识或当前用户绑定不可核验。');assertQualityReportScope(row,{regression_id:regression.regression_id,agent_id:scope.agentId,agent_version:scope.version,config_digest:String(regression.binding.config_digest),dataset});return row;
}
export function builderQualityReference(raw:unknown,op:Operator,sessionId:string,kind:'dataset'|'regression'):unknown|null{
 if(!raw||typeof raw!=='object'||Array.isArray(raw))throw new Error('评测上下文不可核验。');const state=raw as Record<string,unknown>;
 if(state.protocol!=='builder-quality-state-v1'||state.session_id!==sessionId||state.tenant_id!==op.tenant||state.user_id!==op.user||state.bookmark_is_receipt!==false||!state.references||typeof state.references!=='object'||Array.isArray(state.references))throw new Error('评测上下文不属于当前身份或会话。');
 const rawReference=(state.references as Record<string,unknown>)[kind];if(!rawReference||typeof rawReference!=='object'||Array.isArray(rawReference))throw new Error('评测上下文读取状态缺失。');const ref=rawReference as Record<string,unknown>;
 if(!['verified_current_read','no_bookmark','unavailable'].includes(String(ref.status)))throw new Error('评测上下文状态不可核验。');
 if(ref.status!=='verified_current_read'){if(ref.value!==null)throw new Error('未授权评测书签不能携带正文。');return null;}
 if(!ref.value||typeof ref.value!=='object'||Array.isArray(ref.value)||typeof ref.reference_id!=='string'||!uuid(ref.reference_id)||(ref.value as Record<string,unknown>)[kind==='dataset'?'dataset_id':'regression_id']!==ref.reference_id)throw new Error('服务端书签与实际回执标识不一致。');return ref.value;
}
export type BuilderQualityPending={kind:'create'|'freeze'|'regression'|'cancel';request_id:string;dataset_id:string|null;config_digest:string|null;regression_id:string|null;capture_id:string|null};
export function builderQualityPending(raw:unknown):BuilderQualityPending|null{
 if(!raw||typeof raw!=='object'||Array.isArray(raw))return null;const r=raw as Record<string,unknown>;
 if(!['create','freeze','regression','cancel'].includes(String(r.kind))||typeof r.request_id!=='string'||!uuid(r.request_id))return null;
 for(const field of ['dataset_id','regression_id','capture_id'])if(r[field]!==null&&(typeof r[field]!=='string'||!uuid(r[field] as string)))return null;
 if(r.config_digest!==null&&(typeof r.config_digest!=='string'||!/^[a-f0-9]{64}$/.test(r.config_digest)))return null;
 if(r.kind==='create'&&!r.capture_id||r.kind!=='create'&&!r.dataset_id||r.kind==='regression'&&!r.config_digest||r.kind==='cancel'&&(!r.regression_id||!r.config_digest))return null;
 return {kind:r.kind as BuilderQualityPending['kind'],request_id:r.request_id,dataset_id:r.dataset_id as string|null,config_digest:r.config_digest as string|null,regression_id:r.regression_id as string|null,capture_id:r.capture_id as string|null};
}

export function builderRegressionRecovery(raw:unknown,op:Operator,sessionId:string,scope:BuilderRegressionScope):{pending:BuilderQualityPending|null;receipt:unknown|null}|null{
 if(raw===undefined)return null; // Legacy state envelopes have no pre-dispatch reference.
 if(!raw||typeof raw!=='object'||Array.isArray(raw))throw new Error('原回归请求引用不可核验。');
 const r=raw as Record<string,unknown>;
 if(r.protocol!=='builder-regression-recovery-v1'||r.session_id!==sessionId||r.tenant_id!==op.tenant||r.user_id!==op.user||r.agent_id!==scope.agentId||r.agent_version!==scope.version||r.no_effect!==false||r.authorizes_publication!==false)throw new Error('原回归请求不属于当前身份、会话或目标版本。');
 if(r.status==='no_request'){
  if(r.request_id!==null||r.request_digest!==null||r.original_request!==null||r.value!==null||r.can_start_new!==true)throw new Error('原请求空状态不可核验。');
  return {pending:null,receipt:null};
 }
 if(!['unknown','verified_current_read'].includes(String(r.status))||typeof r.request_id!=='string'||!uuid(r.request_id)||typeof r.request_digest!=='string'||!/^[a-f0-9]{64}$/.test(r.request_digest)||!r.original_request||typeof r.original_request!=='object'||Array.isArray(r.original_request))throw new Error('原回归请求缺少可信绑定。');
 const b=r.original_request as Record<string,unknown>;
 if(Object.keys(b).sort().join(',')!=='agent_id,agent_version,consent,dataset_id,expected_config_digest,request_id'||b.request_id!==r.request_id||b.agent_id!==scope.agentId||b.agent_version!==scope.version||b.consent!==true)throw new Error('原回归请求绑定已变化。');
 const pending=builderQualityPending({kind:'regression',request_id:b.request_id,dataset_id:b.dataset_id,config_digest:b.expected_config_digest,regression_id:null,capture_id:null});
 if(!pending)throw new Error('原回归请求标识无效。');
 if(r.status==='unknown'){
  if(r.value!==null||r.can_start_new!==false)throw new Error('未知请求不能授予新执行资格。');
  return {pending,receipt:null};
 }
 if(typeof r.can_start_new!=='boolean'||!r.value||typeof r.value!=='object'||Array.isArray(r.value))throw new Error('原回归回执不可核验。');
 const receipt=parseQualityRegression(r.value),binding=receipt.binding;
 const terminal=['COMPLETED','CANCELLED','STOPPED_PARTIAL','REJECTED_NO_EFFECT'].includes(receipt.status);
 if(!terminal&&!['EXECUTING','UNKNOWN','CANCEL_REQUESTED'].includes(receipt.status)||r.can_start_new!==terminal)throw new Error('原回归状态不能授予新的执行资格。');
 if(!uuid(receipt.regression_id)||binding.tenant_id!==op.tenant||binding.owner!=='human:'+op.user||binding.agent_id!==scope.agentId||binding.agent_version!==scope.version||binding.dataset_id!==pending.dataset_id||binding.config_digest!==pending.config_digest)throw new Error('原请求与实际回归回执不一致。');
 return {pending:null,receipt:r.value};
}
