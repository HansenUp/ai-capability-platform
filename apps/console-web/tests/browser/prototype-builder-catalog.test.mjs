import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>{engine=await browser();});after(async()=>engine?.close());
const source={agent_id:'builder-catalog-source',version:'1',status:'draft',system_prompt:'原有提示词',model_alias:'default-chat',harness:'mock',eval_run_ref:null,canary:{percent:100,allowlist:[]},config:{core_tool_limit:7,presentation:{name:'原有名称',department:'研发',owner:'alice'},extension:{retained:true}}};
async function fixture(action){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(6000);const writes=[],reads=[],errors=[];let row=structuredClone(source),catalogStatus=200;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/console/**',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(url.pathname==='/console/agents'&&request.method()==='GET')return route.fulfill({json:[row,{...source,agent_id:'unrelated-agent',config:{tools:['not_authorized_by_configuration']}}]});
  if(url.pathname==='/console/agents'&&request.method()==='POST'){const value=request.postDataJSON();writes.push(value);row={...source,...value};return route.fulfill({status:201,json:row});}
  if(url.pathname.endsWith('/capability-catalog')){
   reads.push({url,headers:request.headers()});
   if(catalogStatus!==200)return route.fulfill({status:catalogStatus,json:{detail:'fixture denied'}});
   const parts=url.pathname.split('/');return route.fulfill({json:{agent_id:decodeURIComponent(parts[3]),version:decodeURIComponent(parts[5]),tenant_id:'default',subject:'human:alice',source:'gateway_policy_search',query:url.searchParams.get('query'),tools:[{id:'cap.echo',name:'echo',description:'授权回显',decision:'allow',supports_dry_run:false,requires_idempotency_key:false}],limit:20,degraded:false,complete:false,snapshot_guaranteed:false,config_digest:'a'.repeat(64),checked_at:'2026-11-05T00:00:00Z',skills:{status:'not_supported',reason:'暂无逐主体Skill契约',items:[]}}});
  }
  return route.fulfill({status:404,json:{detail:'Unconfigured contract fixture'}});
 });
 try{await action({page,writes,reads,setRow:value=>row=value,setCatalogStatus:value=>catalogStatus=value});assert.deepEqual(errors,[]);}finally{await context.close();}
}
async function capabilities(page){await page.getByRole('button',{name:/3.*能力配置/}).click();await page.getByRole('heading',{name:'MCP / 工具授权目录',exact:true}).waitFor();}
async function openSaved(page){await page.goto(profile.url+'/manage/builder?agent=builder-catalog-source&version=1');await page.getByLabel('Agent 名称',{exact:true}).waitFor();await page.waitForFunction(()=>!document.querySelector('input[maxlength="80"]')?.disabled);}
async function saveFinal(page){await page.getByRole('button',{name:/4.*发布范围/}).click();await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();}
test('搭建P1回归：仅改名称和提示词，保留缺省tools与自定义上限7',()=>fixture(async({page,writes,reads})=>{
 await openSaved(page);await page.getByLabel('Agent 名称',{exact:true}).fill('更新名称');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('系统提示词',{exact:true}).fill('更新提示词');await capabilities(page);await saveFinal(page);assert.equal(writes.length,1);assert.equal(Object.hasOwn(writes[0].config,'tools'),false);assert.equal(Object.hasOwn(writes[0].config,'skills'),false);assert.equal(writes[0].config.core_tool_limit,7);assert.deepEqual(writes[0].config.extension,{retained:true});assert.equal(reads.length,0);
}));
test('搭建目录：只显式读取当前用户授权匹配，查询变化/拒绝清空旧结果，不从其他配置推断授权',()=>fixture(async({page,writes,reads,setCatalogStatus})=>{
 await openSaved(page);await capabilities(page);assert.equal(await page.getByText('not_authorized_by_configuration',{exact:true}).count(),0);await page.getByLabel('目录用户访问令牌',{exact:true}).fill('fixture-catalog-user-token');await page.getByLabel('能力搜索词',{exact:true}).fill('echo');await page.getByRole('button',{name:'读取授权能力目录',exact:true}).click();const result=page.getByRole('region',{name:'授权能力查询结果',exact:true});await result.waitFor();assert.equal(reads.length,1);assert.equal(reads[0].headers['x-ai-user-token'],'fixture-catalog-user-token');assert.equal(reads[0].headers['x-console-user'],'alice');await page.getByRole('checkbox',{name:/echo/}).check();assert.equal(writes.length,0);assert.equal(await page.getByRole('button',{name:'读取已上架 Skill',exact:true}).count(),0);
 await page.getByLabel('能力搜索词',{exact:true}).fill('other');assert.equal(await result.count(),0);setCatalogStatus(403);await page.getByRole('button',{name:'读取授权能力目录',exact:true}).click();await page.getByRole('alert').filter({hasText:'HTTP 403'}).waitFor();assert.equal(await result.count(),0);assert.equal(reads.length,2);assert.equal(writes.length,0);assert.equal(await page.evaluate(()=>JSON.stringify({...localStorage})+JSON.stringify({...sessionStorage})),JSON.stringify({'console.operator':JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})})+'{}');
}));
test('新Agent：浏览及缺少目录凭据不保存；显式保存底稿后读取，无自动发布',()=>fixture(async({page,writes,reads})=>{
 await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('新Agent');await page.getByLabel('Agent ID',{exact:true}).fill('new-catalog-agent');await page.getByLabel('所属部门',{exact:true}).fill('研发');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('系统提示词',{exact:true}).fill('测试角色');await capabilities(page);assert.equal(writes.length,0);await page.getByRole('button',{name:'保存底稿后读取授权目录',exact:true}).click();await page.getByRole('alert').filter({hasText:'未保存任何底稿'}).waitFor();assert.equal(writes.length,0);
 await page.getByLabel('目录用户访问令牌',{exact:true}).fill('fixture-catalog-user-token');await page.getByLabel('能力搜索词',{exact:true}).fill('echo');await page.getByRole('button',{name:'保存底稿后读取授权目录',exact:true}).click();await page.getByRole('region',{name:'授权能力查询结果',exact:true}).waitFor();assert.equal(writes.length,1);assert.equal(writes[0].agent_id,'new-catalog-agent');assert.equal(Object.hasOwn(writes[0].config,'tools'),false);assert.equal(Object.hasOwn(writes[0].config,'core_tool_limit'),false);assert.equal(reads.length,1);assert.match(reads[0].url.pathname,/new-catalog-agent/);
}));
test('已有引用移除是显式空工具配置，Skill引用扩展与工具上限保持',()=>fixture(async({page,writes,setRow})=>{
 setRow({...structuredClone(source),config:{...source.config,tools:['echo'],skills:[{name:'existing-skill',version:'1',extension:{pinned:true}}]}});await openSaved(page);await capabilities(page);await page.getByRole('button',{name:'移除此工具引用',exact:true}).click();await saveFinal(page);assert.deepEqual(writes[0].config.tools,[]);assert.deepEqual(writes[0].config.skills,[{name:'existing-skill',version:'1',extension:{pinned:true}}]);assert.equal(writes[0].config.core_tool_limit,7);
}));
