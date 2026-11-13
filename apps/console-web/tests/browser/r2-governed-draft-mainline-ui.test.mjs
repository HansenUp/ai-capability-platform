/** Product-only business actions; no mocked HTTP, direct API calls or hidden response bodies. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
const evidence=resolve(process.env.R2_GOVERNED_DRAFT_EVIDENCE||'docs/evidence/r2-governed-draft-20261106');
let engine,tokens;
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));await mkdir(join(evidence,'shots'),{recursive:true});});
after(async()=>engine?.close());
const button=(p,name)=>p.getByRole('button',{name,exact:true});
const link=(p,name)=>p.getByRole('link',{name,exact:true});
async function shot(p,name){await p.screenshot({path:join(evidence,'shots',name+'.png'),fullPage:false});}
async function scenario(name,fn){
 const context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
 const page=await context.newPage();page.setDefaultTimeout(30000);const stages=[],wire=[];const mark=(stage,data={})=>stages.push({stage,...data});
 page.on('response',response=>{const url=new URL(response.url());if(url.hostname==='127.0.0.1'&&/^\/(console|v1)\//.test(url.pathname))wire.push({method:response.request().method(),path:url.pathname,status:response.status()});});
 try{await fn({page,mark,wire});mark('PASSED');}catch(error){mark('FAILED',{message:error.message,alerts:await page.getByRole('alert').allTextContents()});await shot(page,name+'-failure');throw error;}
 finally{await writeFile(join(evidence,name+'-ui.json'),JSON.stringify({scope:'Only visible product UI business actions; signed synthetic identities from owned fixture',stages,wire},null,2)+'\n');await context.close();}
}
async function governedDraft(page,id,mode){
 await page.goto(profile.url+'/manage/builder');
 for(const [label,value] of [['Agent 名称','受控草稿合成助理 '+id],['Agent ID',id],['所属部门','本地合成'],['Owner','alice']])await page.getByLabel(label,{exact:true}).fill(value);
 await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('你是中文助手。请按用户要求简短回答。');
 await page.getByLabel('本地执行配置',{exact:true}).selectOption(mode);
 if(mode==='generation'){
  await page.getByLabel('本地模型读取用户令牌',{exact:true}).fill(tokens.alice);await button(page,'核验独立本地生成模型').click();
  await page.getByText(/锁定模型 Qwen/).waitFor();
 }
 if(mode==='write')await button(page,'明确选择合成批量关闭工具').click();
 await button(page,'应用所选本地执行配置').click();await page.getByText('当前模式：'+mode+'。显式绑定后保存草稿；不同模式独立验证，不会自动替换工具或检索配置。',{exact:true}).waitFor();
 await button(page,'下一步').click();await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
}
async function realDraft(page,text){
 await link(page,'调试此已保存草稿').click();await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(tokens.alice);await button(page,'核对调试用户身份').click();
 await page.getByLabel('草稿执行模式',{exact:true}).selectOption('local_real');await button(page,'读取草稿快照').click();await page.getByText(/快照 [a-f0-9]{64}/).waitFor();
 await page.getByRole('checkbox',{name:'确认使用真实执行器运行此冻结草稿，仅已启用的本地模型与合成工具，不发布',exact:true}).check();
 await page.getByLabel('草稿调试输入',{exact:true}).fill(text);await button(page,'登记草稿试跑（尚未执行）').click();await button(page,'确认本次草稿调试操作').click();
 await button(page,'执行已登记草稿一次').click();await button(page,'确认本次草稿调试操作').click();await page.getByRole('status').filter({hasText:'真实隔离Run回执已返回'}).waitFor({timeout:210000});
 const body=await page.locator('body').innerText(),runId=body.match(/run_[a-f0-9]{20}/)?.[0];assert.ok(runId);
 await button(page,'本人确认调试回执').click();await button(page,'确认本次草稿调试操作').click();
 await page.getByRole('region',{name:'原草稿Run治理',exact:true}).getByRole('button',{name:'读取原Run当前状态与待办',exact:true}).waitFor();return runId;
}
async function refreshOriginal(page){await button(page,'读取原Run当前状态与待办').click();await page.getByRole('status').filter({hasText:'已只读核对原Run事件；未重投执行。'}).waitFor();}
async function originalAction(page,name){await button(page,name).click();await button(page,'确认原Run操作').click();await page.getByRole('status').filter({hasText:'原Run操作已返回；请读取当前状态和事件，不创建第二Run。'}).waitFor();}
async function readNative(page){await button(page,'读取真实隔离Run来源').click();const region=page.getByRole('region',{name:'真实隔离Run执行轨迹',exact:true});await region.waitFor();return region;}
async function freeze(page,id,kind,tag){
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();await button(page,'读取来源Run信息').click();
 await page.getByRole('status').filter({hasText:'来源已读取：'+id+' / 1'}).waitFor();await button(page,'生成脱敏预览').click();await page.getByRole('heading',{name:'2 · 核对将保存的内容',exact:true}).waitFor();
 if(kind==='tools')await page.getByRole('region',{name:'只读工具质量来源',exact:true}).waitFor();
 if(kind==='generation')await page.getByRole('region',{name:'独立本地生成证据',exact:true}).waitFor();
 if(kind==='attachments')await page.getByRole('region',{name:'合成TXT附件质量来源',exact:true}).waitFor();
 await shot(page,tag+'-capture');await page.getByLabel('我已核对脱敏内容，并明确授权固化此用例',{exact:true}).check();await button(page,'确认固化用例').click();await page.getByRole('status').filter({hasText:'已固化用例：'}).waitFor();
 await page.getByLabel('质量数据集名称',{exact:true}).fill(tag+' 公开合成基线');await button(page,'创建私有数据集').click();await page.getByRole('status').filter({hasText:'当前数据集'}).waitFor();await button(page,'冻结当前数据集').click();await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();
 const dataset=await page.getByLabel('读取质量数据集ID',{exact:true}).inputValue();assert.match(dataset,/^[a-f0-9-]{36}$/);await shot(page,tag+'-frozen');return dataset;
}
async function prepublish(page,id){
 await page.goto(profile.url+'/manage/releases?agent='+id+'&version=1');await page.getByRole('heading',{name:new RegExp('^'+id+'@1 · draft$')}).waitFor();const resourceToken=page.getByLabel('资源发布用户令牌',{exact:true});if(await resourceToken.count())await resourceToken.fill(tokens.alice);
 await button(page,'清空旧引用并准备0%候选').click();await page.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill('human:alice');await button(page,'检查并发布').click();await button(page,'确认执行上述变更').click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();await page.getByRole('heading',{name:new RegExp('^'+id+'@1 · published$')}).waitFor();
}
async function replayAndRelease(page,id,dataset,kind,tag){
 await page.goto(profile.url+'/manage/evaluations?agent='+id+'&version=1');await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
 await page.getByLabel('读取质量数据集ID',{exact:true}).fill(dataset);await button(page,'只读加载数据集').click();await page.getByRole('status').filter({hasText:/当前数据集.*frozen/}).waitFor();await button(page,'读取候选版本信息').click();await page.getByRole('status').filter({hasText:'候选已读取：'+id+' / 1'}).waitFor();
 await button(page,'检查当前版本用例兼容性').click();await page.getByRole('heading',{name:'可复用，仍需回归',exact:true}).waitFor();
 await page.getByLabel('我明确授权执行此冻结数据集的回归',{exact:true}).check();await button(page,'显式启动质量回归').click();
 const deadline=Date.now()+180000;while(Date.now()<deadline){await button(page,'只读核对回归状态').click();const state=page.getByRole('status').filter({hasText:/^回归 /});await state.waitFor();if(/ · COMPLETED ·/.test(await state.innerText()))break;await sleep(100);}
 await button(page,'重新核验质量报告').click();const report=page.getByRole('region',{name:'可信质量报告',exact:true});await report.getByText('当前报告满足本批质量闸门',{exact:true}).waitFor({timeout:180000});
 if(kind==='generation'){const local=report.getByRole('region',{name:'独立本地生成参考一致性回归',exact:true});await local.waitFor();assert.match(await local.innerText(),/选定 1 · 可核验 1 · 通过 1/);assert.match(await local.innerText(),/不证明.*事实正确/);}
 if(kind!=='rag'&&kind!=='generation'){const sources=report.getByRole('region',{name:'工具与附件来源质量回归',exact:true});await sources.waitFor();assert.match(await sources.innerText(),/选定 1 · 可核验 1 · 通过 1/);await sources.getByRole('region',{name:kind==='tools'?'只读工具质量来源':'合成TXT附件质量来源',exact:true}).waitFor();}
 const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);await report.screenshot({path:join(evidence,'shots',tag+'-report.png')});
 await link(page,'返回发布并核验质量引用').click();await page.getByRole('heading',{name:new RegExp('^'+id+'@1 · published$')}).waitFor();const resourceToken=page.getByLabel('资源发布用户令牌',{exact:true});if(await resourceToken.count())await resourceToken.fill(tokens.alice);await button(page,'只读重算评测结果').click();await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();const stored=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})});await stored.getByRole('cell',{name:'100%',exact:true}).waitFor();await stored.screenshot({path:join(evidence,'shots',tag+'-released.png')});return reference;
}
async function readState(page,runId){const end=Date.now()+90000;while(Date.now()<end){await button(page,'读取 Run 与待办卡片').click();const heading=page.getByRole('heading',{name:new RegExp('^'+runId+' ·')});await heading.waitFor();if((await heading.innerText()).startsWith(runId+' · completed ·'))return;await sleep(100);}assert.fail('Run did not complete');}


test('独立本地生成草稿真实UI：配置→未发布新推理→冻结→实际回归→报告与发布',{timeout:360000},()=>scenario('governed-generation',async({page,mark,wire})=>{
 const id='governed-model-'+Date.now();await governedDraft(page,id,'generation');const runId=await realDraft(page,'请原样输出：春天。');
 assert.match(await page.locator('.debug-output').innerText(),/春天/);const trace=await readNative(page);assert.equal(await trace.locator('li').filter({hasText:'rag.retrieved'}).count(),0);
 const requested=trace.locator('li').filter({hasText:'model.request'});await requested.locator('summary').click();assert.match(await requested.innerText(),/local-standalone-generation-v1/);assert.match(await requested.innerText(),/fresh_inference/);
 mark('unpublished_actual_standalone_generation',{agent:id,run_id:runId});await shot(page,'governed-generation-run');
 await link(page,'将此真实隔离Run固化为评测用例').click();const dataset=await freeze(page,id,'generation','governed-generation');
 assert.equal(wire.filter(r=>r.method==='POST'&&/\/publish$/.test(r.path)&&r.status<300).length,0);mark('source_frozen_before_publication',{dataset});
 await prepublish(page,id);const reference=await replayAndRelease(page,id,dataset,'generation','governed-generation');mark('fresh_inference_reference_report_and_release',{reference});
}));

test('合成交互草稿真实UI：先ACK→原Run补充输入→一次续跑完成；另Run取消',{timeout:180000},()=>scenario('governed-interactive',async({page,mark,wire})=>{
 const id='governed-input-'+Date.now();await governedDraft(page,id,'interactive');const runId=await realDraft(page,'!tool request_user_input {"prompt":"请选择合成颜色","schema":{"type":"string"}}');
 const region=page.getByRole('region',{name:'原草稿Run治理',exact:true});await refreshOriginal(page);assert.match(await region.innerText(),/等待本人输入/);await page.getByLabel('原Run补充回答',{exact:true}).fill('蓝色');await originalAction(page,'提交原Run补充输入');
 await region.getByRole('button',{name:'继续原草稿Run一次',exact:true}).waitFor();await originalAction(page,'继续原草稿Run一次');await region.getByText(new RegExp('Run '+runId+' · 已完成')).waitFor();assert.match(await page.locator('.debug-output').innerText(),/蓝色/);
 assert.equal(wire.filter(r=>r.method==='POST'&&r.path==='/v1/runs/'+runId+'/resume'&&r.status<300).length,1);mark('same_private_run_completed_after_explicit_input',{agent:id,run_id:runId});
 const trace=await readNative(page);assert.equal(await trace.locator('li').filter({hasText:'input.provided'}).count(),1);await shot(page,'governed-interactive-complete');
 await governedDraft(page,'governed-cancel-'+Date.now(),'interactive');const cancelId=await realDraft(page,'!tool request_user_input {"prompt":"等待本人取消"}');await originalAction(page,'取消原草稿Run');await page.getByRole('region',{name:'原草稿Run治理',exact:true}).getByText(new RegExp('Run '+cancelId+' · 已取消')).waitFor();mark('second_waiting_private_run_canceled',{run_id:cancelId});await shot(page,'governed-interactive-canceled');
}));

async function decideInApproval(page,runId,approve){
 await page.goto(profile.url+'/manage/approvals?run='+runId);await apply(page,tokens.bob);await page.getByLabel('Run ID',{exact:true}).fill(runId);await button(page,'读取 Run 与待办卡片').click();
 await page.getByRole('heading',{name:new RegExp('^'+runId+' · auth-required ·')}).waitFor();await page.getByRole('region',{name:'持久影响预演',exact:true}).getByText(/服务端已保存预演/).waitFor();
 await button(page,approve?'预览批准':'预览拒绝').click();await button(page,'确认登记一次').click();await button(page,approve?'确认执行已登记批准一次':'确认执行已登记拒绝一次').click();await button(page,'预览本人确认收口').click();await button(page,'确认收口此回执').click();
}
async function restoreDraft(page,url,attemptId){await page.goto(url);await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(tokens.alice);await button(page,'核对调试用户身份').click();await button(page,'读取当前用户调试账本').click();await page.getByLabel('原登记 ID',{exact:true}).fill(attemptId);await button(page,'只读恢复原调试回执').click();}

test('受控合成写工具真实UI：异人批准后同Run执行一次；拒绝后零执行',{timeout:240000},()=>scenario('governed-write',async({page,mark})=>{
 const id='governed-write-'+Date.now();await governedDraft(page,id,'write');const runId=await realDraft(page,'!tool ticket.close_batch {"ids":["T-SYNTHETIC-UI-1"]}'),draftUrl=page.url(),attemptId=await page.getByLabel('原登记 ID',{exact:true}).inputValue();
 const before=await readNative(page);assert.equal(await before.locator('li').filter({hasText:'tool.executed'}).count(),0);assert.match(await page.getByRole('region',{name:'原草稿Run治理',exact:true}).innerText(),/等待另一人员审批/);mark('awaiting_approval_no_execution',{agent:id,run_id:runId});
 await decideInApproval(page,runId,true);await restoreDraft(page,draftUrl,attemptId);await refreshOriginal(page);await originalAction(page,'继续原草稿Run一次');await page.getByRole('region',{name:'原草稿Run治理',exact:true}).getByText(new RegExp('Run '+runId+' · 已完成')).waitFor();
 const done=await readNative(page);assert.equal(await done.locator('li').filter({hasText:'tool.executed'}).count(),1);mark('different_human_approved_same_run_executed_once');await shot(page,'governed-write-complete');
 await governedDraft(page,'governed-reject-'+Date.now(),'write');const rejected=await realDraft(page,'!tool ticket.close_batch {"ids":["T-SYNTHETIC-UI-2"]}'),rejectUrl=page.url(),rejectAttempt=await page.getByLabel('原登记 ID',{exact:true}).inputValue();await decideInApproval(page,rejected,false);await restoreDraft(page,rejectUrl,rejectAttempt);await refreshOriginal(page);await page.getByRole('region',{name:'原草稿Run治理',exact:true}).getByText(new RegExp('Run '+rejected+' · 失败')).waitFor();
 const rejectedTrace=await readNative(page);assert.equal(await rejectedTrace.locator('li').filter({hasText:'tool.executed'}).count(),0);mark('different_human_rejected_zero_execution',{run_id:rejected});await shot(page,'governed-write-rejected');
}));
