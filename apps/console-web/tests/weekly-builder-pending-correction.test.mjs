import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {builderInputLength}=await import(moduleUrl(new URL('../src/builder-full-input.ts',import.meta.url)));
const {parseConversationTurn}=await import(moduleUrl(new URL('../src/builder-conversation.ts',import.meta.url)));
const envelope=message=>({id:'t',request_id:'r',state:'completed',input:{request_id:'r',message,expected_revision:7},result:{decision:'clarify',question:'请明确用途'},created_at:'2026-11-10T00:00:00Z'});
test('2000/2001 uses Python-compatible Unicode codepoints, not UTF16 or grapheme count',()=>{
 for(const letter of ['长','😀']){const raw=' \n'+letter.repeat(1996)+'\n ';assert.equal(builderInputLength(raw),2000);assert.equal(builderInputLength(raw+'超'),2001);assert.equal(parseConversationTurn(envelope(raw)).input.message,raw);assert.throws(()=>parseConversationTurn(envelope(raw+'超')));}
 assert.equal(builderInputLength('😀'),1);assert.equal('😀'.length,2);
 assert.equal(builderInputLength('e\u0301'),2);assert.equal(builderInputLength('👩‍👩‍👧‍👦'),7);
});
test('Counting and legacy receipt parsing preserve original whitespace and Unicode without normalization',()=>{
 const raw='  e\u0301😀\r\n结束  ',packet=envelope(raw),before=structuredClone(packet);assert.equal(parseConversationTurn(packet).input.message,raw);assert.deepEqual(packet,before);assert.equal(builderInputLength(raw),Array.from(raw).length);assert.notEqual(raw,raw.normalize('NFC'));
 assert.throws(()=>parseConversationTurn({...envelope('😀'),input:{...envelope('😀').input,expected_revision:NaN}}));
});
