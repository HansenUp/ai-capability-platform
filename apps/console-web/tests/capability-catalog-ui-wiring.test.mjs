// C1/C2 UI接线回归：唯一新增路由、侧栏目录入口、Builder第3步目录化（无白名单直渲染）、目录页三Tab与真实API引用。
// .vue 源码按字节读取断言（grep在仓库内对这些文件不可靠，见B1摸底）。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read=p=>readFileSync(new URL(p,import.meta.url),'utf8');

test('路由：/manage/capabilities 为本批唯一新增路由并挂在gateway域',()=>{
 const router=read('../src/router.ts');
 const matches=[...router.matchAll(/"\/manage\/[a-z-]+"/g)].map(m=>m[0]);
 assert.equal(matches.filter(v=>v==='"\/manage\/capabilities"').length,1);
 assert.match(router,/path: "\/manage\/capabilities", meta: \{domain:"gateway"\}/);
});
test('侧栏：能力网关域"能力目录"模块 available 并指向新页',()=>{
 const nav=read('../src/design-navigation.ts');
 const start=nav.indexOf('"id": "catalog"');
 assert.ok(start>0,'catalog模块必须保留');
 const block=nav.slice(start,nav.indexOf('},',start));
 assert.match(block,/"to": "\/manage\/capabilities"/);
 assert.match(block,/"available": true/);
 assert.doesNotMatch(block,/design-scope\?domain=gateway&module=catalog/,'不得再指向占位页');
});
test('Builder第3步：selected清单不再直渲染固定白名单，改为目录读取+显式fallback标注',()=>{
 const builder=read('../src/views/AgentBuilder.vue');
 assert.doesNotMatch(builder,/v-for="tool in SELECTED_EXECUTION_TOOLS"/,'白名单不得再冒充可选目录直渲染');
 assert.match(builder,/loadSelectedCatalog/);
 assert.match(builder,/selectedChoice\.source==='catalog'/);
 assert.match(builder,/fallback-whitelist|能力目录不可达/,'fallback必须带UI标注');
 assert.match(builder,/不以首版白名单冒充目录/);
 assert.match(builder,/fetchSelectableCatalogTools/);
});
test('目录页：三Tab组件聚合，全部经adapter真实API，无内嵌目录行常量',()=>{
 const view=read('../src/views/CapabilityCatalog.vue');
 for(const name of ['CapabilityCatalogTools','CapabilityCatalogSkills','CapabilityCatalogKnowledge'])assert.ok(view.includes(name),'缺少Tab组件 '+name);
 const tools=read('../src/components/CapabilityCatalogTools.vue');
 assert.match(tools,/registerMcpServer|fetchCapabilityCatalog/);
 assert.match(tools,/putAgentBinding/,'绑定授权动作必须存在（ADMIN）');
 assert.match(tools,/TODO\(B2-contract\)|B2 契约/,'B2契约占位须显式标注');
 assert.doesNotMatch(tools,/ticket\.get|ticket\.search/,'目录页不得内嵌工具常量行');
 const skills=read('../src/components/CapabilityCatalogSkills.vue');
 assert.match(skills,/\/skills/);assert.match(skills,/\/manage\/skills/,'录入/审核跳既有S9页');
 const knowledge=read('../src/components/CapabilityCatalogKnowledge.vue');
 assert.match(knowledge,/\/v1\/rag\/documents/);assert.match(knowledge,/\/manage\/knowledge/,'知识入口跳既有页，不重建');
});
test('Skills审核页：multipart录入入口存在且经adapter（tgz+提交人令牌）',()=>{
 const page=read('../src/views/Skills.vue');
 assert.match(page,/submitSkillPackage/);
 assert.match(page,/type="file"[^>]*accept="\.tgz/);
 assert.match(page,/提交人用户令牌/);
});
