import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {canonicalDigest,sha256,formattedPrompt,expectedArgv,verifyLocalGenerationRunEvidence} from './local-generation-receipt-independent-c.mjs';
const manifest=JSON.parse(readFileSync(new URL('../../../../docs/models/rag-generative-model.json',import.meta.url),'utf8'));
function fixture(){
 const persona='Public engineering system marker A.',query='Public unrelated user marker B.',text='SYNTHETIC_A',prompt=formattedPrompt(persona,query);
 const receipt={protocol:'local-cli-execution-receipt-v1',manifest_digest:manifest.manifest_digest,model_id:manifest.model_id,prompt_file_sha256:sha256(Buffer.from(prompt)),prompt_file_bytes:Buffer.byteLength(prompt),prompt_text_canonical_digest:canonicalDigest(prompt),artifact_sha256:{engine:manifest.files[manifest.executable].sha256,tokenizer:manifest.files[manifest.tokenizer_executable].sha256,weight:manifest.files[manifest.weight].sha256},artifact_evidence:'verified-snapshot-manifest',tokenizer_argv:expectedArgv(manifest,'tokenizer'),generation_argv:expectedArgv(manifest,'generation'),tokenizer_ids_sha256:'a'.repeat(64),tokenizer_token_count:31,process_returncode:0,input_tokens:31,output_tokens:4,stdout_sha256:sha256(text),text_sha256:sha256(text),output_normalization:'strip-end-marker-and-outer-whitespace-v1'};receipt.receipt_digest=canonicalDigest(receipt);
 const runId='run_'+'1'.repeat(20),agentId='public-fixture',version='1';
 const savedSnapshot={agent_id:agentId,version,system_prompt:persona,model_alias:'local-qwen',harness:'mock',config:{data_class:'public',tools:[],local_generation:{policy:'locked-local-chat-v1',model_digest:manifest.manifest_digest}}};const full4={};for(const key of ['system_prompt','model_alias','harness','config'])full4[key]=savedSnapshot[key];
 return {runId,agentId,version,persona,query,manifest,savedSnapshot,expectedOutput:text,events:[{run_id:runId,seq:1,type:'run.created',payload:{agent_id:agentId,agent_version:version,model_alias:'local-qwen',subject:'human:public-fixture',initial_messages_hash:canonicalDigest([{role:'user',content:query}]),quality_source:{protocol:'quality-source-v1',config_digest:canonicalDigest(full4),snapshot_digest:'b'.repeat(64),agent_revision:1}}},{run_id:runId,seq:2,type:'model.request',payload:{messages_hash:canonicalDigest([{role:'user',content:query}]),local_generation:{model_digest:manifest.manifest_digest,policy:'locked-local-chat-v1',prompt_sha256:canonicalDigest(prompt),fresh_inference:true,offline:true}}},{run_id:runId,seq:3,type:'model.response',payload:{text,usage:{model:manifest.model_id,input_tokens:31,output_tokens:4},local_generation_execution_binding:{run_id:runId,model_request_seq:2,agent_id:agentId,version},local_generation_execution_receipt:receipt}},{run_id:runId,seq:4,type:'run.done',payload:{stop_reason:'end_turn',final_response_seq:3}}]};
}
function rehash(value){const receipt=value.events[2].payload.local_generation_execution_receipt;const {receipt_digest,...body}=receipt;receipt.receipt_digest=canonicalDigest(body);}
test('actual-boundary fields independently match full frozen input, lock and original response',()=>{const result=verifyLocalGenerationRunEvidence(fixture());assert.equal(result.answerMatches,true);assert.equal(result.rawStdoutIndependentlyReverified,false);assert.notEqual(result.receipt.prompt_file_sha256,result.receipt.prompt_text_canonical_digest);});
for(const mutation of ['file','canonical','manifest','artifact','argv','binding','history','legacy','synthetic','duplicate'])test('reject '+mutation+' even with recalculated self hash',()=>{
 const value=fixture(),response=value.events[2].payload,receipt=response.local_generation_execution_receipt;
 if(mutation==='file')receipt.prompt_file_sha256='b'.repeat(64);
 if(mutation==='canonical')receipt.prompt_text_canonical_digest='b'.repeat(64);
 if(mutation==='manifest')receipt.manifest_digest='b'.repeat(64);
 if(mutation==='artifact')receipt.artifact_sha256.engine='b'.repeat(64);
 if(mutation==='argv')receipt.generation_argv[receipt.generation_argv.indexOf('--temp')+1]='0.8';
 if(mutation==='binding')response.local_generation_execution_binding.model_request_seq=1;
 if(mutation==='history')value.events[1].payload.messages_hash='b'.repeat(64);
 if(mutation==='synthetic')receipt.protocol='c-synthetic-sink-fixture-v1';
 if(mutation==='duplicate')value.events.push(structuredClone(value.events[1]));
 rehash(value);if(mutation==='legacy')delete response.local_generation_execution_receipt;
 assert.throws(()=>verifyLocalGenerationRunEvidence(value));
});
test('semantically wrong original output remains valid provenance and separately failed oracle',()=>{const value=fixture();value.expectedOutput='DIFFERENT_EXPECTATION';const result=verifyLocalGenerationRunEvidence(value);assert.equal(result.answerMatches,false);assert.equal(result.response.payload.text,'SYNTHETIC_A');});

for(const mutation of ['created_input','created_config','cross_run','sequence_gap','terminal','snapshot_expected'])test('reject original event/source mismatch '+mutation,()=>{const value=fixture();if(mutation==='created_input')value.events[0].payload.initial_messages_hash='c'.repeat(64);if(mutation==='created_config')value.events[0].payload.quality_source.config_digest='c'.repeat(64);if(mutation==='cross_run')value.events[2].run_id='run_'+'2'.repeat(20);if(mutation==='sequence_gap')value.events[1].seq=8;if(mutation==='terminal')value.events[3].payload.stop_reason='max_tokens';if(mutation==='snapshot_expected')value.expectedSnapshotDigest='c'.repeat(64);assert.throws(()=>verifyLocalGenerationRunEvidence(value));});
