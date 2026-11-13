/** UI-only baseline audit: do not replace business actions with API or DB writes. */
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {browser,profile} from '../apps/console-web/tests/browser/support.mjs';
const out=resolve('docs/evidence/r2-mainline-20261106');await mkdir(out+'/shots',{recursive:true});
const engine=await browser(),context=await engine.newContext();await context.addInitScript(()=>localStorage.setItem('console.operator',JSON.stringify({user:'alice',role:'TENANT_ADMIN',tenant:'default'})));
const page=await context.newPage();page.setDefaultTimeout(10000);const id='mainline-baseline-'+Date.now(),writes=[];
page.on('request',request=>{if(!['GET','HEAD','OPTIONS'].includes(request.method()))writes.push({method:request.method(),path:new URL(request.url()).pathname});});
try{
 await page.goto(profile.url+'/manage/builder');await page.getByLabel('Agent 名称',{exact:true}).fill('主线基线核对');await page.getByLabel('Agent ID',{exact:true}).fill(id);await page.getByLabel('所属部门',{exact:true}).fill('本地合成');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByLabel('系统提示词',{exact:true}).fill('合成纯文本助手。');await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('button',{name:'下一步',exact:true}).click();await page.getByRole('button',{name:'保存草稿',exact:true}).click();await page.getByRole('status').filter({hasText:'草稿已保存'}).waitFor();
 await page.getByRole('link',{name:'前往评测与发布',exact:true}).click();await page.getByRole('heading',{name:id+'@1 · draft',exact:true}).waitFor();await page.getByText(/当前使用持久化质量报告/).waitFor();
 await page.getByRole('button',{name:'只读重算评测结果',exact:true}).click();await page.getByRole('heading',{name:/当前策略重算 ·/}).waitFor();await page.getByLabel('灰度比例',{exact:true}).fill('0');await page.getByLabel('灰度白名单（每行或逗号分隔）',{exact:true}).fill('human:alice');
 const blocked=await page.getByRole('button',{name:'检查并发布',exact:true}).isDisabled();await page.getByRole('button',{name:'检查并发布',exact:true}).scrollIntoViewIfNeeded();await page.screenshot({path:out+'/shots/baseline-prepublish-block.png',fullPage:false});
 const result={agent_id:id,profile:'formal1/1',steps:{create_configure_save:'UI_PASS',release_page:'UI_PASS',read_missing_quality:'BLOCKED_EXPECTED',zero_percent_evaluator_pre_release:blocked?'UI_BLOCKED_BY_STALE_EVALUATION':'UI_REACHABLE'},business_writes:writes,next_blockers:['Quality source Run/last_seq and candidate config digest currently require manual handoff'],no_api_or_db_business_substitution:true};await writeFile(out+'/baseline-ui.json',JSON.stringify(result,null,2)+'\n');assert.equal(blocked,true,'baseline should reproduce uncorrected0% button defect');console.log(JSON.stringify(result));
}finally{await context.close();await engine.close();}
