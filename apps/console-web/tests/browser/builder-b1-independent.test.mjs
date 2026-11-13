/** Real save with only its HTTP response dropped; no fake state or business seeding. */
import {after,before,test} from 'node:test';
import assert from 'node:assert/strict';
import {browser,profile} from './support.mjs';
let engine;
before(async()=>engine=await browser());
after(async()=>engine?.close());

test('独立真实UI：保存已提交但响应丢失，只读回执恢复且没有第二次写入',async()=>{
 const context=await engine.newContext();
 const op={user:'alice',role:'ADMIN',tenant:'b1-independent-'+Date.now()};
 await context.addInitScript(value=>localStorage.setItem('console.operator',JSON.stringify(value)),op);
 const page=await context.newPage();page.setDefaultTimeout(12000);page.on('dialog',dialog=>dialog.accept());
 let confirms=0,committedStatus;
 try{
  await page.goto(profile.url+'/manage/builder-assistant');
  const id='response-loss-'+Date.now();
  await page.getByLabel('Agent ID',{exact:true}).fill(id);
  await page.getByLabel('版本',{exact:true}).fill('1');
  await page.getByRole('button',{name:'创建搭建会话',exact:true}).click();
  await page.getByLabel('当前搭建会话',{exact:true}).getByRole('heading',{name:id+' · 1',exact:true}).waitFor();
  await page.getByLabel('需求说明',{exact:true}).fill('明确保存合成草稿，验证丢回执恢复');
  await page.getByLabel('系统提示词',{exact:true}).fill('只回答公开合成问题。');
  await page.getByText('高级配置：完整保留未修改字段',{exact:true}).click();
  await page.getByLabel('高级配置 JSON',{exact:true}).fill(JSON.stringify({presentation:{name:'独立恢复草稿',department:'合成测试',owner:'alice'},x_extension:{preserve:true}}));
  await page.getByRole('button',{name:'生成待确认提案',exact:true}).click();
  await page.getByRole('heading',{name:'待确认差异',exact:true}).waitFor();
  await page.route('**/console/builder/sessions/*/actions/*/confirm',async route=>{
   confirms++;
   const response=await route.fetch();
   committedStatus=response.status();
   assert.equal(committedStatus,200,'the real backend must commit before dropping its response');
   await route.abort('failed');
  });
  await page.getByRole('button',{name:'确认保存草稿',exact:true}).click();
  await page.getByRole('heading',{name:'操作结果待核对',exact:true}).waitFor();
  assert.equal(confirms,1);assert.equal(committedStatus,200);
  await page.getByRole('button',{name:'只读核对未知操作',exact:true}).click();
  await page.getByText('已从持久回执确认保存完成，没有重复提交。',{exact:true}).waitFor();
  const saved=page.getByLabel('实际保存结果',{exact:true});await saved.waitFor();
  assert.match(await saved.innerText(),/revision 1/);
  assert.equal(confirms,1);
  await page.reload();await saved.waitFor();assert.match(await saved.innerText(),/revision 1/);
  assert.equal(confirms,1);
  await page.getByRole('link',{name:'在四步表单中打开草稿',exact:true}).click();
  await page.waitForFunction(expected=>[...document.querySelectorAll('label')].find(l=>l.textContent.trim()==='Agent ID')?.querySelector('input')?.value===expected,id);
  assert.equal(await page.getByLabel('Agent ID',{exact:true}).inputValue(),id);
  await page.getByRole('button',{name:/2\s*人设与模型/}).click();
  assert.equal(await page.getByLabel('系统提示词',{exact:true}).inputValue(),'只回答公开合成问题。');
 }finally{await context.close();}
});
