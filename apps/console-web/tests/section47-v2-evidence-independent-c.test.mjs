import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseFaithfulnessEvaluation}=await import(moduleUrl(new URL('../src/faithfulness-evidence.ts',import.meta.url)));
const fixture=JSON.parse(readFileSync(new URL('./fixtures/v2-hash-only-software-fixture.json',import.meta.url),'utf8')).evaluation;
test('Python actual V2 producer hash-only full evidence crosses strict TS consumer, fake NLI only',()=>{assert.equal(parseFaithfulnessEvaluation(structuredClone(fixture)).passed,true);});
test('reference selected score cannot be detached from actual candidate pair score',()=>{const v=structuredClone(fixture),ids=new Set(v.semantic_reference.directions.flatMap(d=>d.candidates.map(c=>c.pair_id)));for(const p of v.pair_evidence)if(ids.has(p.pair_id))p.probabilities={entailment:.1,neutral:.89,contradiction:.01};for(const d of v.semantic_reference.directions)for(const c of d.candidates)c.probabilities={entailment:.1,neutral:.89,contradiction:.01};assert.throws(()=>parseFaithfulnessEvaluation(v));});
test('reference requires exact one selected original candidate',()=>{const v=structuredClone(fixture);for(const d of v.semantic_reference.directions)for(const c of d.candidates)c.selected=false;assert.throws(()=>parseFaithfulnessEvaluation(v));});
test('reference cannot duplicate same candidate pair and call it complete',()=>{const v=structuredClone(fixture);v.semantic_reference.directions[0].candidates.push(structuredClone(v.semantic_reference.directions[0].candidates[0]));assert.throws(()=>parseFaithfulnessEvaluation(v));});
test('formal hash-only provenance rejects corpus text copied into source metadata',()=>{const v=structuredClone(fixture);v.source_premises[0].text='forbidden source copy';assert.throws(()=>parseFaithfulnessEvaluation(v));});

const r2=JSON.parse(readFileSync(new URL('./fixtures/v2-r2-hash-only-software-fixture.json',import.meta.url),'utf8')).evaluation;
test('explicit revision2 pure producer full evidence accepted without reinterpreting r1',()=>{assert.equal(parseFaithfulnessEvaluation(structuredClone(r2)).passed,true);});
test('new subject-span kind cannot be smuggled into revision1 evidence',()=>{const v=structuredClone(r2);delete v.policy_revision;assert.throws(()=>parseFaithfulnessEvaluation(v));});
test('unknown policy revision cannot be treated as revision2',()=>{assert.throws(()=>parseFaithfulnessEvaluation({...structuredClone(r2),policy_revision:3}));});
