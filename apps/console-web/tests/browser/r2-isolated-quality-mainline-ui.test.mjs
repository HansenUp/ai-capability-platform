/** Product-only business actions; no mocked HTTP, direct API calls or hidden response bodies. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';
import {browser,profile,apply} from './support.mjs';
const evidence=resolve(process.env.R2_ISOLATED_QUALITY_EVIDENCE||'docs/evidence/r2-isolated-quality-20261106');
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
async function plainDraft(page,id,{tools=[],quality=false}={}){
 await page.goto(profile.url+'/manage/builder');
 for(const [label,value] of [['Agent 名称','隔离质量合成助理 '+id],['Agent ID',id],['所属部门','本地合成'],['Owner','alice']])await page.getByLabel(label,{exact:true}).fill(value);
 await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('只处理公开合成输入，调用明确授权的本地只读工具。');await button(page,'下一步').click();
 await page.getByText('高级配置（保留扩展字段）',{exact:true}).click();await page.getByLabel('原始扩展配置 JSON',{exact:true}).fill(JSON.stringify({data_class:'public',tools,skills:[]}));
 if(quality)await page.getByRole('checkbox',{name:'启用本地只读工具质量策略',exact:true}).check();
 await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
}
async function realDraft(page,id,text,{rag=false,tools=false}={}){
 await link(page,'调试此已保存草稿').click();await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(tokens.alice);await button(page,'核对调试用户身份').click();
 await page.getByLabel('草稿执行模式',{exact:true}).selectOption('local_real');await button(page,'读取草稿快照').click();await page.getByText(/快照 [a-f0-9]{64}/).waitFor();
 await page.getByRole('checkbox',{name:'确认使用真实执行器运行此冻结草稿，仅已启用的本地模型与合成工具，不发布',exact:true}).check();
 await page.getByLabel('草稿调试输入',{exact:true}).fill(text);await button(page,'登记草稿试跑（尚未执行）').click();await button(page,'确认本次草稿调试操作').click();
 await button(page,'执行已登记草稿一次').click();await button(page,'确认本次草稿调试操作').click();
 await page.getByRole('status').filter({hasText:'真实隔离Run回执已返回'}).waitFor({timeout:210000});
 await button(page,'读取真实隔离Run来源').click();
 const body=await page.locator('body').innerText(),runId=body.match(/run_[a-f0-9]{20}/)?.[0];assert.ok(runId);
 if(rag){const sources=page.getByRole('region',{name:'本次问答检索来源',exact:true});await sources.waitFor();await sources.getByRole('region',{name:'本次生成式回答',exact:true}).waitFor();assert.match(await sources.innerText(),/(30|三十)个?月/);assert.match(await sources.innerText(),/\[1\]/);}
 if(tools)assert.match(body,/ticket\.get/);
 await button(page,'本人确认调试回执').click();await button(page,'确认本次草稿调试操作').click();
 await link(page,'将此真实隔离Run固化为评测用例').click();await page.getByLabel('质量来源Run ID',{exact:true}).waitFor();assert.equal(new URL(page.url()).searchParams.get('run'),runId);return runId;
}
async function freeze(page,id,kind,tag){
 await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();await button(page,'读取来源Run信息').click();
 await page.getByRole('status').filter({hasText:'来源已读取：'+id+' / 1'}).waitFor();await button(page,'生成脱敏预览').click();await page.getByRole('heading',{name:'2 · 核对将保存的内容',exact:true}).waitFor();
 if(kind==='tools')await page.getByRole('region',{name:'只读工具质量来源',exact:true}).waitFor();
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
 if(kind!=='rag'){const sources=report.getByRole('region',{name:'工具与附件来源质量回归',exact:true});await sources.waitFor();assert.match(await sources.innerText(),/选定 1 · 可核验 1 · 通过 1/);await sources.getByRole('region',{name:kind==='tools'?'只读工具质量来源':'合成TXT附件质量来源',exact:true}).waitFor();}
 const reference=(await report.innerText()).match(/quality:[a-f0-9-]{36}/)?.[0];assert.ok(reference);await report.screenshot({path:join(evidence,'shots',tag+'-report.png')});
 await link(page,'返回发布并核验质量引用').click();await page.getByRole('heading',{name:new RegExp('^'+id+'@1 · published$')}).waitFor();const resourceToken=page.getByLabel('资源发布用户令牌',{exact:true});if(await resourceToken.count())await resourceToken.fill(tokens.alice);await button(page,'只读重算评测结果').click();await page.getByRole('heading',{name:'当前策略重算 · passed',exact:true}).waitFor();
 await page.getByLabel('灰度比例',{exact:true}).fill('100');await button(page,'检查并调整灰度').click();await button(page,'确认执行上述变更').click();await page.getByRole('status').filter({hasText:'操作成功'}).waitFor();const stored=page.getByRole('row').filter({has:page.getByRole('cell',{name:id,exact:true})});await stored.getByRole('cell',{name:'100%',exact:true}).waitFor();await stored.screenshot({path:join(evidence,'shots',tag+'-released.png')});return reference;
}
async function readState(page,runId){const end=Date.now()+90000;while(Date.now()<end){await button(page,'读取 Run 与待办卡片').click();const heading=page.getByRole('heading',{name:new RegExp('^'+runId+' ·')});await heading.waitFor();if((await heading.innerText()).startsWith(runId+' · completed ·'))return;await sleep(100);}assert.fail('Run did not complete');}

test('真实未发布生成式RAG草稿→来源固化冻结→0%正式候选→实际回归与放量',{timeout:600000},()=>scenario('isolated-generative',async({page,mark,wire})=>{
 const suffix=Date.now(),id='isolated-rag-'+suffix,filename='isolated-policy-'+suffix+'.txt';await page.goto(profile.url+'/manage/knowledge');await page.getByLabel('RAG用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用知识库身份').click();
 const warranty='设备保修期限为30个月。保修期内可免费维修。',content=warranty+' '.repeat(512-warranty.length)+'今天天气晴朗适合郊游。';
 await page.getByLabel('合成TXT文档',{exact:true}).setInputFiles({name:filename,mimeType:'text/plain',buffer:Buffer.from(content)});await page.getByLabel('我确认仅上传本地合成文档',{exact:true}).check();await button(page,'上传并解析索引').click();await page.getByRole('region',{name:'当前知识索引',exact:true}).waitFor();
 await button(page,'读取本地预训练模型').click();await page.getByRole('status').filter({hasText:'本地预训练模型可用'}).waitFor();await button(page,'显式构建预训练索引').click();await page.getByRole('status').filter({hasText:'固定预训练索引已构建'}).waitFor();
 await page.getByLabel('知识回答方式',{exact:true}).selectOption('generative');await button(page,'读取本地生成模型').click();await page.getByRole('status').filter({hasText:'本地生成模型可用'}).waitFor();await page.getByLabel('检索问题',{exact:true}).fill('设备的保修期限是多久？');await button(page,'检索知识').click();await page.getByRole('heading',{name:'命中相关知识',exact:true}).waitFor();
 await link(page,'前往Agent配置并挂载').click();for(const [label,value] of [['Agent 名称','真实隔离RAG'],['Agent ID',id],['所属部门','本地合成'],['Owner','alice']])await page.getByLabel(label,{exact:true}).fill(value);
 await button(page,'下一步').click();await page.getByLabel('系统提示词',{exact:true}).fill('请简洁回答，只依据给定资料并标注编号引用。');await button(page,'下一步').click();await page.getByLabel('目录用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'核验知识库传入版本').click();await page.getByLabel('RAG文档索引',{exact:true}).waitFor();await button(page,'应用所选RAG索引挂载').click();await page.getByText('已在表单绑定固定RAG索引并显式关闭工具/Skill；请保存草稿。',{exact:true}).waitFor();await button(page,'下一步').click();await button(page,'保存草稿').click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
 const runId=await realDraft(page,id,'设备的保修期限是多久？',{rag:true});mark('unpublished_real_generation',{agent:id,run_id:runId});
 const dataset=await freeze(page,id,'rag','isolated-rag');assert.equal(wire.filter(r=>r.method==='POST'&&/\/publish$/.test(r.path)&&r.status<300).length,0);mark('captured_frozen_before_any_publication',{dataset});
 await prepublish(page,id);const reference=await replayAndRelease(page,id,dataset,'rag','isolated-rag');mark('real_regression_and_release',{reference});
}));

test('真实只读工具草稿→工具来源冻结→新broker调用回归→来源报告与发布',{timeout:240000},()=>scenario('isolated-tools',async({page,mark,wire})=>{
 const id='isolated-tool-'+Date.now();await plainDraft(page,id,{tools:['ticket.get'],quality:true});const runId=await realDraft(page,id,'!tool ticket.get {"id":"SYNTHETIC-1"}',{tools:true});mark('unpublished_actual_readonly_broker',{agent:id,run_id:runId});
 const dataset=await freeze(page,id,'tools','isolated-tools');assert.equal(wire.filter(r=>r.method==='POST'&&/\/publish$/.test(r.path)&&r.status<300).length,0);mark('tool_source_frozen_before_publish',{dataset});await prepublish(page,id);const reference=await replayAndRelease(page,id,dataset,'tools','isolated-tools');mark('actual_tool_child_regression_and_release',{reference});
 await plainDraft(page,'isolated-write-'+Date.now(),{tools:['ticket.close_batch']});await link(page,'调试此已保存草稿').click();await page.getByLabel('草稿调试用户令牌',{exact:true}).fill(tokens.alice);await button(page,'核对调试用户身份').click();await page.getByLabel('草稿执行模式',{exact:true}).selectOption('local_real');await page.getByRole('region',{name:'草稿执行范围',exact:true}).waitFor();assert.equal(await button(page,'登记草稿试跑（尚未执行）').isDisabled(),true);mark('write_tool_draft_rejected_before_registration');
}));

test('真实合成TXT上传→来源固化冻结→同正文实际子Run→来源质量报告与发布',{timeout:240000},()=>scenario('isolated-attachments',async({page,mark})=>{
 const suffix=Date.now(),id='attachment-quality-'+suffix,filename='quality-'+suffix+'.txt',text='本地合成设备保修期限为二十四个月。';await plainDraft(page,id);await link(page,'前往评测与发布').click();await prepublish(page,id);await link(page,'试跑此正式候选版本').click();await apply(page,tokens.alice);await button(page,'使用发布页 Agent（不创建任务）').click();
 await button(page,'开始新会话（尚未写入）').click();await page.getByLabel('选择合成txt附件',{exact:true}).setInputFiles({name:filename,mimeType:'text/plain',buffer:Buffer.from(text)});await button(page,'扫描合成附件').click();await page.getByLabel('附件状态',{exact:true}).filter({hasText:'合成扫描通过'}).waitFor();await page.getByLabel('消息',{exact:true}).fill('请读取本次合成附件。');await button(page,'登记新 Run（尚未创建）').click();await button(page,'确认执行已登记创建一次').click();await button(page,'预览本人确认收口').waitFor();
 const runId=await page.getByLabel('Run ID',{exact:true}).inputValue();await button(page,'预览本人确认收口').click();await button(page,'确认收口此回执').click();await readState(page,runId);mark('actual_txt_upload_run',{agent:id,run_id:runId,filename});await link(page,'将此正式Run固化为评测用例').click();const dataset=await freeze(page,id,'attachments','isolated-attachments');const reference=await replayAndRelease(page,id,dataset,'attachments','isolated-attachments');mark('same_attachment_input_child_and_release',{dataset,reference});
}));
