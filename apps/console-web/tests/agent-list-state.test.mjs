import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {AgentConfigurationError,parseAgentRows,agentReadFailure,agentManagementRole}=await import(moduleUrl(new URL('../src/agent-list-state.ts',import.meta.url)));
const row={agent_id:'a',version:'1',status:'draft',system_prompt:'public',model_alias:'mock',harness:'mock',config:{extension:{keep:true}},canary:{percent:0,allowlist:['human:alice']},eval_run_ref:null};
test('validated list keeps immutable configuration and extra contract fields',()=>{assert.deepEqual(parseAgentRows([{...row,revision:7}]),[{...row,revision:7}]);assert.deepEqual(parseAgentRows([]),[]);});
test('malformed success cannot become empty data or crash table rendering',()=>{for(const value of [null,{},[null],[{...row,config:null}],[{...row,canary:{percent:101,allowlist:[]}}],[{...row,harness:undefined}]])assert.throws(()=>parseAgentRows(value));});
test('permission rejection is distinct from readable empty collection and never echoes response text',()=>{for(const status of [401,403]){const result=agentReadFailure({status,message:'private details'});assert.equal(result.kind,'denied');assert.doesNotMatch(JSON.stringify(result),/private details/);}});
test('gateway timeout and browser read deadline explain read-only recovery',()=>{for(const error of [{status:504},new DOMException('secret','TimeoutError')])assert.equal(agentReadFailure(error).kind,'timeout');assert.equal(agentReadFailure(new Error('private connection detail')).kind,'unavailable');});
test('unknown and end-user roles never grant management affordances',()=>{assert.equal(agentManagementRole('USER'),false);assert.equal(agentManagementRole('custom-role'),false);for(const role of ['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'])assert.equal(agentManagementRole(role),true);});

test('local structure diagnostics remain actionable while arbitrary error text stays private',()=>{const failure=agentReadFailure(new AgentConfigurationError('skills-shape'));assert.equal(failure.kind,'configuration');assert.match(failure.detail,/Skill 引用不兼容/);assert.doesNotMatch(agentReadFailure(new Error('Skill 引用不兼容 private-token')).detail,/private-token/);});
