/**
 * 准入拒绝留痕（C-SEL-12 R2 页面可见）：形状/投影/三态文案 + 实际 SFC 渲染。
 *
 * 仅本地合成数据的单元级验证：不连接 Runtime/Console，不产生审计，不证明产品链通过。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile,mkdir,rm,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {moduleUrl} from './support/compile-query-modules.mjs';
const {parseDenialTrail,denialRows,denialViewState}=await import(moduleUrl(new URL('../src/quality-denials.ts',import.meta.url)));

const protocol='quality-admission-denied-v1',action='quality.regression.admission_denied';
const detail={protocol,reason_code:'REVOKED',stage:'start',purpose:'regression_child',tenant_id:'default',subject:'human:alice',
 zero_side_effects:true,zero_execution_side_effects:true,side_effects:'none',catalog_digest:null,
 catalog_digest_unavailable:'admission rejected before any receipt was issued',agent_id:'agent',agent_version:'1',
 request_id:'11111111-1111-4111-8111-111111111111',dataset_id:'22222222-2222-4222-8222-222222222222'};
const envelope=()=>({protocol,action,order:'newest_first',items:[
 {id:2,ts:'2026-11-12T08:00:00+00:00',tenant_id:'default',subject:'human:alice',action,object:'agent:agent@1',result:'denied',detail},
 {id:1,ts:'2026-11-12T07:59:59+00:00',tenant_id:'default',subject:'human:alice',action,object:'agent:agent@1',result:'denied',detail:{...detail,stage:'child',zero_side_effects:false,side_effects:'quality_regression_parent_and_children_rows_only'}}]});

test('协议/动作/条目形状不符一律抛错，绝不返回空列表冒充没有拒绝',()=>{
 assert.equal(parseDenialTrail(envelope()).length,2);
 for(const bad of [null,{},[],{...envelope(),protocol:'other'},{...envelope(),action:'other'},
  {protocol,action},{protocol,action,items:{}},{...envelope(),items:[null]},
  {...envelope(),items:[{...envelope().items[0],id:'2'}]},{...envelope(),items:[{...envelope().items[0],ts:''}]},
  {...envelope(),items:[{...envelope().items[0],object:''}]},{...envelope(),items:[{...envelope().items[0],result:''}]},
  {...envelope(),items:[{...envelope().items[0],detail:'not-json'}]}])assert.throws(()=>parseDenialTrail(bad));
 assert.deepEqual(parseDenialTrail({...envelope(),items:[]}),[]);
});

test('展示投影：时间/对象/原因码/阶段/用途/零副作用逐条可读，未知保持未标注',()=>{
 const rows=denialRows(parseDenialTrail(envelope()));
 assert.deepEqual(rows[0],{key:'2',time:'2026-11-12 08:00:00',object:'agent:agent@1',reason:'REVOKED',
  stage:'启动前置拒绝（零行，无回归记录）',purpose:'质量回归子任务准入',zeroSideEffects:'是（未创建任何行）'});
 assert.equal(rows[1].stage,'子任务派发前拒绝（父/子行已存在，未派发）');
 assert.match(rows[1].zeroSideEffects,/^否/);
 const sparse=denialRows(parseDenialTrail({...envelope(),items:[{id:3,ts:'2026-11-12T08:00:01Z',object:'quality:regression',result:'denied',detail:null}]}));
 assert.deepEqual(sparse[0],{key:'3',time:'2026-11-12 08:00:01',object:'quality:regression',reason:'denied',
  stage:'未标注（保持未知）',purpose:'未标注（保持未知）',zeroSideEffects:'未提供（保持未知，不推断）'});
});

test('三态文案互斥：失败态与无记录态文案不同，未读取不显示为暂无记录',()=>{
 const needed=denialViewState({busy:false,loaded:false,error:'',rowCount:0});
 const empty=denialViewState({busy:false,loaded:true,error:'',rowCount:0});
 const failed=denialViewState({busy:false,loaded:false,error:'HTTP 502：准入拒绝留痕读取失败（读取失败不代表没有拒绝记录）。',rowCount:0});
 const items=denialViewState({busy:false,loaded:true,error:'',rowCount:2});
 assert.deepEqual([needed.kind,empty.kind,failed.kind,items.kind],['need_token','empty','failed','items']);
 assert.match(needed.message,/需令牌读取/);
 assert.match(empty.message,/暂无拒绝记录/);
 assert.match(failed.message,/读取失败/);
 assert.equal(failed.message.includes('暂无拒绝记录'),false);
 assert.equal(needed.message.includes('暂无拒绝记录'),false);
 assert.equal(items.message,'');
 assert.equal(denialViewState({busy:true,loaded:false,error:'',rowCount:0}).kind,'loading');
});

const require=createRequire(new URL('../package.json',import.meta.url));
const {parse,compileScript}=require('vue/compiler-sfc');
const esbuild=createRequire(require.resolve('vite'))('esbuild');
const serverRenderer=createRequire(require.resolve('vue')).resolve('@vue/server-renderer');
const sha=value=>createHash('sha256').update(value).digest('hex');
const tmpDir=new URL('./.tmp/',import.meta.url);
const source=new URL('../src/components/QualityAdmissionDenialsView.vue',import.meta.url);

async function renderActualView(entries){
 await mkdir(tmpDir,{recursive:true});
 const built=await esbuild.build({stdin:{contents:`import C from ${JSON.stringify(source.pathname)};
import {createSSRApp,h} from 'vue';import {renderToString} from ${JSON.stringify(serverRenderer)};
export async function render(props){return await renderToString(createSSRApp({render:()=>h(C,props)}));}`,
  resolveDir:new URL('../',import.meta.url).pathname,loader:'js'},bundle:true,write:false,format:'esm',platform:'node',
  define:{'process.env.NODE_ENV':'"production"'},plugins:[{name:'actual-sfc',setup(build){build.onLoad({filter:/\.vue$/},async args=>{
   const {descriptor}=parse(await readFile(args.path,'utf8'));
   return {contents:compileScript(descriptor,{id:sha(args.path).slice(0,8),inlineTemplate:true}).content,loader:'ts',resolveDir:new URL('.','file://'+args.path).pathname};});}}]});
 const file=new URL('quality-denials-view.mjs',tmpDir);
 await writeFile(file,built.outputFiles[0].text);
 const mod=await import(file.href+'?v='+Date.now());
 const html=[];
 for(const entry of entries)html.push(await mod.render(entry));
 return html;
}

test('实际 SFC 渲染三态：需令牌/暂无记录/读取失败互不混淆，条目态含六列',{timeout:120000},async t=>{
 t.after(async()=>{await rm(tmpDir,{recursive:true,force:true});});
 const target='agent@1',allowed=true;
 const [needToken,empty,failed,items]=await renderActualView([
  {target,allowed,view:denialViewState({busy:false,loaded:false,error:'',rowCount:0}),rows:[]},
  {target,allowed,view:denialViewState({busy:false,loaded:true,error:'',rowCount:0}),rows:[]},
  {target,allowed,view:denialViewState({busy:false,loaded:false,error:'HTTP 502：准入拒绝留痕读取失败（读取失败不代表没有拒绝记录）。',rowCount:0}),rows:[]},
  {target,allowed,view:denialViewState({busy:false,loaded:true,error:'',rowCount:2}),rows:denialRows(parseDenialTrail(envelope()))}]);
 assert.match(needToken,/需令牌读取/);assert.equal(needToken.includes('暂无拒绝记录'),false);
 assert.match(empty,/暂无拒绝记录/);assert.equal(empty.includes('需令牌读取'),false);
 assert.match(failed,/role="alert"/);assert.match(failed,/读取失败/);assert.equal(failed.includes('暂无拒绝记录'),false);
 for(const head of ['时间','对象','原因码','阶段','用途','零副作用'])assert.match(items,new RegExp(head));
 assert.match(items,/agent:agent@1/);assert.match(items,/REVOKED/);assert.match(items,/启动前置拒绝/);assert.match(items,/质量回归子任务准入/);
});
