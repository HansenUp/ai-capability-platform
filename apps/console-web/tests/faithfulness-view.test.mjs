import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {faithfulnessVerdict,faithfulnessScore,faithfulnessReason}=await import(moduleUrl(new URL('../src/faithfulness-view.ts',import.meta.url)));
test('unknown and unsupported remain distinct from a supported claim or passed case',()=>{assert.equal(faithfulnessVerdict('unknown'),'未知');assert.equal(faithfulnessVerdict('unsupported'),'未支持');assert.equal(faithfulnessVerdict('contradiction'),'矛盾');assert.equal(faithfulnessVerdict('new-status'),'未知');assert.notEqual(faithfulnessVerdict('unknown'),faithfulnessVerdict('passed'));});
test('cosine is shown as a signed signal, not a percent or default success',()=>{assert.equal(faithfulnessScore('semantic_relevance',-.2),'-0.200');assert.equal(faithfulnessScore('faithfulness',1),'100.0%');assert.equal(faithfulnessScore('faithfulness',null),'未取得证据');assert.equal(faithfulnessScore('semantic_equivalence',NaN),'未取得证据');});
test('source and reference failure reasons provide actionable bounded explanations',()=>{assert.match(faithfulnessReason('CLAIM_CITATION_MISSING_OR_INVALID'),/缺少有效引用/);assert.match(faithfulnessReason('REFERENCE_SEMANTICS_NOT_BIDIRECTIONALLY_SUPPORTED'),/双向语义/);assert.match(faithfulnessReason('NLI_UNAVAILABLE_OR_PAIR_OUTSIDE_BOUND'),/不可用/);});
