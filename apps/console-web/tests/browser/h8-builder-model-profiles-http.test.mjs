/** HTTP contracts only; no asset availability or model execution evidence. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;before(async()=>engine=await browser());after(async()=>engine?.close());
const op={user:'alice',tenant:'default',role:'ADMIN'},sid='profile-http',agent='profile-target';
const session={id:sid,agent_id:agent,version:'1',revision:1,pending_action_id:null};
function catalog(){return {protocol:'builder-session-model-profiles-v1',session_id:sid,agent_id:agent,version:'1',tenant_id:'default',user_id:'alice',available:true,metadata:{model_id:'verified-local-target',revision:'b'.repeat(40),manifest_digest:'a'.repeat(64)},profiles:[{profile_id:'local-standalone-generation-v1',model_alias:'local-qwen',harness:'mock',config:{data_class:'public',tools:[],local_generation:{policy:'locked-local-chat-v1',model_digest:'a'.repeat(64)}}}],complete:false,selection_is_execution_permission:false};}
async function fixture(config,modelResponse,action){
 const context=await engine.newContext();await context.addInitScript(op=>localStorage.setItem('console.operator',JSON.stringify(op)),op);const page=await context.newPage();page.setDefaultTimeout(8000);let posts=0;
 await page.route('**/console/builder/sessions**',async route=>{const req=route.request(),path=new URL(req.url()).pathname;if(req.method()==='POST'){posts++;return route.fulfill({status:500,json:{detail:'unexpected write'}});}if(path.endsWith('/model-profiles')){assert.equal(req.headers()['x-ai-user-token'],'profile-token');return route.fulfill({json:modelResponse});}if(path.endsWith('/conversation'))return route.fulfill({json:{protocol:'builder-conversation-v1',session_id:sid,tenant_id:op.tenant,user_id:op.user,turns:[],complete:true}});return route.fulfill({json:path.endsWith('/'+sid)?{session,baseline:{agent_id:agent,version:'1',revision:1,status:'draft',system_prompt:'Public',model_alias:'default-chat',harness:null,config},actions:[]}:{sessions:[session]}});});
 try{await page.goto(profile.url+'/manage/builder-assistant?session='+sid);await page.getByLabel('模型目录用户令牌',{exact:true}).fill('profile-token');await page.getByRole('button',{name:'读取可运行本地模型',exact:true}).click();await action(page,()=>posts);}finally{await context.close();}
}
test('HTTP合同：模型模板只用于待编辑配置，令牌仅header且无保存请求',()=>fixture({extension:{keep:true}},catalog(),async(page,posts)=>{
 await page.getByRole('button',{name:'用于本次提案',exact:true}).waitFor();await page.getByRole('button',{name:'用于本次提案',exact:true}).click();assert.equal(posts(),0);assert.equal(await page.getByLabel('模型别名',{exact:true}).inputValue(),'local-qwen');assert.equal(await page.getByLabel('模型目录用户令牌',{exact:true}).inputValue(),'');assert.ok(!await page.evaluate(()=>JSON.stringify(localStorage).includes('profile-token')));
}));
test('HTTP合同：当前内部数据不能通过模型选择自动降为公开',()=>fixture({data_class:'internal',extension:{keep:true}},catalog(),async(page,posts)=>{
 await page.getByText('当前数据级别不是公开；不能为选择模型自动降级。',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'用于本次提案',exact:true}).isDisabled(),true);assert.equal(await page.getByLabel('模型别名',{exact:true}).inputValue(),'default-chat');assert.equal(posts(),0);
}));
test('HTTP合同：错target模型目录不可成为可选模板',()=>{const wrong=catalog();wrong.agent_id='foreign';return fixture({},wrong,async(page,posts)=>{await page.getByText('模型目录身份、目标或范围不可核验。',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'用于本次提案',exact:true}).count(),0);assert.equal(posts(),0);});});
