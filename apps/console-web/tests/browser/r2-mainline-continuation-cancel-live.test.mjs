/** Real recovery UI over explicitly initialized interrupted synthetic ledgers.
 * Ledger setup is not evidence for the business creation/capture workflow. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {resolve,join} from 'node:path';
import {browser,profile} from './support.mjs';
const evidence=resolve(process.env.R2_CONTINUATION_EVIDENCE||'docs/evidence/r2-mainline-continuation-20261107/recovery-ui');
const fixtures=JSON.parse(await readFile(resolve(evidence,'../recovery-fixture.json'),'utf8')).items;
let engine,tokens;
before(async()=>{engine=await browser();tokens=JSON.parse(await readFile(profile.tokens,'utf8'));await mkdir(evidence,{recursive:true});});
after(async()=>engine?.close());
const button=(page,name)=>page.getByRole('button',{name,exact:true});
for(const item of fixtures)test('真实恢复UI：合成中断账本 '+item.mode+' 显式取消并核对 '+item.expected_status,async()=>{
 const context=await engine.newContext(),page=await context.newPage();page.setDefaultTimeout(10000);const writes=[];
 page.on('request',request=>{const url=new URL(request.url());if(url.pathname.startsWith('/v1/quality/')&&request.method()!=='GET')writes.push({method:request.method(),path:url.pathname});});
 try{
  await page.goto(profile.url+'/manage/evaluations');
  await page.getByLabel('质量链用户访问令牌',{exact:true}).fill(tokens.alice);await button(page,'应用质量链身份并清空旧数据').click();
  await page.getByLabel('质量回归ID',{exact:true}).fill(item.regression_id);await button(page,'只读核对回归状态').click();
  await page.getByRole('region',{name:'本次质量回归取消与恢复',exact:true}).waitFor();
  await button(page,'取消本次质量回归').click();assert.equal(writes.length,0);
  await button(page,'确认取消本次质量回归').click();
  await page.getByRole('status').filter({hasText:' · '+item.expected_status+' · '}).waitFor();
  await button(page,'只读核对回归状态').click();await page.getByRole('status').filter({hasText:' · '+item.expected_status+' · '}).waitFor();
  assert.deepEqual(writes,[{method:'POST',path:'/v1/quality/regressions/'+item.regression_id+'/cancel'}]);
  assert.equal(await page.getByRole('link',{name:'返回发布并核验质量引用',exact:true}).count(),0);
  if(item.expected_status==='CANCELLED')assert.equal(await button(page,'取消本次质量回归').count(),0);
  else assert.equal(await button(page,'取消本次质量回归').count(),1);
  await page.screenshot({path:join(evidence,'cancel-'+item.mode+'.png'),fullPage:false});
  await writeFile(join(evidence,'cancel-'+item.mode+'.json'),JSON.stringify({scope:'Real recovery UI only; interrupted ledger initialized by synthetic fixture',mode:item.mode,status:item.expected_status,writes},null,2)+'\n');
 }finally{await context.close();}
});
