import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {toolSelectionMode,setToolSelection,readToolSelection}=await import(moduleUrl(new URL('../src/tool-selection.ts',import.meta.url)));

test('回读三态严格按持久化config：缺省=inherit、[]=none、非空=selected原序',()=>{
 assert.deepEqual(readToolSelection({}),{mode:'default',tools:[]});
 assert.deepEqual(readToolSelection({tools:[]}),{mode:'none',tools:[]});
 assert.deepEqual(readToolSelection({tools:['ticket.search','ticket.get']}),{mode:'selected',tools:['ticket.search','ticket.get']});
});

test('显式none强制写入tools:[]（即使原为缺省，避免回读静默变回inherit）',()=>{
 for(const before of [{},{tools:[]},{tools:['ticket.get']}]){
  const saved=setToolSelection({...before,data_class:'public',extension:{keep:null,flag:false,items:[null,false]}},'none');
  assert.deepEqual(saved.tools,[]);assert.equal(Object.hasOwn(saved,'tools'),true);
  assert.deepEqual(readToolSelection(saved),{mode:'none',tools:[]});
  assert.equal(saved.data_class,'public');assert.deepEqual(saved.extension,{keep:null,flag:false,items:[null,false]});
 }
});

test('显式inherit删除tools且不改动其他键',()=>{
 const saved=setToolSelection({tools:['ticket.get'],data_class:'public',extension:[null,false]},'default');
 assert.equal(Object.hasOwn(saved,'tools'),false);assert.deepEqual(saved.extension,[null,false]);
 assert.equal(readToolSelection(saved).mode,'default');
});

test('显式selected必须给定具体工具：空列表抛错，不降级为none/inherit',()=>{
 assert.throws(()=>setToolSelection({},'selected'),/至少勾选一个具体工具/);
 assert.throws(()=>setToolSelection({},'selected',[]),/至少勾选一个具体工具/);
 assert.throws(()=>setToolSelection({},'selected',['ticket.get','ticket.get']),/无效/);
 assert.throws(()=>setToolSelection({},'selected',[' '] ),/无效/);
 const saved=setToolSelection({data_class:'public'},'selected',['ticket.get','ticket.search']);
 assert.deepEqual(saved.tools,['ticket.get','ticket.search']);
 assert.equal(readToolSelection(saved).mode,'selected');
});

test('三态声明不接受非法config',()=>{
 for(const config of [{tools:'echo'},{tools:[1]},{tools:['a','a']}])assert.throws(()=>toolSelectionMode(config));
});
