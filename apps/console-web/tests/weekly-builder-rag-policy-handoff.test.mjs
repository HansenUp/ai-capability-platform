import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {ragMountHref}=await import(moduleUrl(new URL('../src/rag-knowledge.ts',import.meta.url)));
const {ragHint}=await import(moduleUrl(new URL('../src/rag-agent-flow.ts',import.meta.url)));
const h=x=>x.repeat(64),doc={document_id:'11111111-1111-4111-8111-111111111111',version:'1',filename:'public.txt',sha256:h('a'),content_sha256:h('b'),parser_version:'synthetic-txt-char512-overlap64-v1',status:'indexed',synthetic:true,chunk_count:1,byte_length:30,neural_index_digest:h('c'),embedding_manifest_digest:h('d'),reranker_manifest_digest:h('e')};
const options=(policy,revision)=>({mode:'hybrid',rerank:true,source:'pretrained',generationDigest:h('f'),generationPolicy:'bounded-cited-chat-json-14b-v4',evaluation:{model_digest:h('1'),policy_version:policy,...(revision===undefined?{}:{policy_revision:revision})}});
const query=o=>Object.fromEntries(new URL(ragMountHref(doc,o),'http://public.invalid').searchParams);
test('URL handoff preserves distinct V1/V2r1/V2r2/record binding exactly',()=>{
 for(const [policy,revision] of [['cited-claims-nli-v1',undefined],['cited-claims-nli-v2',undefined],['cited-claims-nli-v2',2],['cited-scoped-atomic-nli-v1',undefined]]){const expected=options(policy,revision),q=query(expected),parsed=ragHint(q);assert.deepEqual(parsed.generation.evaluation,expected.evaluation);assert.equal(q.rag_evaluation_revision,revision===2?'2':undefined);}
});
test('Unknown, cross-policy, duplicate or incomplete revision hints reject without downgrading',()=>{
 const q=query(options('cited-claims-nli-v2',2));assert.equal(ragHint(q).generation.evaluation.policy_revision,2);
 for(const rev of ['1','3','02','',2,['2'],['2','2'],undefined,null])assert.throws(()=>ragHint({...q,rag_evaluation_revision:rev}));
 for(const policy of ['cited-claims-nli-v1','cited-scoped-atomic-nli-v1','unknown',undefined])assert.throws(()=>ragHint({...q,rag_evaluation_policy:policy}));
 for(const key of ['rag_document','rag_evaluation_digest','rag_generation_digest']){const broken={...q};delete broken[key];assert.throws(()=>ragHint(broken));}
 assert.throws(()=>ragHint({rag_evaluation_revision:'2'}));
 assert.equal(ragHint({}),null);
 const old={...q};delete old.rag_evaluation_revision;assert.equal(ragHint(old).generation.evaluation.policy_revision,undefined);
});
