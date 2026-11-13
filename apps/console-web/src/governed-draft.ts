/** Explicit local profiles. Existing capabilities are never silently discarded. */
export type GovernedMode='none'|'generation'|'interactive'|'write';
export const LOCAL_REFERENCE_SCOPE='local-standalone-generation-reference-v1';
const record=(v:unknown):Record<string,unknown>=>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('本地配置格式无效');return v as Record<string,unknown>;};
const hash=(v:unknown)=>{if(typeof v!=='string'||!/^[a-f0-9]{64}$/.test(v))throw new Error('本地模型或来源摘要无效');return v;};
export function governedMode(config:Record<string,unknown>):GovernedMode {const modes=[['local_generation','generation'],['draft_lifecycle','interactive'],['draft_tools','write']] as const;const active=modes.filter(([key])=>key in config);if(active.length>1)throw new Error('本地草稿模式不能组合');return active[0]?.[1]??'none';}
export function applyGovernedMode(config:Record<string,unknown>,mode:GovernedMode,tools:string[],skills:unknown[],mounts:unknown[],modelDigest?:string,qualityReplay=false):Record<string,unknown>{
 const next={...config};
 for(const key of ['local_generation','draft_lifecycle','draft_tools','quality_governed'])delete next[key];
 if(mode==='none')return next;
 if(skills.length||mounts.length||['synthetic_rag','quality_tools','hooks','discovery','summaries','knowledge','retrieval','rag'].some(key=>!!next[key]))throw new Error('请先显式移除检索、Skill、资源及其他辅助策略，再启用此模式。');
 if(mode==='write'){
  if(tools.length!==1||tools[0]!=='ticket.close_batch')throw new Error('请先明确选择唯一的 ticket.close_batch 工具；不会替换现有工具。');
  if(next.user_input)throw new Error('请先显式关闭人工输入配置，再启用合成写工具。');
  next.draft_tools={policy:'local-synthetic-write-v1'};
 }else{
  if(tools.length)throw new Error('请先显式移除现有工具；不会自动清空工具清单。');
  if(mode==='generation'){
   if(next.user_input)throw new Error('请先显式关闭人工输入配置。');
   next.local_generation={policy:'locked-local-chat-v1',model_digest:hash(modelDigest)};
  }else{next.draft_lifecycle={policy:'local-interactive-draft-v1'};next.user_input=true;}
 }
 if(qualityReplay){if(!['interactive','write'].includes(mode))throw new Error('质量重放仅支持显式交互或合成写模式。');next.quality_governed={policy:'local-governed-replay-v1'};}
 return {...next,tools:[...tools]};
}
export interface LocalGenerationEvidence {schema:'quality-local-standalone-generation-v1';execution_schema:'local-standalone-generation-v1';policy:'locked-local-chat-v1';model_digest:string;prompt_sha256:string;answer_sha256:string;input_tokens:number;output_tokens:number;fresh_inference:true;offline:true;billing:'unknown'}
export function localGenerationEvidence(value:unknown):LocalGenerationEvidence {const v=record(value);if(v.schema!=='quality-local-standalone-generation-v1'||v.policy!=='locked-local-chat-v1'||v.execution_schema!=='local-standalone-generation-v1'||v.fresh_inference!==true||v.offline!==true||v.billing!=='unknown'||!Number.isSafeInteger(v.input_tokens)||Number(v.input_tokens)<1||!Number.isSafeInteger(v.output_tokens)||Number(v.output_tokens)<1)throw new Error('真实独立生成证据无效');return {schema:v.schema,execution_schema:'local-standalone-generation-v1',policy:v.policy,model_digest:hash(v.model_digest),prompt_sha256:hash(v.prompt_sha256),answer_sha256:hash(v.answer_sha256),input_tokens:Number(v.input_tokens),output_tokens:Number(v.output_tokens),fresh_inference:true,offline:true,billing:'unknown'};}
export interface LocalGenerationReport {schema:'local-standalone-generation-report-v1';selected_count:number;verified_count:number;passed_count:number;policy_digest:string;cases:{case_id:string;run_id:string|null;verdict:string;local_generation_evidence?:LocalGenerationEvidence}[]}
export function localGenerationReport(value:unknown,policy:Record<string,unknown>,binding:Record<string,unknown>,selected:number,verified:number,passed:number,eligible:boolean):LocalGenerationReport {
 const v=record(value),rules=record(policy.local_generation);if(v.schema!=='local-standalone-generation-report-v1'||policy.scope!==LOCAL_REFERENCE_SCOPE||policy.require_all_local_generation_cases_passed!==true||rules.policy!=='locked-local-chat-v1'||rules.comparison!=='exact-final-text-and-bound-fresh-inference'||rules.unknown!=='reject'||rules.semantic_claim!=='reference-consistency-only-not-factual-correctness'||v.selected_count!==selected||v.verified_count!==verified||v.passed_count!==passed||hash(v.policy_digest)!==binding.policy_digest||!Array.isArray(v.cases)||v.cases.length!==selected)throw new Error('独立生成报告绑定或分母无效');
 const digest=hash(rules.model_digest),seen=new Set<string>();const cases=v.cases.map(raw=>{const item=record(raw);if(typeof item.case_id!=='string'||seen.has(item.case_id)||(item.run_id!==null&&(typeof item.run_id!=='string'||!/^run_[a-f0-9]{20}$/.test(item.run_id)))||!['passed','not_passed','not_verifiable'].includes(String(item.verdict)))throw new Error('独立生成用例证据无效');seen.add(item.case_id);const evidence=item.local_generation_evidence===undefined?undefined:localGenerationEvidence(item.local_generation_evidence);if(evidence&&evidence.model_digest!==digest)throw new Error('生成用例模型不匹配');if(eligible&&(item.verdict!=='passed'||!evidence||item.run_id===null))throw new Error('未知生成用例不能发布');return {case_id:item.case_id,run_id:item.run_id,verdict:String(item.verdict),...(evidence?{local_generation_evidence:evidence}:{})};});if(eligible&&(selected<1||verified!==selected||passed!==selected))throw new Error('生成回归必须逐条通过');return {schema:v.schema,selected_count:selected,verified_count:verified,passed_count:passed,policy_digest:hash(v.policy_digest),cases};
}
