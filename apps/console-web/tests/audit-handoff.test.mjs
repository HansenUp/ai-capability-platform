import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {auditFiltersFromLink}=await import(moduleUrl(new URL('../src/audit-handoff.ts',import.meta.url)));
test('审计链接只预填有界字符串筛选，不传递身份或报告',()=>assert.deepEqual(auditFiltersFromLink({object:' a@1 ',actor:'alice',token:'secret',action:'agent.publish'}),{actor:'alice',action:'agent.publish',object:'a@1',since:'',until:''}));
test('重复、越界、控制字符链接筛选清空而不隐式扩大旧范围',()=>assert.deepEqual(auditFiltersFromLink({object:['a','b'],actor:'x'.repeat(129),action:'agent\n.publish'}),{actor:'',action:'',object:'',since:'',until:''}));
