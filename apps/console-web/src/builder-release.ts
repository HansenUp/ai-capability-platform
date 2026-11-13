import type {Operator} from './console-client';
import {builderRegressionRecovery} from './builder-regression';
type Scope={sessionId:string;agentId:string;version:string;operator:Operator};
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function object(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
function binding(value:unknown,scope:Scope){if(!object(value)||value.agent_id!==scope.agentId||value.agent_version!==scope.version||value.tenant_id!==scope.operator.tenant||value.owner!=='human:'+scope.operator.user)throw new Error('质量引用不属于当前会话目标或用户。');}
export function currentRegressionReference(raw:unknown,scope:Scope):string|null{
 if(!object(raw)||raw.protocol!=='builder-quality-state-v1'||raw.session_id!==scope.sessionId||raw.tenant_id!==scope.operator.tenant||raw.user_id!==scope.operator.user||raw.bookmark_is_receipt!==false||raw.authorizes_publication!==false||!object(raw.references)||!object(raw.references.regression))throw new Error('当前会话质量书签不可核验。');
 const ref=raw.references.regression;
 // Prefer the current original-request read over a missing historical bookmark.
 // It remains a hint: report/current config/permission checks still happen later.
 const recovery=builderRegressionRecovery(raw.regression_request,scope.operator,scope.sessionId,{agentId:scope.agentId,version:scope.version});
 if(recovery?.pending)return null;
 const recovered=recovery?.receipt;
 let recoveredId:string|null=null;
 if(recovered!==undefined&&recovered!==null){
  if(!object(recovered)||typeof recovered.regression_id!=='string'||!uuid.test(recovered.regression_id))throw new Error('原回归引用不可核验。');
  if(recovered.status!=='COMPLETED')return null;
  binding(recovered.binding,scope);recoveredId=recovered.regression_id;
 }
 if(['no_bookmark','unavailable'].includes(String(ref.status))&&ref.value===null){
  if(recoveredId&&ref.reference_id!==null&&ref.reference_id!==undefined&&ref.reference_id!==recoveredId)throw new Error('书签与原回归请求存在冲突，请重新只读核对。');
  return recoveredId;
 }
 if(ref.status!=='verified_current_read'||typeof ref.reference_id!=='string'||!uuid.test(ref.reference_id)||!object(ref.value)||ref.value.regression_id!==ref.reference_id)throw new Error('当前回归引用不可核验。');
 binding(ref.value.binding,scope);
 if(recoveredId&&ref.reference_id!==recoveredId)throw new Error('书签与原回归请求存在冲突，请重新只读核对。');
 if(recoveredId&&object(recovered)&&object(recovered.binding)&&object(ref.value.binding)){
  for(const key of ['config_digest','dataset_id','dataset_revision','dataset_digest','snapshot_digest'])if(ref.value.binding[key]!==recovered.binding[key])throw new Error('书签与原回归绑定存在冲突，请重新只读核对。');
 }
 return ref.reference_id;
}
export function releaseReferenceHint(raw:unknown,id:string,scope:Scope):string{
 if(!uuid.test(id)||!object(raw)||raw.source!=='runtime-quality-v1'||raw.regression_id!==id||raw.report_id!=='quality:'+id)throw new Error('当前质量报告引用不可核验。');
 binding(raw.binding,scope);
 // This is deliberately a reference only. The shared lifecycle view and server
 // recheck quality, config revision and publication eligibility themselves.
 return 'quality:'+id;
}
