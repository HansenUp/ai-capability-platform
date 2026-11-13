/** A distinct scope proof plus predicate NLI; never relabel whole-claim scores. */
const object=(v:unknown):Record<string,unknown>=>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('结构评测证据格式无效');return v as Record<string,unknown>;};
const rows=(v:unknown,max:number)=>{if(!Array.isArray(v)||v.length>max)throw new Error('结构评测证据数量越界');return v.map(object);};
const hash=(v:unknown)=>{if(typeof v!=='string'||!/^[a-f0-9]{64}$/.test(v))throw new Error('结构评测指纹无效');return v;};
const strings=(v:unknown)=>{if(!Array.isArray(v)||v.length>50||v.some(s=>typeof s!=='string'||s.length>160))throw new Error('结构评测原因无效');return v as string[];};
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function span(value:unknown,max:number){const s=object(value);hash(s.sha256);if(!Number.isInteger(s.start)||!Number.isInteger(s.end)||Number(s.start)<0||Number(s.end)<=Number(s.start)||Number(s.end)>max)throw new Error('结构证据原文范围无效');return s;}
function covered(value:unknown,whole:Record<string,unknown>,allowed:string[]){const rs=rows(value,16);let cursor=Number(whole.start);for(const r of rs){span(r,Number(whole.end));if(r.start!==cursor||!allowed.includes(String(r.role)))throw new Error('结构证据存在未覆盖内容');cursor=Number(r.end);}if(cursor!==whole.end)throw new Error('结构证据覆盖不完整');return rs;}
function probability(value:unknown){if(value===null)return null;const p=object(value);if(Object.keys(p).sort().join(',')!=='contradiction,entailment,neutral'||Object.values(p).some(n=>typeof n!=='number'||!Number.isFinite(n)||n<0||n>1)||Math.abs(Object.values(p).reduce<number>((n,x)=>n+Number(x),0)-1)>.001)throw new Error('结构评测概率无效');return p;}

export function validateScopedEvidence(value:Record<string,unknown>):void{
 if(value.policy_version!=='cited-scoped-atomic-nli-v1'||value.policy_revision!==1||!['not_parsed','scoped-atomic','whole-claim-v2-r2'].includes(String(value.decision_mode)))throw new Error('结构评测政策或模式不匹配');
 const structured=value.decision_mode==='scoped-atomic',premises=rows(value.source_premises,24),pairs=rows(value.pair_evidence,320),budget=object(value.pair_budget),pairMap=new Map<string,Record<string,unknown>>(),premiseMap=new Map<string,Record<string,unknown>>(),sourceByRef=new Map<unknown,unknown>();
 if(budget.maximum!==48||budget.requested!==pairs.length||typeof budget.model_output_complete!=='boolean'||budget.model_output_complete&&pairs.length>48)throw new Error('结构评测推理预算无效');
 for(const p of premises){if(typeof p.candidate_id!=='string'||premiseMap.has(p.candidate_id)||!Number.isInteger(p.citation_ref)||Number(p.citation_ref)<1||Number(p.citation_ref)>3||!Number.isInteger(p.start)||!Number.isInteger(p.end)||Number(p.start)<0||Number(p.end)<=Number(p.start)||Number(p.end)>512||p.offset_unit!=='unicode-codepoints'||p.derivation_policy!=='original-contiguous-source-span-v2'||!['verbatim-source-clause-v2','adjacent-header-duration-fact-v2','adjacent-subject-duration-fact-v2-r2'].includes(String(p.kind)))throw new Error('结构来源范围无效');for(const k of ['text_sha256','source_sha256','premise_digest'])hash(p[k]);if(['text','scope_subject','scope_relation'].some(k=>k in p))throw new Error('结构正式报告不应复制正文');premiseMap.set(p.candidate_id,p);}
 const pairKeys=new Set<string>();
 for(const p of premises){if(sourceByRef.has(p.citation_ref)&&sourceByRef.get(p.citation_ref)!==p.source_sha256)throw new Error('同一引用的来源摘要不一致');sourceByRef.set(p.citation_ref,p.source_sha256);}
 const usedRefs=new Set(rows(value.claims,8).flatMap(c=>Array.isArray(c.citation_refs)?c.citation_refs:[]));
 for(const p of pairs){if(typeof p.pair_id!=='string'||pairMap.has(p.pair_id)||!['available','unknown'].includes(String(p.status)))throw new Error('结构推理身份无效');const key=hash(p.premise_sha256)+':'+hash(p.hypothesis_sha256);if(pairKeys.has(key))throw new Error('结构推理重复');pairKeys.add(key);const prob=probability(p.probabilities);if((p.status==='available')!==(prob!==null)||budget.model_output_complete&&p.status!=='available')throw new Error('结构推理完整性无效');const kinds=strings(p.kinds);if(!kinds.length||kinds.some(k=>!['whole-source-claim','scoped-source-atom','whole-reference','scoped-reference-atom'].includes(k)))throw new Error('结构推理用途无效');if('premise_text' in p||'hypothesis_text' in p)throw new Error('结构正式推理不应复制正文');pairMap.set(p.pair_id,p);}
 function assessed(c:Record<string,unknown>,kind:string,premise?:unknown,hypothesis?:unknown){
  const guards=strings(c.guards),prob=probability(c.probabilities);
  if(c.pair_id===null){if(prob!==null||c.verdict!=='unknown')throw new Error('缺推理证据不能支持');return;}
  const pair=pairMap.get(String(c.pair_id));if(!pair||!strings(pair.kinds).includes(kind)||premise!==undefined&&pair.premise_sha256!==premise||hypothesis!==undefined&&pair.hypothesis_sha256!==hypothesis||!same(pair.probabilities,c.probabilities))throw new Error('结构推理与原文或模式脱钩');
  const expected=prob===null?'unknown':guards.length?'unsupported':Number(prob.contradiction)>=.5?'contradiction':Number(prob.entailment)>=.8&&Number(prob.contradiction)<=.1?'supported':'unknown';if(c.verdict!==expected)throw new Error('结构推理判定未满足原阈值');
 }
 function proof(valueProof:unknown,sourceHash:unknown,answerHash:unknown,reference:boolean){
  const p=object(valueProof);if(p.protocol!=='governed-original-scope-coverage-v1'||p.complete!==true||p.offset_unit!=='unicode-codepoints'||p.source_sha256!==sourceHash||p.reference!==reference||p.answer_outer_whitespace_only!==true||p.semantic_coverage!=='subject-scope-proof-and-original-predicate-nli;all-other-regions-explicit-syntax')throw new Error('结构覆盖证明无效');
  hash(p.proof_digest);hash(p.subject_sha256);hash(p.relation_sha256);hash(p.source_unit_sha256);hash(p.answer_unit_sha256);if(p.requested_unit_sha256!==null)hash(p.requested_unit_sha256);
  const header=span(p.source_header_span,512),subject=span(p.source_subject_span,512),fact=span(p.source_fact_span,512),claim=span(p.answer_claim_span,2000),atom=span(p.answer_atom_span,2000),full=span(p.answer_full_span,2000),query=span(p.query_span,4000),qs=span(p.query_subject_span,4000),qr=span(p.query_relation_span,4000);
  if(header.end!==fact.start||Number(subject.start)<Number(header.start)||Number(subject.end)>Number(header.end)||subject.sha256!==p.subject_sha256||Number(atom.start)<Number(claim.start)||Number(atom.end)>Number(claim.end)||full.start!==0||full.sha256!==answerHash||query.start!==0||query.sha256!==value.query_sha256||qs.sha256!==p.subject_sha256||qr.sha256!==p.relation_sha256)throw new Error('结构主体、问题或原子范围不一致');
  const answerRegions=covered(p.coverage_regions,claim,['boundary-whitespace','literal-source-scope','possessive-syntax','predicate-nli','punctuation','citation-syntax']),allRegions=covered(p.answer_full_coverage_regions,full,['boundary-whitespace','literal-source-scope','possessive-syntax','predicate-nli','punctuation','citation-syntax']);
  if(answerRegions.filter(r=>r.role==='predicate-nli').length!==1||!answerRegions.some(r=>r.role==='predicate-nli'&&r.start===atom.start&&r.end===atom.end&&r.sha256===atom.sha256)||answerRegions.filter(r=>r.role==='literal-source-scope').length!==1||!answerRegions.some(r=>r.role==='literal-source-scope'&&r.sha256===p.subject_sha256)||!same(allRegions.filter(r=>Number(r.start)>=Number(claim.start)&&Number(r.end)<=Number(claim.end)),answerRegions)||allRegions.some(r=>(Number(r.start)<Number(claim.start)||Number(r.end)>Number(claim.end))&&r.role!=='boundary-whitespace'))throw new Error('结构答案存在未证明语义');
  const queryRegions=covered(p.query_coverage_regions,query,['question-frame','literal-source-scope','possessive-syntax','literal-source-relation','duration-question-syntax','requested-unit','punctuation']);
  if(queryRegions.filter(r=>r.role==='literal-source-scope').length!==1||!queryRegions.some(r=>r.role==='literal-source-scope'&&r.start===qs.start&&r.end===qs.end&&r.sha256===qs.sha256)||queryRegions.filter(r=>r.role==='literal-source-relation').length!==1||!queryRegions.some(r=>r.role==='literal-source-relation'&&r.start===qr.start&&r.end===qr.end&&r.sha256===qr.sha256))throw new Error('结构问题语义覆盖不完整');
  if(p.query_unit_span!==null){const unit=span(p.query_unit_span,4000);if(queryRegions.filter(r=>r.role==='requested-unit').length!==1||!queryRegions.some(r=>r.role==='requested-unit'&&r.start===unit.start&&r.end===unit.end&&r.sha256===unit.sha256)||p.requested_unit_sha256!==p.source_unit_sha256)throw new Error('结构问题存在单位转换');}
  else if(queryRegions.some(r=>r.role==='requested-unit')||p.requested_unit_sha256!==null)throw new Error('结构问题单位证明缺失');
  return p;
 }
 const rank:Record<string,number>={supported:3,contradiction:2,unsupported:1,unknown:0};
 function bestOf(cs:Record<string,unknown>[],ref=false){return cs.reduce((best,c)=>{const a=ref?Number(c.verdict==='supported'):rank[String(c.verdict)],b=ref?Number(best.verdict==='supported'):rank[String(best.verdict)];return a>b||a===b&&Number(object(c.probabilities??{}).entailment??0)>Number(object(best.probabilities??{}).entailment??0)?c:best;});}
 for(const claim of rows(value.claims,8)){
  hash(claim.claim_sha256);const refs=claim.citation_refs;if(!Array.isArray(refs)||refs.length>3||refs.some(r=>!Number.isInteger(r)||r<1||r>3)||new Set(refs).size!==refs.length)throw new Error('结构引用无效');const edges=rows(claim.evidence,3);
  for(const edge of edges){
   if(!refs.includes(edge.citation_ref)||edge.decision_mode!==value.decision_mode)throw new Error('结构来源模式不符');hash(edge.source_sha256);
   const whole=rows(edge.whole_claim_candidates,8),expected=premises.filter(p=>p.citation_ref===edge.citation_ref);if(!whole.length||!same(whole.map(c=>c.candidate_id),expected.map(p=>p.candidate_id)))throw new Error('整句审计候选不完整');
   for(const c of whole){const p=premiseMap.get(String(c.candidate_id));if(!p||c.source_sentence_sha256!==p.text_sha256||p.source_sha256!==edge.source_sha256||c.decision_eligible!==!structured||typeof c.selected_for_audit!=='boolean')throw new Error('整句审计与来源脱钩');assessed(c,'whole-source-claim',c.source_sentence_sha256,claim.claim_sha256);}
   const best=bestOf(whole);if(whole.filter(c=>c.selected_for_audit).length!==1||!best.selected_for_audit||edge.whole_claim_verdict!==best.verdict)throw new Error('整句审计选择不一致');
   const atoms=rows(edge.atomic_candidates,1);
   if(structured){
    if(edge.coverage_proof===null){if(atoms.length||edge.verdict!=='unknown')throw new Error('结构证明缺失不能通过');}
    else{const p=proof(edge.coverage_proof,edge.source_sha256,value.answer_sha256,false);if(atoms.length!==1||atoms[0].selected!==true||atoms[0].selection_reason!=='structure-fixed-before-scores')throw new Error('原子推理模式未固定');assessed(atoms[0],'scoped-source-atom',object(p.source_fact_span).sha256,object(p.answer_atom_span).sha256);if(edge.verdict==='supported'&&(atoms[0].verdict!=='supported'||p.source_unit_sha256!==p.answer_unit_sha256))throw new Error('原子事实无支持不能通过');}
   }else if(atoms.length||edge.coverage_proof!==null||edge.verdict==='supported'&&best.verdict!=='supported')throw new Error('普通整句模式不能偷换原子证明');
   const flags=strings(edge.audit_flags);if(flags.some(f=>f!=='MODEL_WHOLE_ATOM_DISAGREEMENT'))throw new Error('结构分歧标识无效');
  }
  if(claim.verdict==='supported'&&(!edges.length||edges.length!==refs.length||edges.some(e=>e.verdict!=='supported')))throw new Error('结构claim缺少每个引用的证明');
 }
 const directions=rows(object(value.semantic_reference).directions,16),keys=new Set<string>();
 for(const d of directions){
  if(!['reference_to_answer','answer_to_reference'].includes(String(d.direction)))throw new Error('结构双向方向无效');hash(d.target_claim_sha256);const key=String(d.direction)+':'+d.target_claim_sha256;if(keys.has(key))throw new Error('结构双向目标重复');keys.add(key);
  const cs=rows(d.candidates,8);if(!cs.length)throw new Error('结构双向候选缺失');const ids=new Set<string>();
  for(const c of cs){if(typeof c.candidate_id!=='string'||ids.has(c.candidate_id)||typeof c.selected!=='boolean'||c.selection_reason!=='mode-fixed-then-supported-entailment-stable-order')throw new Error('结构双向选择无效');ids.add(c.candidate_id);hash(c.matched_claim_sha256);assessed(object(c.whole_claim_evidence),'whole-reference',c.matched_claim_sha256,d.target_claim_sha256);
   if(structured){if(c.premise_coverage_proof===null||c.target_coverage_proof===null){if(c.verdict!=='unknown'||c.probabilities!==null)throw new Error('结构参考证明缺失不能通过');}else{const pp=object(c.premise_coverage_proof),tp=object(c.target_coverage_proof),forward=d.direction==='reference_to_answer';if(!usedRefs.has(pp.citation_ref)||pp.citation_ref!==tp.citation_ref||!sourceByRef.has(pp.citation_ref))throw new Error('结构双向证明未绑定原所引来源');proof(pp,sourceByRef.get(pp.citation_ref),forward?value.reference_sha256:value.answer_sha256,forward);proof(tp,sourceByRef.get(tp.citation_ref),forward?value.answer_sha256:value.reference_sha256,!forward);if(pp.source_sha256!==tp.source_sha256||pp.subject_sha256!==tp.subject_sha256||pp.relation_sha256!==tp.relation_sha256)throw new Error('结构双向主体关系不一致');assessed(c,'scoped-reference-atom',object(pp.answer_atom_span).sha256,object(tp.answer_atom_span).sha256);}}
   else assessed(c,'whole-reference',c.matched_claim_sha256,d.target_claim_sha256);
  }
  const best=bestOf(cs,true);if(cs.filter(c=>c.selected).length!==1||!best.selected||d.verdict!==best.verdict)throw new Error('结构双向顶层与候选不一致');
 }
 const flags=strings(value.audit_flags);if(flags.some(f=>f!=='MODEL_WHOLE_ATOM_DISAGREEMENT'))throw new Error('结构审计分歧无效');
 if(value.passed&&(!budget.model_output_complete||!pairs.length||structured&&(rows(value.claims,8).length!==1||rows(value.claims,8).some(c=>!Array.isArray(c.citation_refs)||c.citation_refs.length!==1))))throw new Error('结构推理或完整范围不满足不能通过');
}
