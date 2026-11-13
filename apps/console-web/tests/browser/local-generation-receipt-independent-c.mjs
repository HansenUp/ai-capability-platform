/** Independent archived execution bindings; no process, model, network or UI. */
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
export const sha256=value=>createHash('sha256').update(value).digest('hex');
export function canonical(value){
 if(value===null||typeof value==='string'||typeof value==='boolean')return JSON.stringify(value);
 if(typeof value==='number'){assert.ok(Number.isFinite(value));return JSON.stringify(value);}
 if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
 assert.ok(value&&typeof value==='object');
 return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonical(value[key])).join(',')+'}';
}
export const canonicalDigest=value=>sha256(canonical(value));
export const GENERATION_FLAGS=['-n','256','-c','2048','-t','1','-tb','1','-ngl','0','--device','none','--no-kv-offload','--no-op-offload','--temp','0','--seed','42','--offline','--no-conversation','--no-display-prompt','--no-context-shift','--no-warmup','--no-escape','--simple-io','--color','off','--log-colors','off','--perf'];
export const TOKENIZER_FLAGS=['--ids','--offline','--no-escape'];
export function formattedPrompt(persona,query){
 for(const text of [persona,query]){assert.equal(typeof text,'string');assert.ok(text.trim());assert.ok(!['<|im_start|>','<|im_end|>','<|endoftext|>'].some(marker=>text.includes(marker)));}
 return '<|im_start|>system\n'+persona+'<|im_end|>\n<|im_start|>user\n'+query+'<|im_end|>\n<|im_start|>assistant\n';
}
export function expectedArgv(manifest,kind){
 const executable=kind==='generation'?manifest.executable:manifest.tokenizer_executable;
 return ['$SNAPSHOT/'+executable,'-m','$SNAPSHOT/'+manifest.weight,'-f','$PROMPT',...(kind==='generation'?GENERATION_FLAGS:TOKENIZER_FLAGS)];
}
export function verifyLocalGenerationRunEvidence({events,runId,agentId,version,persona,query,manifest,expectedOutput,savedSnapshot,expectedConfigDigest,expectedSnapshotDigest,expectedSubject}){
 assert.ok(Array.isArray(events));assert.match(runId,/^run_[a-f0-9]{20}$/);assert.ok(agentId&&version);
 for(const [index,event] of events.entries()){assert.equal(event.run_id,runId,'Cross-Run event');assert.equal(event.seq,index+1,'Missing, duplicate or out-of-order original event');}
 const createdEvents=events.filter(e=>e.type==='run.created'),doneEvents=events.filter(e=>e.type==='run.done');assert.equal(createdEvents.length,1);assert.equal(doneEvents.length,1);const created=createdEvents[0];assert.equal(created.seq,1);assert.equal(created.payload.agent_id,agentId);assert.equal(created.payload.agent_version,version);assert.equal(typeof created.payload.subject,'string');assert.ok(created.payload.subject);if(expectedSubject!==undefined)assert.equal(created.payload.subject,expectedSubject);const inputHash=canonicalDigest([{role:'user',content:query}]);assert.equal(created.payload.initial_messages_hash,inputHash);assert.equal(doneEvents[0].payload.stop_reason,'end_turn');
 assert.equal(created.payload.quality_source.protocol,'quality-source-v1');assert.match(created.payload.quality_source.snapshot_digest,/^[a-f0-9]{64}$/);assert.ok(Number.isInteger(created.payload.quality_source.agent_revision)&&created.payload.quality_source.agent_revision>0);
 let full4Digest=null;if(savedSnapshot!==undefined){assert.equal(savedSnapshot.agent_id,agentId);assert.equal(savedSnapshot.version,version);assert.equal(savedSnapshot.system_prompt,persona);assert.equal(savedSnapshot.model_alias,created.payload.model_alias);const full4={};for(const key of ['system_prompt','model_alias','harness','config']){assert.ok(Object.hasOwn(savedSnapshot,key));full4[key]=savedSnapshot[key];}full4Digest=canonicalDigest(full4);assert.equal(created.payload.quality_source.config_digest,full4Digest);if(expectedConfigDigest!==undefined)assert.equal(expectedConfigDigest,full4Digest);}else if(expectedConfigDigest!==undefined)assert.equal(created.payload.quality_source.config_digest,expectedConfigDigest);if(expectedSnapshotDigest!==undefined)assert.equal(created.payload.quality_source.snapshot_digest,expectedSnapshotDigest);

 const {manifest_digest,...lock}=manifest;assert.equal(canonicalDigest(lock),manifest_digest,'Public model lock changed');
 const requests=events.filter(e=>e.type==='model.request'),responses=events.filter(e=>e.type==='model.response');
 assert.equal(requests.length,1);assert.equal(responses.length,1);
 assert.ok(!events.some(e=>e.type==='run.error'||e.type.startsWith('tool.')||e.type.startsWith('rag.')));
 const request=requests[0],response=responses[0];assert.ok(Number.isInteger(request.seq)&&response.seq>request.seq);
 assert.equal(doneEvents[0].payload.final_response_seq,response.seq);assert.ok(doneEvents[0].seq>response.seq);
 const prompt=formattedPrompt(persona,query),receipt=response.payload.local_generation_execution_receipt;
 assert.ok(receipt&&typeof receipt==='object'&&!Array.isArray(receipt),'Actual CLI receipt missing; legacy declarations are insufficient');
 const required=['protocol','manifest_digest','model_id','prompt_file_sha256','prompt_file_bytes','prompt_text_canonical_digest','artifact_sha256','artifact_evidence','tokenizer_argv','generation_argv','tokenizer_ids_sha256','tokenizer_token_count','process_returncode','input_tokens','output_tokens','stdout_sha256','text_sha256','output_normalization','receipt_digest'];
 assert.deepEqual(Object.keys(receipt).sort(),required.sort());
 assert.deepEqual(response.payload.local_generation_execution_binding,{run_id:runId,model_request_seq:request.seq,agent_id:agentId,version});
 const declared=request.payload.local_generation;
 assert.equal(declared.model_digest,manifest_digest);assert.equal(declared.policy,'locked-local-chat-v1');assert.equal(declared.prompt_sha256,canonicalDigest(prompt));assert.equal(declared.fresh_inference,true);assert.equal(declared.offline,true);
 assert.equal(request.payload.messages_hash,inputHash);
 const text=response.payload.text,usage=response.payload.usage;assert.equal(typeof text,'string');assert.ok(text.length);
 for(const key of ['input_tokens','output_tokens'])assert.ok(Number.isInteger(usage[key])&&usage[key]>0);
 assert.ok(usage.input_tokens+256<2048&&usage.output_tokens<256);assert.equal(usage.model,manifest.model_id);
 const expected={protocol:'local-cli-execution-receipt-v1',manifest_digest,model_id:manifest.model_id,prompt_file_sha256:sha256(Buffer.from(prompt,'utf8')),prompt_file_bytes:Buffer.byteLength(prompt,'utf8'),prompt_text_canonical_digest:canonicalDigest(prompt),artifact_sha256:{engine:manifest.files[manifest.executable].sha256,tokenizer:manifest.files[manifest.tokenizer_executable].sha256,weight:manifest.files[manifest.weight].sha256},artifact_evidence:'verified-snapshot-manifest',tokenizer_argv:expectedArgv(manifest,'tokenizer'),generation_argv:expectedArgv(manifest,'generation'),process_returncode:0,input_tokens:usage.input_tokens,output_tokens:usage.output_tokens,text_sha256:sha256(Buffer.from(text,'utf8')),output_normalization:'strip-end-marker-and-outer-whitespace-v1'};
 for(const [key,value] of Object.entries(expected))assert.deepEqual(receipt[key],value,key+' differs from original input/model/response');
 assert.ok(Number.isInteger(receipt.tokenizer_token_count)&&receipt.tokenizer_token_count>0&&receipt.tokenizer_token_count<1792);
 for(const key of ['stdout_sha256','tokenizer_ids_sha256','receipt_digest'])assert.match(receipt[key],/^[a-f0-9]{64}$/);
 const {receipt_digest,...body}=receipt;assert.equal(canonicalDigest(body),receipt_digest);
 return {created,request,response,receipt,full4ConfigDigest:full4Digest,initialMessageHashVerified:true,originalRunInputIndependentlyRead:false,recordedSubject:created.payload.subject,subjectComparedToExternalExpected:expectedSubject!==undefined,fullRuntimeSnapshotDigestComparedToExternalExpected:expectedSnapshotDigest!==undefined,reconstructedPrompt:prompt,answerMatches:expectedOutput===undefined?null:text===expectedOutput,rawStdoutIndependentlyReverified:false,tokenizerIdsIndependentlyReverified:false,scope:'server-recorded actual boundary binding, not remote attestation or general model qualification'};
}
