import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {isExplicitCommandEvidence}=await import(moduleUrl(new URL('../src/builder-conversation.ts',import.meta.url)));
test('仅完整服务器精确指令回执可标注未调用模型',()=>{
 const proof={protocol:'builder-explicit-user-command-v1',native_model_called:false,fresh_inference:false,model_call_scope:'planning_llm',planning_model_called:false};assert.equal(isExplicitCommandEvidence(proof),true);
 for(const value of [null,{}, {...proof,protocol:'builder-plan-v1'},{...proof,native_model_called:true},{...proof,fresh_inference:true},{...proof,native_model_called:undefined},{...proof,fresh_inference:'false'},{...proof,model_call_scope:undefined},{...proof,model_call_scope:'all_models'},{...proof,planning_model_called:true}])assert.equal(isExplicitCommandEvidence(value),false);
});
