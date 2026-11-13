/** Original V2 Python producer format with explicitly fake NLI/embedding; no native qualification. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {verifyLocalRagRunEvidence,verifyQualityV2Evidence} from './local-rag-quality-v2-receipt-b.mjs';
const fixture=JSON.parse(readFileSync(new URL('./fixtures/rag-quality-v2-r2-native0-b.json',import.meta.url)));
const args=v=>({evaluation:v.evaluation,citations:v.events[1].payload.citations,answer:v.events[3].payload.text,query:v.criteria.input.query,criteria:v.criteria});
test('actual pure V2 evaluate hash-only format verifies full source/generation/pair metadata, not numerical NLI',()=>{
 assert.equal(fixture.native_calls,0);const v=structuredClone(fixture);assert.equal(verifyLocalRagRunEvidence(v).answerMatches,true);
 const result=verifyQualityV2Evidence(args(v));assert.equal(result.verified,true);assert.equal(result.numericalNliIndependentlyReexecuted,false);
});
test('new regression reference validates both original directions and every candidate',()=>{
 const v=structuredClone(fixture);assert.equal(verifyQualityV2Evidence({...args(v),evaluation:v.evaluation_with_reference,expectedAnswer:v.events[3].payload.text}).verified,true);
});
for(const key of ['schema','policy_version','policy_digest','model_digest','answer_sha256','query_sha256','reference_sha256'])test('reject V2 source/policy binding mismatch '+key,()=>{
 const v=structuredClone(fixture);v.evaluation[key]='invalid';assert.throws(()=>verifyQualityV2Evidence(args(v)));
});
for(const mutate of [
 v=>v.evaluation.pair_evidence.pop(),
 v=>v.evaluation.pair_evidence.push(v.evaluation.pair_evidence[0]),
 v=>v.evaluation.pair_evidence[0].probabilities.entailment=NaN,
 v=>v.evaluation.source_premises[0].end++,
 v=>v.evaluation.source_premises[0].text='unexpected report corpus',
 v=>v.evaluation.claims[0].evidence[0].candidates.pop(),
 v=>v.evaluation.claims[0].evidence[0].candidates[0].pair_id='pair-missing',
 v=>v.evaluation.claims[0].evidence[0].candidates.find(c=>c.selected).guards.push('QUANTITY_OR_UNIT_UNSUPPORTED'),
 v=>v.evaluation.claims[0].evidence[0].candidates.find(c=>c.selected).probabilities.entailment=.79,
 v=>v.evaluation.pair_budget.model_output_complete=false,
 v=>v.evaluation.relevance.target_passed=false,
 v=>v.evaluation.status='unknown',
])test('reject incomplete/tampered original V2 complete evidence '+mutate.toString(),()=>{
 const v=structuredClone(fixture);mutate(v);assert.throws(()=>verifyQualityV2Evidence(args(v)));
});
test('legacy V1 mount cannot silently gain V2 quality',()=>{
 const v=structuredClone(fixture);v.mount.generation.evaluation.policy_version='cited-claims-nli-v1';assert.throws(()=>verifyLocalRagRunEvidence(v));
});
test('reference direction cannot omit rejected alternatives or misbind original child hypothesis',()=>{
 const v=structuredClone(fixture);v.evaluation_with_reference.semantic_reference.directions[0].candidates[0].matched_claim_sha256='a'.repeat(64);assert.throws(()=>verifyQualityV2Evidence({...args(v),evaluation:v.evaluation_with_reference,expectedAnswer:v.events[3].payload.text}));
});
