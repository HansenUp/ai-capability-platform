import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {freezeDraftSaveIntent,reconcileDraftSave}=await import(moduleUrl(new URL('../src/draft-save-recovery.ts',import.meta.url)));
const scope={user:'alice',role:'ADMIN',tenant:'tenant'};
const body=()=>({agent_id:'draft',version:'1',system_prompt:'original',model_alias:'mock',harness:null,config:{extension:{b:2,a:1},tools:['echo']},expected_revision:3});
const row=(payload=body())=>({...structuredClone(payload),status:'draft',revision:4,tenant:'tenant'});
const check=(value,change={})=>reconcileDraftSave(freezeDraftSaveIntent(scope,{...body(),...change}),scope,value);
test('冻结的是提交时完整意向，后续表单编辑和嵌套修改不能改写',()=>{
 const payload=body(),actor={...scope},intent=freezeDraftSaveIntent(actor,payload);payload.system_prompt='later';payload.config.extension.a=99;actor.tenant='other';
 assert.equal(intent.body.system_prompt,'original');assert.equal(intent.body.config.extension.a,1);assert.equal(intent.scope.tenant,'tenant');assert.ok(Object.isFrozen(intent.body.config.extension));assert.equal(reconcileDraftSave(intent,scope,[row()]).status,'matched');
});
test('完整内容一致才返回当前真实revision，允许相同内容no-op及更晚相同快照',()=>{
 const value=row();value.config={tools:['echo'],extension:{a:1,b:2}};const result=check([value]);assert.equal(result.status,'matched');assert.equal(result.revision,4);assert.ok(Object.isFrozen(result.snapshot.config));
 assert.equal(check([{...value,revision:3}]).status,'matched');assert.equal(check([{...value,revision:9}]).revision,9);
});
test('create-only意向可读取首次真实草稿基线，不重发创建',()=>{const result=check([{...row(),revision:1}],{expected_revision:0});assert.equal(result.status,'matched');assert.equal(result.revision,1);});
for(const field of ['system_prompt','model_alias','harness','config'])test('内容差异保持锁，安全摘要不披露字段值：'+field,()=>{
 const value=row();value[field]=field==='config'?{private:'secret'}:'private secret';const result=check([value]);assert.equal(result.status,'mismatch');assert.deepEqual(result.fields,[field]);assert.ok(!JSON.stringify(result).includes('private secret'));assert.ok(!JSON.stringify(result).includes('"private"'));
});
test('缺失/重复/错误目标及列表响应不能当作写入未发生',()=>{for(const value of [null,{},[],[row(),row()],[{...row(),version:'other'}]])assert.equal(check(value).status,'unavailable');});
test('身份、角色、租户切换与服务端租户不匹配不能解除锁',()=>{
 const intent=freezeDraftSaveIntent(scope,body());for(const key of ['user','role','tenant'])assert.equal(reconcileDraftSave(intent,{...scope,[key]:'other'},[row()]).status,'unavailable');assert.equal(check([{...row(),tenant:'other'}]).status,'unavailable');
});
test('已发布、未获可见性或坏/退回revision都不能确认',()=>{
 assert.equal(check([{...row(),status:'published'}]).status,'mismatch');for(const revision of [undefined,null,0,-1,2,true,'4',1.5,Number.MAX_SAFE_INTEGER+1])assert.equal(check([{...row(),revision}]).status,'unavailable');
});
test('旧请求缺少严格版本基线不能因内容一样而恢复',()=>{for(const expected_revision of [undefined,null,true,'3',-1,1.5,Number.MAX_SAFE_INTEGER+1])assert.equal(check([row()],{expected_revision}).status,'unavailable');});
test('坏结构和无法canonical的配置不能给成功或泄密',()=>{for(const value of [{...row(),config:null},{...row(),config:[]},{...row(),harness:undefined},{...row(),config:{n:NaN}}])assert.equal(check([value]).status,'unavailable');});
test('返回快照与输入响应分离，稍后的GET对象修改不能改变待确认基线',()=>{const value=row(),result=check([value]);assert.equal(result.status,'matched');value.config.extension.a=99;assert.equal(result.snapshot.config.extension.a,1);});
