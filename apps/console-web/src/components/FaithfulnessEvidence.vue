<script setup lang="ts">
import {computed} from 'vue';
import type {FaithfulnessEvaluation} from '../faithfulness-evidence';
import {faithfulnessReason,faithfulnessScore,faithfulnessScoreLabels,faithfulnessVerdict} from '../faithfulness-view';
const props=defineProps<{value:FaithfulnessEvaluation}>();
const object=(value:unknown):Record<string,unknown>=>value&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:{};
const rows=(value:unknown):Record<string,unknown>[]=>Array.isArray(value)?value.map(object):[];
const refs=(value:unknown):string=>Array.isArray(value)?value.map(n=>'['+String(n)+']').join(' ')||'无':'无';
const scoped=computed(()=>props.value.schema==='local-rag-scoped-atomic-evaluation-v1');
const typed=computed(()=>props.value.schema==='local-rag-typed-record-nli-evaluation-v1');
const claims=computed<(Record<string,unknown>&{edges:Record<string,unknown>[]})[]>(()=>props.value.claims.map(row=>({...row,edges:rows(row.evidence).map(edge=>{
 if(!scoped.value&&!typed.value)return edge;
 const selected=edge.decision_mode==='typed-record-canonical'?rows(edge.decision_candidates).find(c=>c.selected):edge.decision_mode==='scoped-atomic'?rows(edge.atomic_candidates).find(c=>c.selected):rows(edge.whole_claim_candidates).find(c=>c.selected_for_audit);
 const source=object(object(edge.coverage_proof).source_fact_span);
 return {...edge,probabilities:selected?.probabilities??null,source_sentence_sha256:edge.decision_mode==='typed-record-canonical'?object(object(edge.coverage_proof).canonical_serialization).derived_premise_sha256:edge.decision_mode==='scoped-atomic'?source.sha256:selected?.source_sentence_sha256,reason_codes:selected?.guards??[]};
})})));
const directions=computed(()=>rows(props.value.semantic_reference.directions));
</script>
<template>
<section class="faithfulness-evidence" aria-label="逐条事实评测证据">
 <h5>逐条事实评测证据</h5><p role="status">本条评测{{faithfulnessVerdict(value.status)}}<span v-if="!value.passed">；不能按通过处理</span></p>
 <p v-if="typed">结构记录规范化评测：只从经证明的原来源字段按固定模板形成派生声明，再对完整回答做NLI；原资料不改写，派生声明不冒称检索原句。</p><p v-if="typed">原文模型分歧保留为审计，不代表原文NLI已通过。</p>
 <p v-if="scoped">结构记录组合评测：主体与问题范围采用完整原文绑定证明，字段事实采用原子NLI。整句模型分数和分歧仅作审计，不代表整句NLI通过；仅适用于当前有界结构资料。</p>
 <dl class="scores"><template v-for="(label,key) in faithfulnessScoreLabels" :key="key"><dt>{{label}}</dt><dd>{{faithfulnessScore(key,value.scores[key])}}</dd></template></dl>
 <p>事实模型只评估已引用资料是否支持答案；分数不是事实正确率或已校准置信度。问答余弦只提供相关性信号，不能证明事实蕴含。</p>
 <dl><dt>评测模型摘要</dt><dd class="digest">{{value.model_digest}}</dd><dt>政策摘要</dt><dd class="digest">{{value.policy_digest}}</dd><dt>实际答案摘要</dt><dd class="digest">{{value.answer_sha256}}</dd><dt>参考答案比较</dt><dd>{{faithfulnessVerdict(value.semantic_reference.status)}} · {{value.reference_sha256||'来源预览尚未与冻结参考答案比较'}}</dd></dl>
 <ul v-if="value.reason_codes.length" aria-label="事实评测未通过原因"><li v-for="reason in value.reason_codes" :key="reason">{{faithfulnessReason(reason)}} <small>{{reason}}</small></li></ul>
 <p v-if="!claims.length">未取得可核验的逐条事实，不能推断已获支持。</p>
 <ol v-else class="claims"><li v-for="(claim,index) in claims" :key="index+':'+String(claim.claim_sha256)"><h6>事实 {{index+1}} · {{faithfulnessVerdict(claim.verdict)}}</h6><p>引用 {{refs(claim.citation_refs)}}</p><p class="digest">事实摘要 {{claim.claim_sha256}}</p><p v-if="!claim.edges.length">未取得支撑片段证据。</p><article v-for="edge in claim.edges" :key="String(edge.citation_ref)" class="edge"><p>来源 [{{edge.citation_ref}}] · {{faithfulnessVerdict(edge.verdict)}}</p><p class="digest">片段摘要 {{edge.source_sha256}}</p><p class="digest">{{typed?'支撑输入摘要（系统派生）':'支撑句摘要'}} {{edge.source_sentence_sha256}}</p><dl v-if="edge.probabilities" class="probabilities"><dt>蕴含分数</dt><dd>{{faithfulnessScore('probability',object(edge.probabilities).entailment)}}</dd><dt>中立分数</dt><dd>{{faithfulnessScore('probability',object(edge.probabilities).neutral)}}</dd><dt>矛盾分数</dt><dd>{{faithfulnessScore('probability',object(edge.probabilities).contradiction)}}</dd></dl><p v-else>语义模型分数未知。</p><div v-for="(conflict,index) in rows(edge.source_conflicts)" :key="index" aria-label="冲突来源句摘要"><p class="digest">冲突句摘要 {{conflict.first_sha256}} / {{conflict.second_sha256}}</p></div><ul v-if="Array.isArray(edge.reason_codes)&&edge.reason_codes.length"><li v-for="reason in edge.reason_codes" :key="String(reason)">{{faithfulnessReason(reason)}}</li></ul></article></li></ol>
 <details v-if="directions.length"><summary>查看与冻结参考答案的双向语义比较</summary><article v-for="(direction,index) in directions" :key="index+':'+String(direction.direction)"><p>{{direction.direction==='reference_to_answer'?'参考答案 → 实际答案':'实际答案 → 参考答案'}} · {{faithfulnessVerdict(direction.verdict)}}</p><p v-if="direction.probabilities">蕴含 {{faithfulnessScore('probability',object(direction.probabilities).entailment)}} · 矛盾 {{faithfulnessScore('probability',object(direction.probabilities).contradiction)}}</p><p v-else>未取得模型证据。</p></article></details>
 <details v-if="value.schema==='local-rag-faithfulness-evaluation-v2'||scoped||typed" aria-label="完整NLI候选证据"><summary>查看全部评测候选与选择理由</summary><p>保留全部候选的原文范围摘要、蕴含概率和拒绝原因，未省略未知或未选中的候选。摘要需结合当前获授权来源核对；不复制来源正文。</p><pre tabindex="0" aria-label="完整评测证据">{{JSON.stringify({policy_version:value.policy_version,policy_revision:value.policy_revision,decision_mode:value.decision_mode,audit_flags:value.audit_flags,pair_budget:value.pair_budget,source_premises:value.source_premises,pair_evidence:value.pair_evidence,claims:value.claims,semantic_reference:value.semantic_reference},null,2)}}</pre></details>
 <p class="muted">只显示事实、片段与答案的摘要，不复制检索正文。未支持、矛盾、未知均不能取得本批严格发布资格；有限模型和规则仍可能误判。</p>
</section>
</template>
<style scoped>
.faithfulness-evidence{min-width:0}.faithfulness-evidence pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:100%;max-height:28rem;overflow:auto}.faithfulness-evidence h5,.faithfulness-evidence h6{margin:.5rem 0;font-size:1rem}.scores,.probabilities{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:.3rem 1rem}.faithfulness-evidence dd{margin:0;overflow-wrap:anywhere}.faithfulness-evidence dt{font-weight:600}.digest,small{overflow-wrap:anywhere}.claims{padding-left:1.3rem}.claims>li{margin:1rem 0}.edge{border-left:3px solid var(--border,#dce3ec);padding:.25rem .75rem;margin:.5rem 0}.muted{color:var(--muted,#52635b)}summary{cursor:pointer}summary:focus-visible{outline:2px solid #2f6fed;outline-offset:2px}

@media(max-width:600px){.faithfulness-evidence{padding:12px 0;border-left:0;border-right:0;margin:12px 0}.scores,.probabilities{grid-template-columns:minmax(0,1fr);gap:.25rem}.scores dd,.probabilities dd{margin-bottom:.5rem}.claims{padding-left:1rem}.edge{padding:4px 0 4px 8px;margin:8px 0}.faithfulness-evidence details{padding:8px 0;min-width:0}.faithfulness-evidence pre{padding:8px;box-sizing:border-box;min-width:0}.faithfulness-evidence summary{min-height:44px;display:list-item;align-content:center}}
</style>
