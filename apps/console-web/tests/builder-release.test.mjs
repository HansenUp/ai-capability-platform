import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {currentRegressionReference,releaseReferenceHint}=await import(moduleUrl(new URL('../src/builder-release.ts',import.meta.url)));
const id='11111111-2222-3333-4444-555555555555',scope={sessionId:'s',agentId:'a',version:'1',operator:{user:'alice',tenant:'one',role:'ADMIN'}};
const binding={agent_id:'a',agent_version:'1',tenant_id:'one',owner:'human:alice'};
function state(){return {protocol:'builder-quality-state-v1',session_id:'s',tenant_id:'one',user_id:'alice',bookmark_is_receipt:false,authorizes_publication:false,references:{regression:{status:'verified_current_read',reference_id:id,value:{regression_id:id,binding:{...binding}}}}};}
test('current observed regression gives a reference without publication authority',()=>{assert.equal(currentRegressionReference(state(),scope),id);const raw=state();raw.authorizes_publication=true;assert.throws(()=>currentRegressionReference(raw,scope));});
test('unavailable bookmark is not an authorizing empty success',()=>{const raw=state();raw.references.regression={status:'unavailable',reference_id:id,value:null};assert.equal(currentRegressionReference(raw,scope),null);});
test('foreign user target or scope cannot provide a release hint',()=>{for(const [key,value] of [['agent_id','foreign'],['agent_version','2'],['tenant_id','other'],['owner','human:bob']]){const raw=state();raw.references.regression.value.binding[key]=value;assert.throws(()=>currentRegressionReference(raw,scope));}});
test('blocked report remains only a hint and must be checked by the lifecycle view',()=>{const raw={report_id:'quality:'+id,source:'runtime-quality-v1',regression_id:id,binding,publish_eligible:false,status:'EXECUTING'};assert.equal(releaseReferenceHint(raw,id,scope),'quality:'+id);assert.equal(raw.publish_eligible,false);});
test('wrong report or malformed UUID cannot provide a hint',()=>{const raw={report_id:'quality:'+id,source:'runtime-quality-v1',regression_id:id,binding};assert.throws(()=>releaseReferenceHint({...raw,regression_id:'other'},id,scope));assert.throws(()=>releaseReferenceHint(raw,'-'.repeat(36),scope));});
