// KB质量修复批（QR05，B2路）定向反例：向导步骤2预览的"完整文档集"必须来自服务端统计字段
// （`document_count`，runtime/api/rag_kb_v1.py::preview），绝不从前 `limit` 块样本推断。
// 反例锚定：首文档>8块时第二文档不在样本→旧实现永久判"预览失效"，合法多文档流程被冻结；
// 反向也保留守卫：上传集合/内容/切分配置变化、或服务端未给完整集字段时必须判失效/不可判定，不得放行。
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {moduleUrl} from './support/compile-query-modules.mjs';
const mod=await import(moduleUrl(new URL('../src/rag-kb.ts',import.meta.url)));
const {createWizardState,wizardBlocked,wizardBuildGuard,previewMatchesState,previewMismatch,bindPreview,parseKbPreview,wizardUploadsSignature}=mod;

const KB='d9f3defc-84ad-436c-9df4-a7ab94fb32ba';
const DOC_A='8f94de62-f9ef-4094-9d41-601a3c2a10ae',DOC_B='48e288ed-cdf8-4417-b3a8-559d019c2315',DOC_C='229c9fdc-88d5-45d1-b51d-9b2cc428abb9';
const SHA='a'.repeat(64);
const CHUNKING={strategy:'char-fixed',size:512,overlap:64};
const CHUNK_VERSION='kb-chunking-v2-char-fixed512-ov64';
const MODEL={source:'synthetic-feature-hash256',label:'合成',dimensions:256,available:true,fingerprint:SHA};

const upload=(kb_doc_id,bytes=100,filename='policy.txt')=>({filename,bytes,status:'parsed',kb_doc_id});
const chunkOf=(docId,ordinal,filename='policy.txt')=>({kb_doc_id:docId,filename,ordinal,start:ordinal*10,end:ordinal*10+10,text:'x'.repeat(10),sha256:SHA});
// 服务端真实响应形状（docs/evidence/weekly-builder-delivery-20261113/rag-factory/parent-e2e/api/s2-02-preview.json）
const serverPreview=(over={})=>{
 const {dropDocumentCount=false,...fields}=over;
 const body={schema:'kb-chunking-preview-v1',kb_id:KB,chunking:CHUNKING,chunking_version:CHUNK_VERSION,stateless:true,document_count:2,total_chunks:13,items:[],...fields};
 if(dropDocumentCount)delete body.document_count;
 return parseKbPreview(body);
};
const firstLimitSamples=(docId=DOC_A,count=8)=>Array.from({length:count},(_,i)=>chunkOf(docId,i));
const stateWith=(uploads)=>{
 const state=createWizardState();
 state.step=2;state.uploads=uploads;
 return state;
};
/** 走真实向导路径：拿到预览后由向导绑定本次上传上下文（bindPreview）。 */
const bound=(state,preview)=>{
 const next={...state,preview,previewBinding:bindPreview(state,preview)};
 return next;
};

test('QR05反例1：两文档且首文档块数>预览样本上限时，预览必须有效并放行建索引',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 // 服务端只回前8块：首文档12块，因此样本全部来自文档A，文档B不出现在items里
 const preview=serverPreview({document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 assert.equal(preview.document_count,2);
 assert.equal(new Set(preview.items.map(item=>item.kb_doc_id)).size,1,'样本块只覆盖首文档（这正是旧实现失效的场景）');
 const state=bound(stateWith(uploads),preview);
 assert.equal(previewMatchesState(state,preview),true,'完整文档集来自服务端document_count，不得由样本推断');
 assert.equal(previewMismatch(state,preview),null);
 state.previewConfirmed=true;
 assert.equal(wizardBlocked(state),null,'确认后步骤2应放行');
 state.model=MODEL;
 assert.equal(wizardBuildGuard(state),null,'已确认预览+可用模型应允许建索引');
});

test('QR05既有KB重索引：已有文档不在本次uploads中时预览仍有效（不强制重传、不产生重复业务写）',()=>{
 // KB已有A/B两篇，本次只上传新增文档C：服务端完整集=3，本次uploads=1
 const uploads=[upload(DOC_C,200,'guide.txt')];
 const preview=serverPreview({document_count:3,total_chunks:20,items:[chunkOf(DOC_A,0),chunkOf(DOC_B,1,'faq.md'),chunkOf(DOC_C,2,'guide.txt')]});
 const state=bound(stateWith(uploads),preview);
 assert.equal(previewMatchesState(state,preview),true,'已有文档不必重传：完整集以服务端计数为准');
 state.previewConfirmed=true;state.model=MODEL;
 assert.equal(wizardBuildGuard(state),null);
 // 本次新增文档再变（重传得到新kb_doc_id）→ 必须重新预览
 const retried={...state,uploads:[upload(DOC_A,200,'guide.txt')]};
 assert.equal(previewMatchesState(retried,preview),false);
});

test('QR05反例2：上传集合变化（新增/删除文档）后旧预览必须失效（守卫不得放宽）',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 const preview=serverPreview({document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 const state=bound(stateWith(uploads),preview);
 state.previewConfirmed=true;
 assert.equal(previewMatchesState(state,preview),true);
 // 删除一个已上传文档：服务端完整集字段仍是2，但本地绑定集变了
 const removed={...state,uploads:[uploads[0]]};
 assert.equal(previewMatchesState(removed,preview),false);
 assert.match(wizardBlocked({...removed,previewConfirmed:true}).reason,/重新预览/);
 // 新增文档：uploads数(3)超出服务端完整集(2)，服务端口径直接判不一致
 const added={...state,uploads:[...uploads,upload(DOC_C,200,'guide.txt')]};
 assert.equal(previewMatchesState(added,preview),false);
 assert.equal(previewMismatch(added,preview).code,'server-document-set-inconsistent');
 // 新增文档但同时刷新服务端完整集字段到3：仍因本地绑定集变化而失效，必须重新预览
 const fresh=serverPreview({document_count:3,total_chunks:20,items:firstLimitSamples(DOC_A,8)});
 const addedFresh={...added,preview:fresh,previewBinding:bindPreview(added,fresh)};
 assert.equal(previewMatchesState(addedFresh,fresh),true,'重新预览并重新绑定后恢复有效');
 const addedStale={...added,preview:fresh,previewBinding:state.previewBinding};
 assert.equal(previewMatchesState(addedStale,fresh),false,'换预览但沿用旧绑定不得判匹配');
 assert.match(wizardBuildGuard({...addedStale,previewConfirmed:true,model:MODEL}),/重新预览|失效/);
});

test('QR05反例3：文档内容变化（kb_doc_id 或字节数变化）后旧预览必须失效',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 const preview=serverPreview({document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 const state=bound(stateWith(uploads),preview);
 state.previewConfirmed=true;
 const newDocId={...state,uploads:[upload(DOC_C,600,'policy.txt'),uploads[1]]};
 assert.equal(previewMatchesState(newDocId,preview),false,'同内容重传得到新kb_doc_id也算内容变化，必须重新预览');
 const newBytes={...state,uploads:[upload(DOC_A,601,'policy.txt'),uploads[1]]};
 assert.equal(previewMatchesState(newBytes,preview),false,'字节数变化必须重新预览');
 assert.match(wizardBlocked({...newBytes,previewConfirmed:true}).reason,/重新预览/);
});

test('QR05反例4：切分配置变化后旧预览必须失效',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 const preview=serverPreview({document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 const state=bound(stateWith(uploads),preview);
 state.previewConfirmed=true;
 const rechunked={...state,chunking:{strategy:'paragraph',size:768,overlap:0}};
 assert.equal(previewMatchesState(rechunked,preview),false);
 assert.equal(previewMismatch(rechunked,preview).code,'chunking-changed');
 assert.match(wizardBuildGuard({...rechunked,previewConfirmed:true,model:MODEL}),/重新预览|失效/);
});

test('QR05反例5：服务端未提供完整文档集字段时明确不可判定（不得判匹配，不得放行）',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 const preview=serverPreview({dropDocumentCount:true,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 assert.equal(preview.document_count,null,'缺字段如实为null，不猜测');
 const state=bound(stateWith(uploads),preview);
 state.previewConfirmed=true;state.model=MODEL;
 assert.equal(previewMatchesState(state,preview),false,'缺完整文档集=不可判定，不得判匹配');
 assert.equal(previewMismatch(state,preview).code,'server-document-set-missing');
 assert.match(wizardBlocked(state).reason,/完整文档集/);
 assert.match(wizardBuildGuard(state),/完整文档集/);
});

test('QR05：未记录绑定的历史/外部预览按服务端完整集判定；删除/内容变化依赖向导绑定',()=>{
 const uploads=[upload(DOC_A,600,'policy.txt'),upload(DOC_B,300,'faq.md')];
 const preview=serverPreview({document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)});
 const state=stateWith(uploads);
 state.preview=preview; // 未经bindPreview（旧状态/外部调用）
 state.previewConfirmed=true;
 assert.equal(previewMatchesState(state,preview),true,'无绑定时以服务端完整文档集为准（不得因样本集推断而误判失效）');
 assert.equal(previewMismatch(state,preview),null);
 // 有绑定时同一预览仍有效；绑定后删除文档才可被识别（向导真实路径）
 const boundState=bound(stateWith(uploads),preview);
 assert.equal(previewMatchesState(boundState,preview),true);
 assert.equal(previewMismatch({...boundState,uploads:[uploads[0]]},preview).code,'uploads-changed');
 // 预览对象被换掉但沿用旧绑定→按服务端计数矛盾判失效
 const swapped={...stateWith([upload(DOC_C,200,'guide.txt')]),previewBinding:bindPreview(stateWith(uploads),preview),preview};
 assert.equal(previewMatchesState(swapped,swapped.preview),false);
});

test('QR05：预览解析严格校验document_count形状/与样本一致性，total_chunks须覆盖样本块数',()=>{
 const base={schema:'kb-chunking-preview-v1',kb_id:KB,chunking:CHUNKING,chunking_version:CHUNK_VERSION,stateless:true,document_count:2,total_chunks:13,items:firstLimitSamples(DOC_A,8)};
 assert.equal(parseKbPreview(base).document_count,2);
 for(const bad of ['2',2.5,0,9,-1])assert.throws(()=>parseKbPreview({...base,document_count:bad}),/完整文档集|文档集/,'document_count非法形状必拒: '+bad);
 assert.throws(()=>parseKbPreview({...base,document_count:1,items:[chunkOf(DOC_A,0),chunkOf(DOC_B,0)]}),/完整文档集|不一致/,'样本含2个文档但完整集只有1必拒');
 assert.throws(()=>parseKbPreview({...base,total_chunks:2}),/块数/,'样本块数超过total_chunks必拒');
});

test('QR05：向导组件走同一条完整文档集链路（bindPreview+previewMismatch+服务端计数展示）',()=>{
 const view=readFileSync(new URL('../src/components/RagKbIngestWizard.vue',import.meta.url),'utf8');
 for(const marker of ['bindPreview','previewMismatch','previewBinding','document_count'])assert.ok(view.includes(marker),'向导缺少 '+marker);
 assert.match(view,/完整文档集/,'向导须展示服务端完整文档集口径');
 assert.equal(wizardUploadsSignature([upload(DOC_A)]).includes(DOC_A),true);
});
