import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {toolSelectionMode,setToolSelection}=await import(moduleUrl(new URL('../src/tool-selection.ts',import.meta.url)));
test('legacy omission stays inherited; explicit empty differs from selected',()=>{assert.equal(toolSelectionMode({}),'default');assert.equal(toolSelectionMode({tools:[]}),'none');assert.equal(toolSelectionMode({tools:['echo']}),'selected');for(const tools of [null,'echo',[1],[''],['echo','echo']])assert.throws(()=>toolSelectionMode({tools}));});
test('explicit switch preserves opaque and quality configuration without mutation',()=>{const cfg={tools:['ticket.get'],quality_tools:{policy:'local-readonly-tools-v1'},opaque:{x:[false,0,null]}};const none=setToolSelection(cfg,'none');assert.deepEqual(none.tools,[]);assert.deepEqual(none.opaque,cfg.opaque);assert.deepEqual(none.quality_tools,cfg.quality_tools);const inherited=setToolSelection(none,'default');assert.equal(Object.hasOwn(inherited,'tools'),false);assert.deepEqual(cfg.tools,['ticket.get']);});
