/** Complete hash-only V2 evidence. This validates provenance, never grants release. */
const object=(v:unknown):Record<string,unknown>=>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('V2候选证据格式无效');return v as Record<string,unknown>;};
const hash=(v:unknown)=>{if(typeof v!=='string'||!/^[a-f0-9]{64}$/.test(v))throw new Error('V2候选摘要无效');return v;};
const rows=(v:unknown,max:number)=>{if(!Array.isArray(v)||v.length>max)throw new Error('V2候选数量越界');return v.map(object);};
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function probability(v:unknown){if(v===null)return;const p=object(v);if(Object.keys(p).sort().join(',')!=='contradiction,entailment,neutral'||Object.values(p).some(n=>typeof n!=='number'||!Number.isFinite(n)||n<0||n>1)||Math.abs(Object.values(p).reduce<number>((sum,n)=>sum+Number(n),0)-1)>.001)throw new Error('V2候选概率无效');}
function strings(v:unknown){if(!Array.isArray(v)||v.length>50||v.some(s=>typeof s!=='string'||s.length>160))throw new Error('V2候选原因无效');return v as string[];}
function candidate(c:Record<string,unknown>){
 const guards=strings(c.guards);strings(c.reason_codes);probability(c.probabilities);
 const p=c.probabilities===null?null:object(c.probabilities),expected=p===null?'unknown':guards.length?'unsupported':Number(p.contradiction)>=.5?'contradiction':Number(p.entailment)>=.8&&Number(p.contradiction)<=.1?'supported':'unknown';
 if(c.verdict!==expected||typeof c.selected!=='boolean'||typeof c.selection_reason!=='string')throw new Error('V2候选判定或选择无效');
 if(expected==='supported'&&strings(c.reason_codes).length)throw new Error('V2存在拒绝原因不能标支持');
}
function bestOf(candidates:Record<string,unknown>[],reference=false){
 const rank:Record<string,number>={supported:3,contradiction:2,unsupported:1,unknown:0};
 return candidates.reduce((best,row)=>{const r=reference?Number(row.verdict==='supported'):rank[String(row.verdict)],b=reference?Number(best.verdict==='supported'):rank[String(best.verdict)];return r>b||r===b&&Number(object(row.probabilities??{}).entailment??0)>Number(object(best.probabilities??{}).entailment??0)?row:best;});
}

export function validateV2Evidence(value:Record<string,unknown>):void{
 if(value.policy_version!=='cited-claims-nli-v2'||value.policy_revision!==undefined&&value.policy_revision!==2)throw new Error('V2政策版本不匹配');
 const premises=rows(value.source_premises,24),pairs=rows(value.pair_evidence,320),budget=object(value.pair_budget);
 if(budget.maximum!==48||!Number.isSafeInteger(budget.requested)||Number(budget.requested)<0||budget.requested!==pairs.length||typeof budget.model_output_complete!=='boolean'||budget.model_output_complete&&pairs.length>48)throw new Error('V2成对预算或完整性无效');
 const byId=new Map<string,Record<string,unknown>>(),byPair=new Map<string,Record<string,unknown>>();
 for(const p of premises){
  const kinds=value.policy_revision===2?['verbatim-source-clause-v2','adjacent-header-duration-fact-v2','adjacent-subject-duration-fact-v2-r2']:['verbatim-source-clause-v2','adjacent-header-duration-fact-v2'];
  if(typeof p.candidate_id!=='string'||byId.has(p.candidate_id)||!Number.isInteger(p.citation_ref)||Number(p.citation_ref)<1||Number(p.citation_ref)>3||!kinds.includes(String(p.kind))||p.derivation_policy!=='original-contiguous-source-span-v2'||p.offset_unit!=='unicode-codepoints'||!Number.isInteger(p.start)||!Number.isInteger(p.end)||Number(p.start)<0||Number(p.end)<=Number(p.start)||Number(p.end)>512)throw new Error('V2原文范围或候选身份无效');
  for(const k of ['text_sha256','premise_digest','source_sha256'])hash(p[k]);
  for(const k of ['scope_subject_sha256','scope_relation_sha256'])if(p[k]!==null)hash(p[k]);
  if(['text','scope_subject','scope_relation'].some(k=>k in p))throw new Error('V2正式证据不得复制来源原文');
  byId.set(p.candidate_id,p);
 }
 const pairKeys=new Set<string>();
 for(const p of pairs){
  if(typeof p.pair_id!=='string'||byPair.has(p.pair_id)||!['available','unknown','not_evaluated_budget'].includes(String(p.status)))throw new Error('V2成对身份或状态无效');
  const key=hash(p.premise_sha256)+':'+hash(p.hypothesis_sha256);if(pairKeys.has(key))throw new Error('V2成对证据重复');pairKeys.add(key);
  probability(p.probabilities);if((p.status==='available')!==(p.probabilities!==null)||budget.model_output_complete&&p.status!=='available'||'premise_text' in p||'hypothesis_text' in p)throw new Error('V2推理完整性或隐私格式无效');
  byPair.set(p.pair_id,p);
 }
 for(const claim of rows(value.claims,8)){
  for(const edge of rows(claim.evidence,3)){
   const candidates=rows(edge.candidates,8),expected=premises.filter(p=>p.citation_ref===edge.citation_ref);
   if(!candidates.length||!same(candidates.map(c=>c.candidate_id),expected.map(c=>c.candidate_id)))throw new Error('V2引用候选缺失或顺序变化');
   const seen=new Set<string>();let selected:Record<string,unknown>|undefined;
   for(const c of candidates){
    if(typeof c.candidate_id!=='string'||seen.has(c.candidate_id))throw new Error('V2候选身份重复');seen.add(c.candidate_id);
    const p=byId.get(c.candidate_id),pair=byPair.get(String(c.pair_id));
    if(!p||p.citation_ref!==edge.citation_ref||p.source_sha256!==edge.source_sha256||p.text_sha256!==c.source_sentence_sha256||!pair||pair.premise_sha256!==c.source_sentence_sha256||pair.hypothesis_sha256!==claim.claim_sha256||!same(pair.probabilities,c.probabilities))throw new Error('V2候选与原文、claim或推理绑定不符');
    candidate(c);
    if(c.selection_reason!==(c.selected?'highest-verdict-then-entailment-first-stable-tie':'lower-verdict-or-entailment-or-later-tie'))throw new Error('V2选择理由不一致');
    if(c.selected){if(selected)throw new Error('V2候选选择不唯一');selected=c;}
   }
   if(!selected||selected!==bestOf(candidates)||selected.candidate_id!==edge.candidate_id||selected.pair_id!==edge.pair_id||selected.source_sentence_sha256!==edge.source_sentence_sha256||!same(selected.probabilities,edge.probabilities)||edge.selection_policy!=='supported>contradiction>unsupported>unknown;entailment;original-order-v2')throw new Error('V2选中证据不一致');
   if(edge.verdict==='supported'&&selected.verdict!=='supported')throw new Error('V2未支持候选不能升级通过');
  }
 }
 const directions=rows(object(value.semantic_reference).directions,16),directionKeys=new Set<string>();
 const actual=rows(value.claims,8).map(c=>c.claim_sha256),references=directions.filter(d=>d.direction==='answer_to_reference').map(d=>d.target_claim_sha256);
 for(const direction of directions){
  const key=String(direction.direction)+':'+String(direction.target_claim_sha256);if(directionKeys.has(key))throw new Error('V2双向目标重复');directionKeys.add(key);
  const candidates=rows(direction.candidates,8);if(!candidates.length)throw new Error('V2双向候选缺失');
  if(!same(candidates.map(c=>c.matched_claim_sha256),direction.direction==='reference_to_answer'?references:actual))throw new Error('V2双向候选覆盖不完整');
  const seen=new Set<string>();let selected:Record<string,unknown>|undefined;
  for(const c of candidates){
   const pair=byPair.get(String(c.pair_id));if(typeof c.candidate_id!=='string'||seen.has(c.candidate_id)||!pair||pair.premise_sha256!==c.matched_claim_sha256||pair.hypothesis_sha256!==direction.target_claim_sha256||!same(pair.probabilities,c.probabilities))throw new Error('V2双向推理绑定不符');seen.add(c.candidate_id);candidate(c);
   if(c.selection_reason!==(c.selected?'supported-then-entailment-first-stable-tie':'lower-support-or-entailment-or-later-tie'))throw new Error('V2双向选择理由不一致');
   if(c.selected){if(selected)throw new Error('V2双向选择不唯一');selected=c;}
  }
  if(!selected||selected!==bestOf(candidates,true)||direction.candidate_id!==selected.candidate_id||direction.pair_id!==selected.pair_id||direction.matched_claim_sha256!==selected.matched_claim_sha256||!same(direction.probabilities,selected.probabilities)||direction.verdict!==selected.verdict||!same(direction.guards,selected.guards)||!same(direction.reason_codes,selected.reason_codes)||direction.selection_policy!=='supported-then-entailment-original-order-v2')throw new Error('V2双向顶层与真实候选脱钩');
 }
 if(value.reference_sha256!==null&&directions.length&&(!same(directions.filter(d=>d.direction==='reference_to_answer').map(d=>d.target_claim_sha256),actual)||!references.length))throw new Error('V2双向目标覆盖不完整');
 if(value.passed&&(!budget.model_output_complete||!pairs.length||pairs.some(p=>p.status!=='available')))throw new Error('V2推理不完整不能通过');
}
