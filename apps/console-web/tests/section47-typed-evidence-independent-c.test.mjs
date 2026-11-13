import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseFaithfulnessEvaluation}=await import(moduleUrl(new URL('../src/faithfulness-evidence.ts',import.meta.url)));
const fixture=JSON.parse(readFileSync(new URL('./fixtures/typed-hash-only-software-fixture.json',import.meta.url),'utf8')).evaluation;
const edge=v=>v.claims[0].evidence[0];
test('actual typed Python producer fake NN carries source-derived fullclaim decision and raw audit honestly',()=>{const v=parseFaithfulnessEvaluation(structuredClone(fixture));assert.equal(v.passed,true);assert.ok(v.audit_flags.includes('MODEL_RAW_CANONICAL_DISAGREEMENT'));});
const mutations={
 'origin-gap':v=>{edge(v).coverage_proof.canonical_serialization.origin_segments[1].output_start++;},
 'source-coverage-gap':v=>{edge(v).coverage_proof.canonical_serialization.source_full_coverage_regions.pop();},
 'unknown-fixed-template':v=>{edge(v).coverage_proof.canonical_serialization.template_id='answer-shaped-template';},
 'wrong-fixed-token':v=>{edge(v).coverage_proof.canonical_serialization.origin_segments[3].sha256='f'.repeat(64);},
 'answer-value-origin':v=>{edge(v).coverage_proof.canonical_serialization.origin_segments[4].origin='answer-field';},
 'answer-values-flag':v=>{edge(v).coverage_proof.canonical_serialization.uses_answer_values=true;},
 'derived-is-original':v=>{edge(v).coverage_proof.canonical_serialization.derived_not_original_source_span=false;},
 'source-value-is-subject':v=>{const p=edge(v).coverage_proof.canonical_serialization;p.source_fields.value=structuredClone(p.source_fields.subject);p.origin_segments[4].source_span=structuredClone(p.source_fields.subject);},
 'atom-as-complete-claim':v=>{edge(v).decision_candidates[0].pair_id=edge(v).atomic_candidates[0].pair_id;},
 'raw-atom-as-decision':v=>{edge(v).atomic_candidates[0].decision_eligible=true;},
 'missing-whole-audit':v=>{edge(v).whole_claim_candidates.pop();},
 'query-unit-null':v=>{edge(v).coverage_proof.query_unit_span=null;},
 'query-coverage-gap':v=>{edge(v).coverage_proof.query_coverage_regions.pop();},
 'missing-reference-source-support':v=>{v.semantic_reference.source_evidence=[];},
 'reference-orphan-source':v=>{const p=v.semantic_reference.source_evidence[0].coverage_proof;p.source_sha256='f'.repeat(64);p.canonical_serialization.source_sha256='f'.repeat(64);},
 'reference-direction-duplicated':v=>{v.semantic_reference.directions[1]=structuredClone(v.semantic_reference.directions[0]);},
 'formal-corpus-leak':v=>{v.source_premises[0].text='forbidden corpus copy';}
};
for(const [name,mutate] of Object.entries(mutations))test('reject typed independent provenance mutation '+name,()=>{const v=structuredClone(fixture);mutate(v);assert.throws(()=>parseFaithfulnessEvaluation(v));});
