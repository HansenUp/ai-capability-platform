import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {budgetControlState,budgetDisplay,budgetObjectCompatible}=await import(moduleUrl(new URL('../src/budget-editor.ts',import.meta.url)));
test('missing budgets do not become zero or an enabled default slider',()=>{const s=budgetControlState(undefined,undefined);assert.equal(s.state,'unconfigured');assert.equal(s.text,'');assert.equal(s.rangeEnabled,false);});
test('explicit invalid budget values remain visible and cannot move a slider',()=>{for(const value of [null,0,-1,1.2,2000001,'100',true,[],{}]){const s=budgetControlState(value,undefined);assert.equal(s.rangeEnabled,false);assert.equal(s.state,'invalid');assert.equal(s.text,budgetDisplay(value));}assert.equal(budgetDisplay(null),'null');});
test('invalid raw text blocks a previously valid slider without erasing the input',()=>{for(const raw of ['1e2','0','-1','1.5','NaN',' ']){const s=budgetControlState(20000,raw);assert.equal(s.text,raw);assert.equal(s.rangeEnabled,false);assert.equal(s.state,'invalid');}});
test('valid configured tokens retain exact integers and support both endpoints',()=>{for(const value of [1,20001,1999999,2000000]){const s=budgetControlState(value,undefined);assert.equal(s.rangeEnabled,true);assert.equal(s.rangeValue,value);assert.equal(s.text,String(value));}});
test('only absent or object budget containers permit structured editing',()=>{assert.equal(budgetObjectCompatible(undefined),true);assert.equal(budgetObjectCompatible({extension:true}),true);for(const value of [null,[],true,0,''])assert.equal(budgetObjectCompatible(value),false);});
