/** HTTP-mocked page contracts; does not substitute for actual mainline execution. */
import {before,after,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile,apply,mockLedgerRead} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
async function scenario(fn){const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));const page=await context.newPage();page.setDefaultTimeout(7000);try{await fn(page);}finally{await context.close();}}
test('审批历史显式重新读取同Run当前结果，不发送审批写入',()=>scenario(async page=>{
 let writes=0;const id='run-history-result';
 await page.route('**/v1/**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()!=='GET'){writes++;return route.fulfill({status:500});}if(await mockLedgerRead(route))return;if(path==='/v1/approvals/history')return route.fulfill({json:{items:[{run_id:id,call_id:'call-a',outcome:'approved',at:'2026-11-06T00:00:00Z'}],next_cursor:null}});if(path==='/v1/runs/'+id)return route.fulfill({json:{run_id:id,agent_id:'a',subject:'human:requester',state:'input-required',last_seq:1}});if(path==='/v1/runs/'+id+'/events')return route.fulfill({json:[{run_id:id,seq:1,type:'run.state_changed',payload:{to:'input-required'}}]});return route.fulfill({status:404});});
 await page.goto(profile.url+'/manage/approvals');await apply(page,'synthetic-token');await page.getByRole('button',{name:'读取审批历史',exact:true}).click();await page.getByRole('button',{name:'查看同Run处理结果',exact:true}).click();await page.getByRole('heading',{name:new RegExp(id+' · input-required')}).waitFor();assert.equal(await page.getByLabel('Run ID',{exact:true}).inputValue(),id);assert.match(await page.getByRole('link',{name:'查看此审批Run的只读执行轨迹',exact:true}).getAttribute('href'),new RegExp('run='+id));assert.equal(writes,0);
}));
test('审计同组件筛选链接切换清旧详情和导出，显式重新查询才读取',()=>scenario(async page=>{
 let reads=0;const row={id:1,tenant:'default',ts:'2026-11-06T00:00:00Z',actor:'alice',action:'agent.publish',object:'a@1',detail:{before:{status:'draft'}}};
 await page.route('**/console/audit/**',route=>{reads++;const path=new URL(route.request().url()).pathname;return route.fulfill({json:path.endsWith('/search')?{items:[row],next_before_id:null}:row});});
 await page.goto(profile.url+'/manage/audit?object=a%401');assert.equal(await page.getByLabel('对象',{exact:true}).inputValue(),'a@1');assert.equal(reads,0);await page.getByRole('button',{name:'查询审计记录',exact:true}).click();await page.getByRole('button',{name:'查看审计详情 #1',exact:true}).click();await page.getByRole('region',{name:'审计详情与前后值',exact:true}).waitFor();
 await page.evaluate(()=>document.querySelector('#app').__vue_app__.config.globalProperties.$router.push('/manage/audit?object=b%402'));
 assert.equal(await page.getByLabel('对象',{exact:true}).inputValue(),'b@2');assert.equal(await page.getByRole('region',{name:'审计详情与前后值',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'导出当前页审计',exact:true}).isDisabled(),true);assert.equal(reads,2);
}));
test('审计链接新范围拒读不保留旧页与详情',()=>scenario(async page=>{
 let denied=false;await page.route('**/console/audit/search**',route=>route.fulfill(denied?{status:403,json:{detail:'private'}}:{json:{items:[{id:9,ts:'now',actor:'alice',action:'agent.publish',object:'a@1',detail:{}}],next_before_id:null}}));await page.goto(profile.url+'/manage/audit?object=a%401');await page.getByRole('button',{name:'查询审计记录',exact:true}).click();await page.getByRole('button',{name:'查看审计详情 #9',exact:true}).waitFor();denied=true;await page.evaluate(()=>document.querySelector('#app').__vue_app__.config.globalProperties.$router.push('/manage/audit?object=b%402'));await page.getByRole('button',{name:'查询审计记录',exact:true}).click();await page.getByRole('alert').filter({hasText:'权限已变化'}).waitFor();assert.equal(await page.getByRole('button',{name:'查看审计详情 #9',exact:true}).count(),0);assert.equal(await page.getByRole('button',{name:'导出当前页审计',exact:true}).isDisabled(),true);
}));
