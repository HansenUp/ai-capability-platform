// R-KB批（B1路）四步向导状态机单测：预览必经（未预览/未确认/预览失效都不能建索引）、步骤放行/回退、
// 模型必选且可用、步骤4就绪前不宣称完成。锚定R-KB-02反例：假预览/静默提交/参数未入版本前置。
import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const mod=await import(moduleUrl(new URL('../src/rag-kb.ts',import.meta.url)));
const {createWizardState,wizardBlocked,wizardBuildGuard,previewMatchesState,bindPreview,wizardUploadsSignature,kbChunkingInput,createKb,defaultWizardChunking}=mod;

const UUID='a0b1c2d3-e4f5-4607-8809-0a1b2c3d4e5f',UUID2='b1c2d3e4-f5a4-4607-8809-0a1b2c3d4e5f';
const upload=(kb_doc_id,filename='a.txt')=>({filename,bytes:100,status:'parsed',kb_doc_id});
const chunking={strategy:'char-fixed',size:512,overlap:64};
// 服务端真实形状：items仅为前limit块样本，完整文档集以document_count表达（QR05）
const previewOf=(uploads,over={})=>({kb_id:UUID,chunking,chunking_version:'kb-chunking-v2-char-fixed512-ov64',total_chunks:uploads.length,document_count:uploads.length,items:uploads.map((u,i)=>({kb_doc_id:u.kb_doc_id,filename:u.filename,ordinal:0,start:0,end:5,text:'退货退款政策',sha256:'a'.repeat(64)})),...over});
/** 走真实向导路径：预览成功即绑定当前上传上下文。 */
const withPreview=(state,preview)=>({...state,preview,previewBinding:bindPreview(state,preview)});
const model={source:'synthetic-feature-hash256',label:'合成',dimensions:256,available:true,fingerprint:'a'.repeat(64)};
const version={kb_id:UUID,version:1,status:'active',chunking,chunking_version:'kb-chunking-v2-char-fixed512-ov64',embedding:{source:'synthetic-feature-hash256',dimensions:256,fingerprint:'a'.repeat(64)},chunk_count:2,index_digest:'a'.repeat(64),documents:[],reason:'initial',created_at:'t'};

test('步骤1：无文档/含失败文件/未入库均阻断；全部解析入库才放行',()=>{
 assert.match(wizardBlocked(createWizardState()).reason,/上传至少一个/);
 const failed=createWizardState();failed.uploads=[{filename:'bad.pdf',bytes:10,status:'failed',error:'格式不支持'}];
 assert.match(wizardBlocked(failed).reason,/失败/);
 const pending=createWizardState();pending.uploads=[{filename:'a.txt',bytes:10,status:'parsed'}];
 assert.match(wizardBlocked(pending).reason,/未完成上传解析/);
 const ok=createWizardState();ok.uploads=[upload(UUID)];
 assert.equal(wizardBlocked(ok),null); // 步骤1条件满足即放行（进入步骤2仍需预览，见下）
});
test('预览必经：未预览→阻断；预览未确认→阻断；确认后放行（步骤2核心不变量）',()=>{
 const state=createWizardState();state.step=2;state.uploads=[upload(UUID)];
 assert.match(wizardBlocked(state).reason,/必须先调用真实切分预览/);
 assert.match(wizardBuildGuard(state),/未预览/);
 state.preview=previewOf(state.uploads);state.previewBinding=bindPreview(state,state.preview);
 assert.match(wizardBlocked(state).reason,/显式确认/);
 assert.match(wizardBuildGuard(state),/未确认/);
 state.previewConfirmed=true;
 assert.equal(wizardBlocked(state),null); // 步骤2放行
 assert.match(wizardBuildGuard(state),/未选模型/); // 建索引守卫仍要求模型（步骤3前置）
 state.model=model;
 assert.equal(wizardBuildGuard(state),null);
});
test('预览失效：切分配置或文档集变化后必须重新预览（旧预览不可用于建索引）',()=>{
 const state=createWizardState();state.step=2;state.uploads=[upload(UUID)];
 state.preview=previewOf(state.uploads);state.previewBinding=bindPreview(state,state.preview);state.previewConfirmed=true;
 assert.equal(previewMatchesState(state,state.preview),true);
 const resized={...state,chunking:{strategy:'paragraph',size:768,overlap:0},preview:{...state.preview,chunking:{strategy:'paragraph',size:768,overlap:0}}};
 assert.equal(previewMatchesState(resized,resized.preview),true); // 预览随配置同步更新则有效
 const changedChunking={...state,chunking:{strategy:'paragraph',size:768,overlap:0}};
 assert.equal(previewMatchesState(changedChunking,state.preview),false); // 配置变而预览旧→失效
 assert.match(wizardBuildGuard({...state,chunking:changedChunking.chunking}),/预览已失效/);
 const addedDocs={...state,uploads:[...state.uploads,upload(UUID2,'b.md')]};
 assert.equal(previewMatchesState(addedDocs,state.preview),false); // 文档集变→失效
 // 删除文档（同一切分/同一服务端计数口径下不能再放行）：必须重新预览
 const twoDocs={...state,uploads:[upload(UUID),upload(UUID2,'b.md')]};
 const twoBound=withPreview(twoDocs,previewOf(twoDocs.uploads));
 assert.equal(previewMatchesState(twoBound,twoBound.preview),true);
 const removedDocs={...twoBound,uploads:[upload(UUID)]};
 assert.equal(previewMatchesState(removedDocs,removedDocs.preview),false);
 assert.match(wizardBuildGuard({...removedDocs,previewConfirmed:true,model}),/预览已失效/);
 // 换预览但不重新绑定：完整集计数与本次上传数矛盾→失效（不得沿用旧绑定放行）
 const swapped={...twoBound,preview:previewOf([upload(UUID2)])};
 assert.equal(previewMatchesState(swapped,swapped.preview),false);
 assert.match(wizardBuildGuard({...swapped,previewConfirmed:true,model}),/预览已失效|未预览/);
});
test('步骤3：未选模型/模型不可用均阻断；步骤4：未就绪不宣称完成',()=>{
 const state=createWizardState();state.step=3;state.uploads=[upload(UUID)];state.preview=previewOf(state.uploads);state.previewBinding=bindPreview(state,state.preview);state.previewConfirmed=true;
 assert.match(wizardBlocked(state).reason,/选择 Embedding 模型/);
 state.model={...model,available:false};
 assert.match(wizardBlocked(state).reason,/不可用/);
 state.model=model;
 assert.equal(wizardBlocked(state),null);
 const step4={...state,step:4,builtVersion:null};
 assert.match(wizardBlocked(step4).reason,/尚未就绪/);
 step4.builtVersion=version;
 assert.equal(wizardBlocked(step4),null);
});
test('建索引守卫组合：任一前置缺失都拒绝（预览→确认→模型→显式建索引链）',()=>{
 const state=createWizardState();state.uploads=[upload(UUID)];
 assert.match(wizardBuildGuard(state),/未预览/);
 state.preview=previewOf(state.uploads);state.previewBinding=bindPreview(state,state.preview);
 assert.match(wizardBuildGuard(state),/未确认/);
 state.previewConfirmed=true;
 assert.match(wizardBuildGuard(state),/未选模型/);
 state.model=model;
 assert.equal(wizardBuildGuard(state),null);
 const failedUpload={...state,uploads:[...state.uploads,{filename:'x.md',bytes:1,status:'failed'}]};
 assert.match(wizardBuildGuard(failedUpload),/步骤1未完成/); // 失败文件未处理不可建索引
});
test('输入校验与创建KB：非法切分/名称在发请求前拒绝；签名覆盖文档集身份',()=>{
 assert.throws(()=>kbChunkingInput({strategy:'char-fixed',size:'1024',overlap:'1024'}),/无效/);
 assert.throws(()=>createKb({request_id:'r',name:'  ',chunking:defaultWizardChunking},ctx0()),/名称/);
 assert.notEqual(wizardUploadsSignature([upload(UUID)]),wizardUploadsSignature([upload(UUID2,'b.md')]));
 function ctx0(){return {token:'t'};}
});
