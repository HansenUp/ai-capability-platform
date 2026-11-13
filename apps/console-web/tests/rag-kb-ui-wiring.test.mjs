// R-KB批（B1路）UI接线回归：KB管理页/四步向导/召回工作台/Builder D8；旧单文档链保留；无假数据常量。
// .vue 源码按字节读取断言（grep 在仓库内对这些文件不可靠，见B1摸底）。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read=p=>readFileSync(new URL(p,import.meta.url),'utf8');

test('路由：/manage/knowledge 仍指向 RagKnowledge.vue，本批不新增路由（页内升级）',()=>{
 const router=read('../src/router.ts');
 assert.match(router,/path: "\/manage\/knowledge", meta: \{domain:"gateway"\}, component: \(\) => import\("\.\/views\/RagKnowledge\.vue"\)/);
 const routes=[...router.matchAll(/path: "(\/manage\/[a-z-]+)"/g)].map(m=>m[1]);
 assert.equal(new Set(routes).size,routes.length,'不得引入重复路由');
});
test('知识库页：双模式Tab（KB工厂+旧单文档RAG08兼容），旧链字节保留，KB经RagKbManager',()=>{
 const page=read('../src/views/RagKnowledge.vue');
 assert.match(page,/RagKbManager/);
 assert.match(page,/知识库（KB工厂）/);assert.match(page,/旧单文档（RAG08兼容）/);
 assert.match(page,/v1\/rag\/documents/); // 旧链API保留
 assert.match(page,/ragMountHref/);assert.match(page,/parseRagIdentity/); // 旧交接与身份链保留
 assert.match(page,/不包装不改写旧文档归属/); // R-KB-11分界显式
});
test('KB管理页组件：列表/详情/版本历史含回滚/授权/重索引走向导；全部经rag-kb adapter',()=>{
 const view=read('../src/components/RagKbManager.vue');
 for(const marker of ['fetchKbList','createKb','fetchKbDetail','fetchKbIndexVersions','rollbackKbIndexVersion','putKbAccess','RagKbIngestWizard','RagKbRecallWorkbench'])assert.ok(view.includes(marker),'缺少 '+marker);
 assert.match(view,/版本历史与回滚/);assert.match(view,/RB01语义/);
 assert.match(view,/文档数/);assert.match(view,/挂载Agent数/);assert.match(view,/当前索引版本/);
 assert.match(view,/未接/); // 三态如实文案
 assert.doesNotMatch(view,/kb_id:\s*['"][a-f0-9-]{36}/,'不得内嵌KB行常量');
 assert.match(view,/不能推断知识库为空/); // 空列表≠未接
});
test('四步向导：预览必经文案+确认勾选+守卫调用；多文件TXT/MD；模型锁定目录指纹',()=>{
 const view=read('../src/components/RagKbIngestWizard.vue');
 for(const marker of ['wizardBuildGuard','previewConfirmed','previewKbChunking','fetchKbEmbeddingModels','buildKbIndexVersion'])assert.ok(view.includes(marker),'缺少 '+marker);
 assert.match(view,/accept="\.txt,\.md/);
 assert.match(view,/未获得服务端真实切分预览前/); // 未预览不建索引文案
 assert.match(view,/锁定指纹/);
 assert.match(view,/逐文件出口，未静默跳过/);
 assert.match(view,/失败不静默跳过/);
 assert.match(view,/上一步/); // 每步可回退
});
test('召回工作台：top-k分数+高亮mark+模式四态+参数面板+保存用例+冻结+跑回归跳既有报告视图',()=>{
 const view=read('../src/components/RagKbRecallWorkbench.vue');
 for(const marker of ['highlightSegments','recallKb','kbEvalCaseInput','createKbEvalSet','editKbEvalSet','freezeKbEvalSet','startKbEvalRegression','kbRegressionHref'])assert.ok(view.includes(marker),'缺少 '+marker);
 assert.match(view,/keyword/);assert.match(view,/vector/);assert.match(view,/hybrid/);assert.match(view,/rerank/);
 assert.match(view,/top-k（1–8）|阈值（0–1）|RRF k/);
 assert.match(view,/<mark/); // 高亮span渲染
 assert.match(view,/保存为测试用例/);
 assert.match(view,/跑质量回归/);
 assert.match(view,/查看既有报告视图/); // 跳既有报告视图
 assert.match(view,/consent/); // 回归显式consent（镜像既有链Start）
 assert.match(view,/不伪造/); // 无命中如实
 assert.match(view,/由服务端拒绝，如实呈现/); // 未冻结回归被拒如实
});
test('Builder D8：第3步知识挂载契约区（✅/❌+服务端原因+修复跳转+预检），旧synthetic_rag链不回归',()=>{
 const builder=read('../src/views/AgentBuilder.vue');
 assert.match(builder,/知识库挂载契约（D8）/);
 for(const marker of ['fetchKbMatchItems','kbFixHref','preflightKbMount','applyKbMount','KB_FIXABLE_CODES'])assert.ok(builder.includes(marker),'缺少 '+marker);
 assert.match(builder,/✅ 可挂载/);assert.match(builder,/❌ 不可挂载/);
 assert.match(builder,/不会以猜测原因冒充服务端判定/);
 assert.match(builder,/bindRag/);assert.match(builder,/synthetic_rag/); // 旧挂载链保留
 assert.match(builder,/前端不可绕过/); // 预检不可绕过声明
});
test('adapter单点与B2终稿占位标注',()=>{
 const adapter=read('../src/rag-kb.ts');
 assert.match(adapter,/TODO\(B2-final\)/);
 assert.match(adapter,/'\/v1\/rag\/kb'/); // 前缀单点
 assert.match(adapter,/404\/405\/501=unavailable|NOT_ROUTED=\[404,405,501\]/);
 for(const component of ['RagKbManager.vue','RagKbIngestWizard.vue','RagKbRecallWorkbench.vue']){
  const source=read('../src/components/'+component);
  assert.ok(source.includes("from '../rag-kb'"),component+' 必须经 rag-kb adapter 单点');
 }
});
