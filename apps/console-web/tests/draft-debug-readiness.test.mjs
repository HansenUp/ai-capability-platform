import test from 'node:test';import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {draftMockBlockers}=await import(moduleUrl(new URL('../src/draft-debug-readiness.ts',import.meta.url)));
test('plain echo draft is supported without treating model config as actually called',()=>{for(const config of [{},{tools:[]},{tools:['echo'],skills:[],resource_mounts:[],model_pin:{digest:'x'}}])assert.deepEqual(draftMockBlockers(config),[]);});
test('RAG, resources, skills and constraints explain their actual execution path',()=>{for(const config of [{synthetic_rag:{}},{resource_mounts:[{}]},{skills:[{name:'x'}]},{tools:['write']},{output_schema:null},{context_metering:{}},{execution_limits:{}}])assert.ok(draftMockBlockers(config).length);});
test('malformed and unknown tool counts cannot be presented as supported',()=>{for(const config of [null,[],{tools:null},{tools:'echo'},{core_tool_limit:true},{core_tool_limit:-1},{core_tool_limit:21},{core_tool_limit:0.5}])assert.ok(draftMockBlockers(config).length);});
