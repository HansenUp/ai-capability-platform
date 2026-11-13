/** HTTP-mocked page contracts: non-write and empty regressions retain safe cancellation. */
import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const id='12121212-1212-1212-1212-121212121212',run='run_'+'c'.repeat(20);
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function fixture(fn,{status='UNKNOWN',interactive=false,lost=false,denied=false,partial=false}={}){
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(7000);const writes=[];
 let row={regression_id:id,status,revision:1,binding:{agent_id:'cancel-target',agent_version:'1'},children:[],summary:{},created_at:'2026-11-07T00:00:00Z'};
 if(interactive)row={...row,evaluation_scope:'local-governed-interactive-and-synthetic-write-quality-v1',children:[{case_id:id,run_id:run,state:'working',dispatch_state:'RESUMING',execution_kind:'interactive',continuation_available:false,verdict:'not_verifiable',reasons:[]}]};
 await page.route('**/v1/**',async route=>{const request=route.request(),path=new URL(request.url()).pathname;
  if(request.method()==='GET'&&path==='/v1/quality/regressions/'+id)return route.fulfill({json:row});
  if(request.method()==='POST'&&path==='/v1/quality/regressions/'+id+'/cancel'){
   writes.push({path,body:request.postDataJSON()});
   if(denied)return route.fulfill({status:403,json:{detail:'current permission denied'}});
   row={...row,status:partial?'STOPPED_PARTIAL':'CANCELLED',revision:2};
   if(lost)return route.abort();
   return route.fulfill({json:row});
  }
  return route.fulfill({status:404,json:{detail:'unexpected '+path}});
 });
 try{
  await page.goto(profile.url+'/manage/evaluations');await page.getByLabel('质量链用户访问令牌',{exact:true}).fill('synthetic-owner');await button(page,'应用质量链身份并清空旧数据').click();await page.getByLabel('质量回归ID',{exact:true}).fill(id);await button(page,'只读核对回归状态').click();await page.getByRole('region',{name:'本次质量回归取消与恢复',exact:true}).waitFor();await fn({page,writes});
 }finally{await context.close();}
}
for(const status of ['UNKNOWN','EXECUTING','CANCEL_REQUESTED'])test('无子Run '+status+' 回归可显式取消且不提前发写',()=>fixture(async({page,writes})=>{
 await button(page,'取消本次质量回归').click();assert.equal(writes.length,0);await button(page,'确认取消本次质量回归').click();await page.getByRole('status').filter({hasText:' · CANCELLED · '}).waitFor();assert.deepEqual(writes,[{path:'/v1/quality/regressions/'+id+'/cancel',body:{}}]);assert.equal(await button(page,'取消本次质量回归').count(),0);
},{status}));
test('交互回归没有写审批卡片仍有通用取消，已发生部分执行保留STOPPED_PARTIAL',()=>fixture(async({page,writes})=>{
 assert.equal(await page.getByRole('link',{name:'前往本次回归新审批',exact:true}).count(),0);await button(page,'取消本次质量回归').click();await button(page,'确认取消本次质量回归').click();await page.getByRole('status').filter({hasText:' · STOPPED_PARTIAL · '}).waitFor();assert.equal(writes.length,1);assert.equal(await page.getByRole('link',{name:'返回发布并核验质量引用',exact:true}).count(),0);
},{interactive:true,partial:true}));
test('取消丢响应保持未知锁，只读核对原回归不重投',()=>fixture(async({page,writes})=>{
 await button(page,'取消本次质量回归').click();await button(page,'确认取消本次质量回归').click();await page.getByRole('complementary',{name:'质量链未知变更',exact:true}).waitFor();assert.equal(writes.length,1);await button(page,'只读核对原质量请求').click();await page.getByRole('status').filter({hasText:' · CANCELLED · '}).waitFor();assert.equal(writes.length,1);assert.equal(await button(page,'取消本次质量回归').count(),0);
},{lost:true}));
test('取消时撤权清空旧回归，不伪造取消完成或发布资格',()=>fixture(async({page,writes})=>{
 await button(page,'取消本次质量回归').click();await button(page,'确认取消本次质量回归').click();await page.getByRole('alert').filter({hasText:'质量服务 HTTP 403'}).waitFor();assert.equal(writes.length,1);assert.equal(await page.getByLabel('质量回归ID',{exact:true}).inputValue(),'');assert.equal(await button(page,'取消本次质量回归').count(),0);assert.equal(await page.getByRole('link',{name:'返回发布并核验质量引用',exact:true}).count(),0);
},{denied:true}));
