import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=readFileSync(new URL('../src/views/AgentLifecycle.vue',import.meta.url),'utf8');
function selectedChange(current,previous){
 const line=source.split('\n').find(line=>line.startsWith('watch(selected,'));assert.ok(line);
 const state={resourceToken:{value:'synthetic-terminal-credential'},selected:{},clearEvaluationPrincipal(){},structuralCheck:{},visibilitySynced:{},evaluation:{},evaluationBaseline:{},evaluationError:{}};
 let callback;vm.runInNewContext(line,{...state,watch(_source,fn,options){assert.equal(options.flush,'sync');callback=fn;}});callback(current,previous);return state.resourceToken.value;
}
test('actual selected watcher preserves explicit credential for same target refreshed object/revision',()=>{assert.equal(selectedChange({agent_id:'public-agent',version:'1',revision:8},{agent_id:'public-agent',version:'1',revision:7}),'synthetic-terminal-credential');});
for(const [name,current,previous] of [['agent',{agent_id:'other',version:'1'},{agent_id:'public-agent',version:'1'}],['version',{agent_id:'public-agent',version:'2'},{agent_id:'public-agent',version:'1'}],['selection-cleared',null,{agent_id:'public-agent',version:'1'}],['new-selection',{agent_id:'public-agent',version:'1'},null]])test('actual selected watcher clears credential on '+name,()=>assert.equal(selectedChange(current,previous),''));
test('actual identity watcher clears credential synchronously on current operator scope change',()=>{const line=source.split('\n').find(line=>line.startsWith('watch(() => [op.user, op.role, op.tenant],'));assert.ok(line);const resourceToken={value:'synthetic-terminal-credential'};let callback;vm.runInNewContext(line,{resourceToken,op:{user:'alice',role:'ADMIN',tenant:'default'},syntheticCases:{},syntheticText:{},clearEvaluationPrincipal(){},clearSyntheticPreview(){},watch(_read,fn,options){assert.equal(options.flush,'sync');callback=fn;}});callback();assert.equal(resourceToken.value,'');});
