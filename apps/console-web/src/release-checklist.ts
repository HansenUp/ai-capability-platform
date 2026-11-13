import {modelPinError} from './model-version-config';
export interface StructureResult {agent_id:string;version:string;configuration_valid:boolean;config_digest:string;validation_scope:'local_structural_subset';runtime_validation:'not_checked';issues:{code:string;severity:string;message:string}[]}
export interface ReleaseCheck {id:string;label:string;state:'unread'|'subset'|'blocked'|'recheck'|'unsupported';status:string;detail:string}
export function structureResult(value:unknown,agent:string,version:string):StructureResult {
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('结构检查响应不可核验，未取得通过资格。');
 const v=value as StructureResult;
 if(v.agent_id!==agent||v.version!==version||typeof v.configuration_valid!=='boolean'||! /^[a-f0-9]{64}$/.test(v.config_digest)||v.validation_scope!=='local_structural_subset'||v.runtime_validation!=='not_checked'||!Array.isArray(v.issues)||v.issues.length>100||v.issues.some(i=>!i||typeof i.code!=='string'||!['error','warning'].includes(i.severity)||typeof i.message!=='string')||v.configuration_valid===v.issues.some(i=>i.severity==='error'))throw new Error('结构检查范围或版本不匹配，未取得通过资格。');
 return v;
}
export function releaseChecklist(config:Record<string,unknown>,structure:StructureResult|null,evaluation:{status:string;source:string;eval_run_ref:string|null;policy:{mode:string}}|null,reference:string):ReleaseCheck[] {
 const structuralState=structure?(structure.configuration_valid?'subset':'blocked'):'unread';
 const structuralStatus=structure?(structure.configuration_valid?'本地结构子集通过':'结构检查阻断'):'尚未读取';
 const result:ReleaseCheck[]=[{id:'configuration',label:'保存版本配置结构',state:structuralState,status:structuralStatus,detail:'来自当前版本只读结构检查；不执行模型，不授予发布资格。'}];
 for(const [id,label] of [['output_schema','输出Schema与执行约束'],['context_metering','上下文预算与并发']] as const)result.push({id,label,state:structuralState,status:structuralStatus,detail:'由同一次服务端执行约束总体验证覆盖；子集有效不证明真实模型或下一次执行。'});
 const pinError=modelPinError(config.model_versions),hasPins=config.model_versions!==undefined&&config.model_versions!==null&&typeof config.model_versions==='object'&&Object.keys(config.model_versions as object).length>0;
 result.push({id:'model_pin',label:'模型版本锁定',state:pinError?'blocked':'recheck',status:pinError?'本地pin形状待修正':hasPins?'本地pin形状可读 · 发布重验':'未配置pin · 发布重验',detail:pinError||'手填快照不是厂商证明；发布与运行仍需新鲜原子模型协议核验，模型自由适配器由服务端判定。'});
 result.push({id:'resources',label:'Skill与资源版本授权',state:'recheck',status:'发布与执行时重验',detail:'结构检查不核验当前主体授权、内容摘要或撤权；挂载字段存在不代表已获准。'});
 result.push({id:'redlines',label:'红线与工具裁决',state:'recheck',status:'执行时强制裁决',detail:'沿用冻结配置与工具闸口；不代表语义红线质量已通过。'});
 result.push({id:'semantic',label:'真实模型语义安全规则',state:'unsupported',status:'未接真实语义规则',detail:'本地精确文本回归不替代真实模型、通用规范或红线评分。'});
 const matched=!!evaluation&&(evaluation.eval_run_ref??'')===reference.trim();
 const qualified=matched&&evaluation?.status==='passed'&&evaluation.source==='runtime-quality-v1'&&evaluation.policy.mode==='formal'&&reference.trim().startsWith('quality:');
 result.push({id:'regression',label:'当前引用回归证据',state:!evaluation?'unread':qualified?'subset':matched&&evaluation.status!=='passed'?'blocked':'recheck',status:!evaluation?'尚未核验引用':qualified?'当前策略只读重算通过':!matched?'引用不匹配 · 资格未知':evaluation.source==='development_flag'||evaluation.policy.mode==='flag'?'开发标记 · 非真实评测':evaluation.status==='passed'?'来源结果可读 · 发布重验':'当前证据不可通过',detail:'仅绑定当前已保存版本与引用；刷新、版本或引用改变立即失效，最终发布仍由服务端重新裁决。'});
 return result;
}
