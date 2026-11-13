/** Actual typed Python producer with fake NLI/embedding; never numerical/product qualification. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {verifyLocalRagRunEvidence,verifyTypedQualityEvidence} from './local-rag-typed-quality-receipt-b.mjs';
const fixture=JSON.parse(readFileSync(new URL('./fixtures/rag-typed-record-native0-b.json',import.meta.url)));
const args=v=>({evaluation:v.evaluation,citations:v.events[1].payload.citations,answer:v.events[3].payload.text,query:v.criteria.input.query,criteria:v.criteria});
test('source-only fixed canonical origins and full claim NN verify; original raw NN remains audit',()=>{
 const v=structuredClone(fixture);assert.equal(v.native_calls,0);assert.equal(verifyLocalRagRunEvidence(v).answerMatches,true);const result=verifyTypedQualityEvidence(args(v));assert.equal(result.typedRecordOriginLedgerVerified,true);assert.equal(result.originalRawSourceWholeNliUsedForDecision,false);assert.equal(result.derivedPremiseIsOriginalQuote,false);assert.equal(result.numericalNliIndependentlyReexecuted,false);assert.equal(result.rawModelDisagreementPreserved,true);
});
test('new child reference has independent typed source support and complete full-claim bidirectional NN',()=>{
 const v=structuredClone(fixture);assert.equal(verifyTypedQualityEvidence({...args(v),evaluation:v.evaluation_with_reference,expectedAnswer:v.events[3].payload.text}).verified,true);
});
for(const key of ['schema','policy_version','policy_revision','policy_digest','model_digest','answer_sha256','query_sha256','reference_sha256','decision_mode'])test('reject typed source/policy mismatch '+key,()=>{
 const v=structuredClone(fixture);v.evaluation[key]='invalid';assert.throws(()=>verifyTypedQualityEvidence(args(v)));
});
const edge=v=>v.evaluation.claims[0].evidence[0],record=v=>edge(v).coverage_proof.canonical_serialization;
for(const mutate of [
 v=>record(v).origin_segments.pop(),
 v=>record(v).origin_segments[2].field_name='value',
 v=>record(v).origin_segments[3].literal_id='unapproved-copula',
 v=>record(v).origin_segments[4].output_start++,
 v=>record(v).uses_answer_values=true,
 v=>record(v).derived_not_original_source_span=false,
 v=>record(v).source_fields.value.start--,
 v=>record(v).source_full_span.end--,
 v=>record(v).source_full_coverage_regions.pop(),
 v=>edge(v).coverage_proof.query_coverage_regions.pop(),
 v=>edge(v).coverage_proof.answer_full_coverage_regions.pop(),
 v=>edge(v).coverage_proof.semantic_coverage='subject-scope-proof-and-original-predicate-nli',
 v=>edge(v).atomic_candidates[0].decision_eligible=true,
 v=>edge(v).whole_claim_candidates.pop(),
 v=>edge(v).whole_claim_candidates[0].verdict='supported',
 v=>edge(v).audit_flags=[],
 v=>v.evaluation.audit_flags=[],
 v=>v.evaluation.pair_evidence.pop(),
 v=>v.evaluation.pair_evidence.push(v.evaluation.pair_evidence[0]),
 v=>v.evaluation.pair_budget.model_output_complete=false,
 v=>v.evaluation.passed=false,
])test('reject typed ledger/coverage/mode/evidence tampering '+mutate.toString(),()=>{
 const v=structuredClone(fixture);mutate(v);assert.throws(()=>verifyTypedQualityEvidence(args(v)));
});
test('literal record cannot override weak canonical NN even with unchanged origin ledger',()=>{
 const v=structuredClone(fixture),candidate=edge(v).decision_candidates[0];candidate.probabilities={entailment:.79,neutral:.20,contradiction:.01};candidate.verdict='unknown';v.evaluation.pair_evidence.find(p=>p.pair_id===candidate.pair_id).probabilities=structuredClone(candidate.probabilities);assert.throws(()=>verifyTypedQualityEvidence(args(v)));
});
test('reference cannot omit its actual current typed source grounding',()=>{
 const v=structuredClone(fixture);v.evaluation_with_reference.semantic_reference.source_evidence=[];assert.throws(()=>verifyTypedQualityEvidence({...args(v),evaluation:v.evaluation_with_reference,expectedAnswer:v.events[3].payload.text}));
});
test('legacy evaluation cannot silently acquire typed eligibility',()=>{
 const v=structuredClone(fixture);v.mount.generation.evaluation.policy_version='cited-claims-nli-v1';assert.throws(()=>verifyLocalRagRunEvidence(v));
});
