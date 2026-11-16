<!-- R-KB批（B1路）四步摄取向导：多文件上传(TXT/MD)→切分配置+真实预览（未预览/未确认不建索引）→
     Embedding模型选择（锁定目录+维度+指纹）→建不可变索引版本→就绪。状态机=src/rag-kb.ts 纯函数（可单测）；
     全部API经 rag-kb.ts 单点；三态如实（未接=无数据），无假预览、无前端打分。
     QR02：令牌（身份）或目标KB变化即递增代次、中止在途请求并清空向导进度；迟到响应由代次栅栏丢弃，
     写结果未知时如实上报父级台账（不重发、不当未发生）。 -->
<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import {bindPreview,buildKbIndexVersion,createKbGenerationFence,createWizardState,defaultWizardChunking,fetchKbEmbeddingModels,kbChunkingInput,kbFenced,previewKbChunking,previewMismatch,uploadKbDocument,wizardBlocked,wizardBuildGuard,wizardStepLabels,wizardUploadsSignature,type KbEmbeddingModel,type KbIndexVersion,type KbPreview,type KbSummary,type PreviewBinding,type WizardState} from '../rag-kb';

interface UploadRow{filename:string;bytes:number;status:'parsed'|'failed';error?:string;kb_doc_id?:string;decoded?:string;pending:boolean}
const props=defineProps<{token:string;kb:KbSummary}>();
const emit=defineEmits<{(e:'version-built',version:KbIndexVersion):void;(e:'write-start',payload:{request_id:string;kind:'upload'|'build-index';target:string;detail:string}):void;(e:'write-settled',payload:{request_id:string;outcome:'known'|'unknown'}):void}>();
const step=ref<1|2|3|4>(1),uploads=ref<UploadRow[]>([]);
const chunking=ref(defaultWizardChunking);
const chunkingForm=ref({strategy:defaultWizardChunking.strategy as string,size:String(defaultWizardChunking.size),overlap:String(defaultWizardChunking.overlap)});
const preview=ref<KbPreview|null>(null),previewBinding=ref<PreviewBinding|null>(null),previewConfirmed=ref(false),model=ref<KbEmbeddingModel|null>(null);
const models=ref<KbEmbeddingModel[]|null>(null),built=ref<KbIndexVersion|null>(null);
const busy=ref(false),error=ref(''),message=ref('');
const labels=wizardStepLabels();
const state=computed<WizardState>(()=>({step:step.value,uploads:uploads.value,chunking:chunking.value,preview:preview.value,previewBinding:previewBinding.value,previewConfirmed:previewConfirmed.value,model:model.value,builtVersion:built.value}));
const blocked=computed(()=>wizardBlocked(state.value));
const buildGuard=computed(()=>wizardBuildGuard(state.value));
// 预览与当前文档集/切分配置的差异：完整文档集只认服务端 document_count，缺失即不可判定（不判匹配）。
const previewIssue=computed(()=>previewMismatch(state.value,preview.value));
const pendingOf=(upload:UploadRow):boolean=>upload.pending;
// 身份代次栅栏：token（租户载体）或KB目标变化即中止在途预览/上传/建索引并清空向导进度。
const fence=createKbGenerationFence(props.token);
const staleNotice='身份或目标已变化：本次结果已丢弃，未采用、未重发；请按当前身份重新开始。';
function reset(){step.value=1;uploads.value=[];chunking.value=defaultWizardChunking;chunkingForm.value={strategy:defaultWizardChunking.strategy,size:String(defaultWizardChunking.size),overlap:String(defaultWizardChunking.overlap)};preview.value=null;previewBinding.value=null;previewConfirmed.value=false;model.value=null;models.value=null;built.value=null;busy.value=false;error.value='';message.value='';}
watch(()=>props.token,next=>{if(fence.updateIdentity(next))reset();},{flush:'sync'});
watch(()=>props.kb.kb_id,next=>{fence.updateTarget(next);reset();});
onBeforeUnmount(()=>{fence.dispose();});
watch(()=>wizardUploadsSignature(uploads.value),()=>{previewConfirmed.value=false;});
watch(chunkingForm,()=>{try{const next=kbChunkingInput(chunkingForm.value);if(JSON.stringify(next)!==JSON.stringify(chunking.value)){chunking.value=next;previewConfirmed.value=false;}}catch{/* 表单未合法时保留旧配置，提交前再校验 */}},{deep:true});
async function decode(file:File):Promise<string>{
 if(!/\.(txt|md)$/i.test(file.name)||/[\\/\x00-\x1f]/.test(file.name)||file.name.length>128||file.size<1||file.size>65536)throw new Error('仅支持不超过64 KiB的 .txt/.md 文件且文件名合法');
 const text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
 if(!text.trim()||text.includes('\0'))throw new Error('文档必须为非空UTF-8文本且不含NUL');
 return text;
}
async function chooseFiles(event:Event){
 const files=[...((event.target as HTMLInputElement).files??[])];
 (event.target as HTMLInputElement).value='';
 if(!files.length)return;
 error.value='';message.value='';
 for(const file of files)uploads.value=[...uploads.value,{filename:file.name,bytes:file.size,status:'parsed',pending:false}];
 // 客户端只做编码/大小前置校验（失败即逐文件出口）；入库解析状态以服务端回执为准。
 for(const file of files){
  const row=uploads.value.find(upload=>upload.filename===file.name&&!upload.kb_doc_id&&upload.status==='parsed'&&!upload.pending&&upload.decoded===undefined);
  if(!row)continue;
  try{row.decoded=await decode(file);}
  catch(e){row.status='failed';row.error=e instanceof Error?e.message:'文件读取失败';}
 }
}
const uploading=computed(()=>uploads.value.some(upload=>upload.pending));
async function uploadAll(){
 if(busy.value||uploading.value)return;
 busy.value=true;error.value='';message.value='';
 for(const upload of uploads.value){
  if(upload.status!=='parsed'||upload.kb_doc_id||upload.decoded===undefined)continue;
  const content=upload.decoded;
  upload.pending=true;
  const requestId=crypto.randomUUID();
  emit('write-start',{request_id:requestId,kind:'upload',target:props.kb.kb_id,detail:'上传文档 '+upload.filename});
  const read=await kbFenced(fence,({token,signal})=>uploadKbDocument(props.kb.kb_id,{request_id:requestId,filename:upload.filename,content,format:/\.md$/i.test(upload.filename)?'md':'txt'},{token,signal}));
  upload.pending=false;
  if(read.kind==='stale'){emit('write-settled',{request_id:requestId,outcome:'unknown'});busy.value=false;error.value=staleNotice;return;}
  emit('write-settled',{request_id:requestId,outcome:'known'});
  if(read.kind==='ok'){upload.kb_doc_id=read.value.kb_doc_id;}
  else{upload.status='failed';upload.error=read.message;}
 }
 busy.value=false;
 const failed=uploads.value.filter(upload=>upload.status==='failed');
 if(failed.length)error.value='存在上传失败文件（逐文件出口，未静默跳过）：'+failed.map(upload=>upload.filename).join('、');
 else message.value='全部文件已上传并完成服务端解析。';
}
function removeUpload(filename:string){uploads.value=uploads.value.filter(upload=>upload.filename!==filename);}
async function runPreview(){
 if(busy.value)return;
 try{chunking.value=kbChunkingInput(chunkingForm.value);}catch(e){error.value=String(e);return;}
 busy.value=true;error.value='';message.value='';
 const read=await kbFenced(fence,({token,signal})=>previewKbChunking(props.kb.kb_id,chunking.value,{token,signal}));
 if(read.kind==='stale'){busy.value=false;return;} // 迟到预览不得回填到新身份/新目标
 busy.value=false;
 if(read.kind!=='ok'){error.value=read.message;preview.value=null;previewBinding.value=null;previewConfirmed.value=false;return;}
 preview.value=read.value;
 // 完整文档集来自服务端 document_count；同时绑定本次上传上下文，供后续变化判定（不从样本块推断）。
 previewBinding.value=bindPreview(state.value,read.value);
 previewConfirmed.value=false;
 message.value=read.value.document_count===null
  ?'已获取服务端真实切分预览（共'+read.value.total_chunks+'块，样本前'+read.value.items.length+'块），但响应未提供完整文档集计数：本次不可判定，不能继续。'
  :'已获取服务端真实切分预览（完整文档集'+read.value.document_count+'篇，共'+read.value.total_chunks+'块，样本前'+read.value.items.length+'块）；确认后方可建索引。';
}
async function loadModels(){
 if(busy.value)return;
 busy.value=true;error.value='';
 const read=await kbFenced(fence,({token,signal})=>fetchKbEmbeddingModels({token,signal}));
 if(read.kind==='stale'){busy.value=false;return;}
 busy.value=false;
 if(read.kind!=='ok'){error.value=read.message;return;}
 models.value=read.value;
}
async function buildIndex(){
 if(busy.value)return;
 const guard=wizardBuildGuard(state.value);
 if(guard){error.value=guard;return;}
 const chosen=model.value!;
 busy.value=true;error.value='';message.value='';
 const requestId=crypto.randomUUID();
 const target=props.kb.kb_id;
 emit('write-start',{request_id:requestId,kind:'build-index',target,detail:'按已确认预览建索引版本'});
 const read=await kbFenced(fence,({token,signal})=>buildKbIndexVersion(target,{request_id:requestId,expected_kb_revision:props.kb.revision,chunking:chunking.value,embedding_source:chosen.source,...(chosen.models?{neural_models:chosen.models}:{})},{token,signal}));
 if(read.kind==='stale'){emit('write-settled',{request_id:requestId,outcome:'unknown'});busy.value=false;error.value=staleNotice;return;}
 emit('write-settled',{request_id:requestId,outcome:'known'});
 busy.value=false;
 if(read.kind!=='ok'){error.value=read.message;return;}
 built.value=read.value;
 emit('version-built',read.value);
 message.value='索引版本 v'+read.value.version+' 已就绪（不可变；digest '+read.value.index_digest.slice(0,12)+'…）。可进入召回测试工作台。';
}
function goBack(){if(step.value>1){step.value=(step.value-1) as 1|2|3;error.value='';}}
function goNext(){
 if(step.value===4)return;
 const gate=wizardBlocked(state.value);
 if(gate){error.value=gate.reason;return;}
 step.value=(step.value+1) as 2|3|4;error.value='';
}
</script>
<template>
 <section class="panel" aria-label="四步摄取向导">
  <div class="section-heading"><h3>四步摄取向导 · {{props.kb.name}}</h3><button type="button" @click="reset">重置向导</button></div>
  <ol class="kb-wizard-steps" aria-label="向导步骤"><li v-for="(label,index) in labels" :key="label" :aria-current="step===index+1?'step':undefined" :class="{'is-active':step===index+1}">{{label}}</li></ol>
  <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="message" role="status">{{message}}</p>
  <fieldset :disabled="busy">
   <template v-if="step===1">
    <h4>1 · 上传文档（TXT/MD，逐文件校验与解析状态）</h4>
    <label>选择一个或多个文件<input type="file" accept=".txt,.md,text/plain,text/markdown" multiple @change="chooseFiles" /></label>
    <div v-if="uploads.length" class="table-scroll" tabindex="0"><table><thead><tr><th>文件</th><th>大小</th><th>状态</th><th>操作</th></tr></thead><tbody>
     <tr v-for="upload in uploads" :key="upload.filename"><td>{{upload.filename}}</td><td>{{upload.bytes}} B</td>
      <td><span :class="['badge',upload.status==='failed'?'warning':'']">{{pendingOf(upload)?'上传中':upload.status==='failed'?('失败：'+(upload.error??'未知')):upload.kb_doc_id?'已解析入库':'待上传'}}</span></td>
      <td><button type="button" @click="removeUpload(upload.filename)">移除</button></td></tr>
    </tbody></table></div>
    <button class="primary" type="button" :disabled="busy||uploading" @click="uploadAll">上传全部待传文件</button>
    <p class="muted">客户端仅做编码/大小前置校验；解析状态以服务端逐文件回执为准，失败不静默跳过。</p>
   </template>
   <template v-if="step===2">
    <h4>2 · 切分配置与真实预览</h4>
    <div class="form-grid">
     <label>切分策略<select v-model="chunkingForm.strategy"><option value="char-fixed">固定长度窗口</option><option value="paragraph">段落感知合并</option></select></label>
     <label>块大小（128–1024字符）<input v-model="chunkingForm.size" type="number" min="128" max="1024" /></label>
     <label>重叠（≥0 且小于块大小）<input v-model="chunkingForm.overlap" type="number" min="0" max="512" /></label>
    </div>
    <button type="button" :disabled="busy" @click="runPreview">调取服务端真实切分预览</button>
    <p v-if="preview&&previewIssue" role="alert" class="error">原预览不可用：{{previewIssue.reason}}。</p>
    <section v-if="preview&&!previewIssue" aria-label="切分预览面板" class="citation">
     <p>切分版本标识 {{preview.chunking_version}} · 服务端完整文档集 {{preview.document_count}} 篇 · 共 {{preview.total_chunks}} 块（样本仅展示前 {{preview.items.length}} 块，边界/sha256由服务端计算；完整文档集以服务端计数为准，不由样本推断）</p>
     <label class="check"><input v-model="previewConfirmed" type="checkbox" />我已核对服务端完整文档集与以下真实预览块，确认按此配置建索引</label>
     <details v-for="chunk in preview.items" :key="chunk.kb_doc_id+':'+chunk.ordinal">
      <summary>{{chunk.filename}} · 块{{chunk.ordinal}} · 字符{{chunk.start}}–{{chunk.end}}</summary>
      <p class="mono">{{chunk.sha256}}</p><pre>{{chunk.text}}</pre>
     </details>
    </section>
    <p v-else-if="!preview" class="muted">尚未预览。未获得服务端真实切分预览前，不能进入下一步，更不能建索引。</p>
   </template>
   <template v-if="step===3">
    <h4>3 · Embedding模型（锁定目录）</h4>
    <button type="button" :disabled="busy" @click="loadModels">读取模型目录</button>
    <template v-if="models">
     <p v-if="!models.length">目录为空：无可用模型（如实呈现，不可建索引）。</p>
     <p v-if="models.some(option=>!option.available)" role="status">不可用模型如实标注且不可选（不降级、不隐藏原因）。</p>
     <label v-for="option in models" :key="option.source" class="capability-option">
      <input v-model="model" type="radio" name="kb-embedding-model" :value="option" :disabled="!option.available" />
      {{option.label}} · {{option.dimensions}}维 · {{option.available?'可用':'不可用（不可选）'}}
      <small>锁定指纹 {{option.fingerprint}}</small>
     </label>
     <p class="muted">目录外模型不可选；合成来源为确定性特征哈希（非预训练语义），预训练来源绑定本地ONNX清单摘要。所选模型指纹将写入索引版本。</p>
    </template>
    <p v-else class="muted">尚未读取模型目录。</p>
   </template>
   <template v-if="step===4">
    <h4>4 · 建索引版本</h4>
    <p>将按已确认预览（{{preview?.chunking_version}}）与所选模型（{{model?.label}}）创建不可变索引版本（KB revision {{props.kb.revision}} CAS）；改配置=新版本，旧版本保留可回滚。</p>
    <button class="primary" type="button" :disabled="busy||!!buildGuard" @click="buildIndex">建索引版本</button>
    <p v-if="buildGuard" role="alert">{{buildGuard}}</p>
    <section v-if="built" aria-label="索引版本就绪" class="citation">
     <p><span class="badge">就绪</span> v{{built.version}} · {{built.status}} · {{built.chunk_count}}块 · {{built.embedding.source}} / {{built.embedding.dimensions}}维</p>
     <p class="mono">索引digest {{built.index_digest}}</p><p class="mono">模型指纹 {{built.embedding.fingerprint}}</p>
     <p class="muted">不可变版本：成员快照 {{built.documents.length}} 文档；可在版本历史回滚。</p>
    </section>
   </template>
  </fieldset>
  <footer class="kb-wizard-actions">
   <button type="button" :disabled="step===1||busy" @click="goBack">上一步</button>
   <button type="button" :disabled="step===4||!!blocked" @click="goNext">{{blocked?blocked.reason:'下一步'}}</button>
  </footer>
 </section>
</template>
<style scoped>
.kb-wizard-steps{display:flex;gap:8px;list-style:none;padding:0;margin:0 0 12px;flex-wrap:wrap}.kb-wizard-steps li{border:1px solid var(--border,#dfe3e8);border-radius:6px;padding:4px 10px;font-size:12px;color:var(--text-muted,#667085)}.kb-wizard-steps li.is-active{border-color:var(--accent,#315e58);color:var(--accent,#315e58);font-weight:600}.kb-wizard-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere}.mono{font-family:monospace;font-size:12px;overflow-wrap:anywhere}
</style>
