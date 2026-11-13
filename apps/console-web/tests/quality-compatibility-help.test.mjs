import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {compatibilityHelp}=await import(moduleUrl(new URL('../src/quality-compatibility-help.ts',import.meta.url)));
const row=(code='QUALITY_TOOLS_INHERITED_DEFAULT')=>({schema:'quality-dataset-compatibility-v1',agent_id:'agent one',agent_version:'1',compatible:false,status:'unavailable',reason_codes:[code]});
test('inherited default explains explicit choice and same target configuration link',()=>{
 const v=compatibilityHelp(row(),'agent one','1');assert.equal(v.action,'configure');assert.match(v.steps.join(''),/不是“无工具”/);assert.equal(v.configHref,'/manage/builder?agent=agent+one&version=1');
});
test('selected tools never silently recommend deleting required business ability',()=>{
 const v=compatibilityHelp(row('QUALITY_TOOLS_SELECTED_UNSUPPORTED'),'agent one','1');assert.match(v.steps.join(''),/业务必需/);assert.match(v.steps.join(''),/不要.*删除/);
});
test('invalid fixed code gives repair path without raw response interpolation',()=>{
 const v=compatibilityHelp(row('QUALITY_TOOLS_INVALID'),'agent one','1');assert.match(v.title,/无法核验/);assert.match(v.steps.join(''),/不会自动修正/);
});
test('unknown reason stays generic and never renders arbitrary server text',()=>{
 const v=compatibilityHelp(row('SECRET_RAW_ERROR'),'agent one','1');assert.equal(v.action,'verify');assert.ok(!JSON.stringify(v).includes('SECRET_RAW_ERROR'));assert.equal(v.configHref,null);
});
test('unknown/busy locks every navigation action',()=>{
 const v=compatibilityHelp(row(),'agent one','1',true);assert.equal(v.configHref,null);assert.equal(v.debugHref,null);
});
test('stale target and successful receipt do not show blocked advice',()=>{
 assert.equal(compatibilityHelp(row(),'other','1'),null);assert.equal(compatibilityHelp(row(),'agent one','2'),null);assert.equal(compatibilityHelp({...row(),compatible:true},'agent one','1'),null);
});
test('recapture carries same candidate only and preserves old report',()=>{
 const v=compatibilityHelp({...row('GENERATION_MODEL_CHANGED'),status:'recapture_required'},'agent one','1');assert.equal(v.debugHref,'/manage/debug-preflight?agent=agent+one&version=1');assert.match(v.steps.join(''),/旧冻结集和报告保持/);
});
const {parseQualityCompatibility,assertQualityCompatibilityScope}=await import(moduleUrl(new URL('../src/quality-chain.ts',import.meta.url)));
for(const code of ['QUALITY_TOOLS_INHERITED_DEFAULT','QUALITY_TOOLS_SELECTED_UNSUPPORTED','QUALITY_TOOLS_INVALID'])test('real strict compatibility parser and target-bound help: '+code,()=>{
 const h='a'.repeat(64),dataset={dataset_id:'00000000-0000-0000-0000-000000000001',agent_id:'agent one',state:'frozen',dataset_digest:h};
 const parsed=parseQualityCompatibility({...row(code),dataset_id:dataset.dataset_id,dataset_digest:h,config_digest:h,snapshot_digest:h,policy_digest:null,case_count:1,compatible_cases:0,cases:[],next_action:'resolve_unavailable'});
 assertQualityCompatibilityScope(parsed,{agent_id:'agent one',agent_version:'1',config_digest:h,dataset});
 assert.equal(compatibilityHelp(parsed,'agent one','1').action,'configure');
 assert.throws(()=>parseQualityCompatibility({...parsed,next_action:'select_no_tools_and_save_new_candidate'}));
 assert.throws(()=>assertQualityCompatibilityScope(parsed,{agent_id:'different',agent_version:'1',config_digest:h,dataset}));
});
