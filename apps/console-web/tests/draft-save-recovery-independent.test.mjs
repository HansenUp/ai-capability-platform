/** Independent recovery observations: immutable intent, fresh reads and fail-closed scopes. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {freezeDraftSaveIntent,reconcileDraftSave}=await import(moduleUrl(new URL('../src/draft-save-recovery.ts',import.meta.url)));
const actor={user:'editor',role:'ADMIN',tenant:'recovery-independent'};
function scenario(expected=4){
 const payload={agent_id:'draft',version:'1',system_prompt:'attempted prompt',model_alias:'mock',harness:'mock',config:{tools:[],extension:{keep:'original'}},expected_revision:expected};
 const intent=freezeDraftSaveIntent(actor,payload);
 const current={...structuredClone(payload),tenant:actor.tenant,status:'draft',revision:5};
 return {payload,intent,current};
}
test('a prior match is not authorization for ACK after fresh server content changes',()=>{
 const {intent,current}=scenario();const first=reconcileDraftSave(intent,actor,[current]);assert.equal(first.status,'matched');
 current.system_prompt='another saved edit';current.revision=6;
 const fresh=reconcileDraftSave(intent,actor,[current]);assert.equal(fresh.status,'mismatch');assert.deepEqual(fresh.fields,['system_prompt']);
 assert.equal(first.snapshot.system_prompt,'attempted prompt');assert.equal(first.revision,5);
});
test('later local editing cannot rewrite either the original request or an observed server baseline',()=>{
 const {payload,intent,current}=scenario();const observed=reconcileDraftSave(intent,actor,[current]);assert.equal(observed.status,'matched');
 payload.config.extension.keep='local edit after timeout';current.config.extension.keep='later remote object mutation';
 assert.equal(intent.body.config.extension.keep,'original');assert.equal(observed.snapshot.config.extension.keep,'original');
 assert.equal(reconcileDraftSave(intent,actor,[current]).status,'mismatch');
});
test('same visible content with a regressed revision cannot recover an older or recreated version',()=>{
 const {intent,current}=scenario();current.revision=3;assert.equal(reconcileDraftSave(intent,actor,[current]).status,'unavailable');
 current.revision=4;assert.equal(reconcileDraftSave(intent,actor,[current]).status,'matched'); // legitimate no-op need not increment.
});
test('duplicate identity rows and foreign tenant rows remain unreadable even if content matches',()=>{
 const {intent,current}=scenario();
 assert.equal(reconcileDraftSave(intent,actor,[current,{...current,tenant:'foreign'}]).status,'unavailable');
 assert.equal(reconcileDraftSave(intent,actor,[{...current,tenant:'foreign'}]).status,'unavailable');
 assert.equal(reconcileDraftSave(intent,{...actor,user:'another-editor'},[current]).status,'unavailable');
});
test('legacy omitted expected_revision never acquires recovery authority from a new response',()=>{
 const {payload,current}=scenario();delete payload.expected_revision;const intent=freezeDraftSaveIntent(actor,payload);
 assert.equal(reconcileDraftSave(intent,actor,[current]).status,'unavailable');
});
