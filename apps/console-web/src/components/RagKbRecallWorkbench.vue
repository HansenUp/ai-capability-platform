<!-- R-KB批（B1路）召回测试工作台v1：query→top-k结果卡（服务端真实分数/高亮span/来源文档·块）+模式切换
     （关键词/向量/混合/重排）+参数面板（k/阈值/RRF k）+「保存为测试用例」（query+单一期望命中块逐字引用）→
     创建/编辑draft EvalSet→冻结（物化既有QualityDataset）→「跑质量回归」（镜像既有quality_regressions.Start，
     显式consent+agent版本+配置摘要，跳既有报告视图）。打分/高亮/参数回显全部以服务端响应为准并经
     parseKbRecall 严格回验；无命中/低分如实展示，不伪造；未冻结发起回归由服务端拒绝并如实呈现。
     F4：新增 A/B 对比区（同一 query 两套参数/可跨索引版本并排真实召回 + 服务端集合差异），
     两侧结果均经 parseKbRecallCompare 严格回验，差异计数与两侧结果条数必须一致（否则判形状无效）。
     QR06：回归提交前完整校验（置busy前）、异步动作一律 catch/finally（同步throw/4xx/5xx/超时都不锁busy）；
     结果未知（网络中断/超时/5xx/响应形状无效）按原 request 保留写锁并只读核对收口，不重发、不当未发生。
     R-8：文件内身份/目标代次栅栏（token 或 KB 变化即中止在途并由栅栏丢弃迟到成功/错误）。 -->
<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import {createKbEvalSet,createKbGenerationFence,editKbEvalSet,fetchKbEvalSets,freezeKbEvalSet,highlightSegments,kbEvalCaseInput,kbFenced,kbRegressionHref,recallKb,recallKbCompare,startKbEvalRegression,submitKbRegression,type KbEvalCaseInput,type KbEvalSet,type KbIndexVersion,type KbRecall,type KbRecallCompare,type KbRecallHit,type KbRecallParams,type KbRegressionUnknownPending,type KbSummary} from '../rag-kb';

interface PendingCase extends KbEvalCaseInput{filename:string}
const props=defineProps<{token:string;kb:KbSummary;versions:KbIndexVersion[]}>();
const emit=defineEmits<{(e:'evalsets-changed'):void}>();
const query=ref(''),mode=ref<KbRecallParams['mode']>('keyword'),k=ref(3),threshold=ref(0),rrfK=ref(60);
const version=ref<number|''>('');
const recall=ref<KbRecall|null>(null),busy=ref(false),error=ref(''),message=ref('');
const evalsets=ref<KbEvalSet[]|null>(null),evalsetBusy=ref(false),evalsetError=ref('');
const pendingCases=ref<PendingCase[]>([]);
const newEvalsetName=ref(''),newEvalsetAgent=ref(''),createBusy=ref(false);
const regressionBusy=ref(''),regressionVersion=ref(''),regressionDigest=ref(''),regressionConsent=ref(false);
const regressionReceipt=ref<{regression_id:string;status:string;href:string}|null>(null);
const pendingRegression=ref<KbRegressionUnknownPending|null>(null);
const activeVersions=computed(()=>props.versions.filter(row=>row.status==='active'||row.version===props.kb.active_version));
const effectiveVersion=computed(()=>version.value===''?(props.kb.active_version??props.versions[0]?.version??null):version.value);
const recallParams=computed<KbRecallParams>(()=>({mode:mode.value,k:k.value,threshold:threshold.value,rrf_k:rrfK.value}));
// 身份/目标代次（R-8）：token 或 KB 变化即中止在途请求；迟到成功/错误都由栅栏丢弃，不复活旧数据。
const fence=createKbGenerationFence(props.token);
/** A/B 对比（F4）：右侧参数与结果；差异计数由服务端给出并经严格回验。 */
const cmpMode=ref<KbRecallParams['mode']>('hybrid'),cmpK=ref(3),cmpThreshold=ref(0),cmpRrfK=ref(60),cmpVersion=ref<number|''>('');
const cmp=ref<KbRecallCompare|null>(null),cmpBusy=ref(false),cmpError=ref('');
const cmpParams=computed<KbRecallParams>(()=>({mode:cmpMode.value,k:cmpK.value,threshold:cmpThreshold.value,rrf_k:cmpRrfK.value}));
watch([cmpMode,cmpK,cmpThreshold,cmpRrfK,cmpVersion],()=>{cmp.value=null;});
const errText=(e:unknown)=>e instanceof Error?e.message:String(e);
/** 清空工作台全部身份相关状态（召回/对比/评测集/回归回执/未知锁/待保存用例/错误）。 */
function clearAll(){
 recall.value=null;cmp.value=null;cmpError.value='';
 evalsets.value=null;evalsetError.value='';
 regressionReceipt.value=null;pendingRegression.value=null;
 version.value='';pendingCases.value=[];
 error.value='';message.value='';
 busy.value=false;cmpBusy.value=false;evalsetBusy.value=false;createBusy.value=false;regressionBusy.value='';
}
watch(()=>props.token,next=>{if(fence.updateIdentity(next))clearAll();},{flush:'sync'});
watch(()=>props.kb.kb_id,next=>{fence.updateTarget(next);clearAll();});
onBeforeUnmount(()=>{fence.dispose();});
watch([query,mode,k,threshold,rrfK,version],()=>{recall.value=null;});
const segmentsOf=(hit:KbRecallHit)=>highlightSegments(hit.text,hit.spans);
async function runRecall(){
 const text=query.value.trim();
 if(busy.value||!text)return;
 busy.value=true;error.value='';message.value='';regressionReceipt.value=null;
 try{
  const read=await kbFenced(fence,context=>recallKb(props.kb.kb_id,{...recallParams.value,query:text,...(effectiveVersion.value!==null?{version:effectiveVersion.value}:{})},context));
  if(read.kind==='stale')return; // 迟到成功/错误一律丢弃
  if(read.kind!=='ok'){error.value=read.message;return;}
  recall.value=read.value;
  message.value=read.value.matched?'检索完成：'+read.value.results.length+'条真实命中（分数/高亮来自服务端）。':'本次查询没有命中（如实展示，不伪造结果）。';
 }catch(e){error.value=errText(e);}
 finally{busy.value=false;}
}
/** A/B 对比（F4）：右侧参数与结果；差异计数由服务端给出并经严格回验。 */
async function runCompare(){
 const text=query.value.trim();
 if(cmpBusy.value||!text)return;
 cmpBusy.value=true;cmpError.value='';
 const leftVersion=effectiveVersion.value!==null?effectiveVersion.value:undefined;
 const rightVersion=cmpVersion.value===''?leftVersion:cmpVersion.value;
 try{
  const read=await kbFenced(fence,context=>recallKbCompare(props.kb.kb_id,text,{...recallParams.value,...(leftVersion!==undefined?{version:leftVersion}:{})},{...cmpParams.value,...(rightVersion!==undefined?{version:rightVersion}:{})},context));
  if(read.kind==='stale')return;
  if(read.kind!=='ok'){cmpError.value=read.message;return;}
  cmp.value=read.value;
 }catch(e){cmpError.value=errText(e);}
 finally{cmpBusy.value=false;}
}
function addCase(hit:KbRecallHit){
 try{
  const input=kbEvalCaseInput(query.value,hit);
  if(pendingCases.value.some(item=>item.query===input.query&&item.expected.kb_doc_id===input.expected.kb_doc_id&&item.expected.ordinal===input.expected.ordinal)){message.value='该用例已在待保存清单（同query同期望块）。';return;}
  pendingCases.value=[...pendingCases.value,{...input,filename:hit.filename}];
  message.value='已加入待保存用例（'+pendingCases.value.length+'例）。期望命中须逐字引用当前版本chunks，由服务端校验。';
 }catch(e){error.value=String(e);}
}
function removeCase(index:number){pendingCases.value=pendingCases.value.filter((_,i)=>i!==index);}
async function loadEvalsets(){
 if(evalsetBusy.value)return;
 evalsetBusy.value=true;evalsetError.value='';
 try{
  const read=await kbFenced(fence,context=>fetchKbEvalSets(props.kb.kb_id,context));
  if(read.kind==='stale')return;
  if(read.kind!=='ok'){evalsetError.value=read.message;return;}
  evalsets.value=read.value;
 }catch(e){evalsetError.value=errText(e);}
 finally{evalsetBusy.value=false;}
}
async function createEvalset(){
 if(createBusy.value)return;
 if(!pendingCases.value.length){evalsetError.value='请先从召回结果保存至少一条用例';return;}
 createBusy.value=true;evalsetError.value='';
 try{
  const read=await kbFenced(fence,context=>createKbEvalSet(props.kb.kb_id,{request_id:crypto.randomUUID(),name:newEvalsetName.value,agent_id:newEvalsetAgent.value,kb_version:effectiveVersion.value??1,cases:pendingCases.value.map(({filename:_filename,...input})=>input)},context));
  if(read.kind==='stale')return;
  if(read.kind!=='ok'){evalsetError.value=read.message;return;}
  message.value='评测集已创建（draft，rev'+read.value.revision+'）；可继续编辑或显式冻结。';
  pendingCases.value=[];newEvalsetName.value='';
  await loadEvalsets();emit('evalsets-changed');
 }catch(e){evalsetError.value=errText(e);} // 同步throw（本地参数校验）也必须有可读出口
 finally{createBusy.value=false;}
}
async function saveCasesTo(evalset:KbEvalSet){
 if(createBusy.value||evalset.state!=='draft'||!pendingCases.value.length)return;
 createBusy.value=true;evalsetError.value='';
 try{
  const read=await kbFenced(fence,context=>editKbEvalSet(evalset.evalset_id,{request_id:crypto.randomUUID(),expected_revision:evalset.revision,name:evalset.name,cases:pendingCases.value.map(({filename:_filename,...input})=>input)},context));
  if(read.kind==='stale')return;
  if(read.kind!=='ok'){evalsetError.value=read.message+'（冻结后不可改，请创建新评测集）';return;}
  message.value='已全量替换该draft评测集用例（rev'+read.value.revision+'）。';
  pendingCases.value=[];
  await loadEvalsets();emit('evalsets-changed');
 }catch(e){evalsetError.value=errText(e);}
 finally{createBusy.value=false;}
}
async function freezeEvalset(evalset:KbEvalSet){
 if(evalsetBusy.value)return;
 evalsetBusy.value=true;evalsetError.value='';
 try{
  const read=await kbFenced(fence,context=>freezeKbEvalSet(evalset.evalset_id,{request_id:crypto.randomUUID(),expected_revision:evalset.revision},context));
  if(read.kind==='stale')return;
  if(read.kind!=='ok'){evalsetError.value=read.message;return;}
  message.value='评测集已冻结（digest '+read.value.evalset_digest+'；物化为既有QualityDataset '+read.value.dataset_id+'）；冻结后不可追加或修改。';
  await loadEvalsets();emit('evalsets-changed');
 }catch(e){evalsetError.value=errText(e);}
 finally{evalsetBusy.value=false;}
}
/** 跑质量回归（QR06）：校验/派发/unknown 收口全部收敛在 rag-kb.ts::submitKbRegression（单点，可单测）。 */
async function runRegression(evalset:KbEvalSet){
 if(regressionBusy.value||pendingRegression.value)return;
 error.value='';message.value='';regressionReceipt.value=null;
 await submitKbRegression(evalset,{agent_version:regressionVersion.value,expected_config_digest:regressionDigest.value,consent:regressionConsent.value},{
  busy:id=>{regressionBusy.value=id;},
  idle:()=>{regressionBusy.value='';},
  error:text=>{error.value=text;},
  notice:text=>{message.value=text;},
  stale:text=>{error.value=text;pendingRegression.value=null;},
  unknown:(pending,text)=>{pendingRegression.value=pending;error.value=text;},
  receipt:row=>{regressionReceipt.value=row?{regression_id:row.regression_id,status:row.status,href:kbRegressionHref(row)}:null;},
 },{fence,requestId:()=>crypto.randomUUID(),call:startKbEvalRegression});
}
/** 未知写收口：本人已在既有回归/报告链只读核对后释放写锁（不重发原请求）。 */
function acknowledgeRegression(){if(!pendingRegression.value)return;pendingRegression.value=null;error.value='';message.value='已按原 request 只读核对并收口；本页未重发任何回归请求。';}
</script>
<template>
 <section class="panel" aria-label="召回测试工作台">
  <div class="section-heading"><h3>召回测试工作台 · {{props.kb.name}}</h3><button type="button" :disabled="evalsetBusy" @click="loadEvalsets">读取评测集</button></div>
  <p class="muted">分数、高亮span、模式与参数回显均来自服务端检索响应并严格回验；关键词/向量为合成或本地模型确定性计算，非生产语义检索。身份或目标KB变化会立即清空本工作台全部结果。</p>
  <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="message" role="status">{{message}}</p>
  <section v-if="pendingRegression" class="citation" aria-label="回归提交结果未知">
   <p role="alert" class="error">回归提交结果未知（评测集 {{pendingRegression.evalset_id}} · 请求 {{pendingRegression.request_id}}）：未自动重发，也未当作未发生。请按原请求到既有质量回归/报告视图只读核对。</p>
   <button type="button" @click="acknowledgeRegression">已只读核对，收口</button>
  </section>
  <fieldset :disabled="busy">
   <div class="form-grid">
    <label>检索问题<input v-model="query" maxlength="2000" placeholder="输入测试query" /></label>
    <label>索引版本<select v-model="version"><option value="">当前生效版本{{props.kb.active_version?('（v'+props.kb.active_version+'）'):''}}</option><option v-for="row in activeVersions" :key="row.version" :value="row.version">v{{row.version}} · {{row.chunking_version}}</option></select></label>
    <label>检索模式<select v-model="mode"><option value="keyword">关键词</option><option value="vector">向量</option><option value="hybrid">混合（BM25+RRF）</option><option value="rerank">混合+重排</option></select></label>
    <label>top-k（1–8）<input v-model.number="k" type="number" min="1" max="8" /></label>
    <label>阈值（0–1）<input v-model.number="threshold" type="number" min="0" max="1" step="0.05" /></label>
    <label>RRF k（1–1000）<input v-model.number="rrfK" type="number" min="1" max="1000" /></label>
   </div>
   <button class="primary" type="button" :disabled="busy||!query.trim()" @click="runRecall">检索</button>
   <p class="muted">向量/混合/重排要求该版本已含Embedding索引；参数变化会清空旧结果（参数真实生效由服务端回显核验）。</p>
   <section v-if="recall" aria-label="召回结果">
    <h4>{{recall.matched?'top-'+recall.results.length+' 结果':'无命中'}}</h4>
    <p class="mono">v{{recall.version}} · digest {{recall.index_digest.slice(0,16)}}… · 算法 {{JSON.stringify(recall.algorithm)}}</p>
    <article v-for="hit in recall.results" :key="hit.chunk_id" class="citation kb-hit">
     <h5>#{{hit.rank}} · 分数 {{hit.score.toFixed(6)}} · {{hit.filename}} · 块{{hit.ordinal}}</h5>
     <p class="mono">{{hit.chunk_id}} · {{hit.chunk_sha256.slice(0,16)}}… · 字符{{hit.start}}–{{hit.end}}</p>
     <p class="kb-hit-text"><template v-for="(segment,index) in segmentsOf(hit)" :key="index"><mark v-if="segment.mark">{{segment.text}}</mark><template v-else>{{segment.text}}</template></template></p>
     <details><summary>各阶段分数（服务端计算）</summary><pre>{{JSON.stringify(hit.stage_scores,null,2)}}</pre></details>
     <button type="button" @click="addCase(hit)">保存为测试用例（query+此期望块）</button>
    </article>
    <p v-if="!recall.matched" class="muted">没有满足阈值的结果；如实展示，不伪造命中。</p>
   </section>
  </fieldset>
  <section aria-label="A/B 召回对比">
   <div class="section-heading"><h3>A/B 对比（同 query · 两套参数/可跨版本）</h3></div>
   <p class="muted">左侧使用上方参数（模式/k/阈值/RRF k/版本），右侧在此单独设置。两侧均走服务端真实重算；差异为服务端集合比较（重叠 / 仅左侧 / 仅右侧），计数必须与两侧结果条数一致，否则响应判为形状无效。</p>
   <p v-if="cmpError" role="alert" class="error">{{cmpError}}</p>
   <fieldset :disabled="cmpBusy">
    <div class="form-grid">
     <label>右侧检索模式<select v-model="cmpMode"><option value="keyword">关键词</option><option value="vector">向量</option><option value="hybrid">混合（BM25+RRF）</option><option value="rerank">混合+重排</option></select></label>
     <label>右侧 top-k（1–8）<input v-model.number="cmpK" type="number" min="1" max="8" /></label>
     <label>右侧阈值（0–1）<input v-model.number="cmpThreshold" type="number" min="0" max="1" step="0.05" /></label>
     <label>右侧 RRF k（1–1000）<input v-model.number="cmpRrfK" type="number" min="1" max="1000" /></label>
     <label>右侧索引版本<select v-model="cmpVersion"><option value="">与左侧相同（v{{effectiveVersion??'—'}}）</option><option v-for="row in activeVersions" :key="'cmp'+row.version" :value="row.version">v{{row.version}} · {{row.chunking_version}}</option></select></label>
    </div>
    <button class="primary" type="button" :disabled="cmpBusy||!query.trim()" @click="runCompare">{{cmpBusy?'对比中…':'对比（左=上方参数 / 右=本组参数）'}}</button>
   </fieldset>
   <section v-if="cmp" aria-label="A/B 对比结果">
    <p class="mono">{{cmp.same_version?'同一索引版本':'跨索引版本'}} · {{cmp.same_params?'参数相同（结果应一致）':'参数不同'}} · 重叠 {{cmp.diff.counts.overlap}} / 仅左 {{cmp.diff.counts.only_left}} / 仅右 {{cmp.diff.counts.only_right}}</p>
    <div class="kb-ab-grid">
     <div>
      <h5>左 · v{{cmp.left.version}} · {{cmp.left.params.mode}} · k={{cmp.left.params.k}}</h5>
      <p class="mono">digest {{cmp.left.index_digest.slice(0,16)}}… · 算法 {{JSON.stringify(cmp.left.algorithm)}}</p>
      <ul class="kb-ab-list"><li v-for="hit in cmp.left.results" :key="'l'+hit.chunk_id">#{{hit.rank}} · {{hit.score.toFixed(6)}} · {{hit.filename}}#{{hit.ordinal}}</li></ul>
      <p v-if="!cmp.left.results.length" class="muted">左侧无命中（如实展示）。</p>
     </div>
     <div>
      <h5>右 · v{{cmp.right.version}} · {{cmp.right.params.mode}} · k={{cmp.right.params.k}}</h5>
      <p class="mono">digest {{cmp.right.index_digest.slice(0,16)}}… · 算法 {{JSON.stringify(cmp.right.algorithm)}}</p>
      <ul class="kb-ab-list"><li v-for="hit in cmp.right.results" :key="'r'+hit.chunk_id">#{{hit.rank}} · {{hit.score.toFixed(6)}} · {{hit.filename}}#{{hit.ordinal}}</li></ul>
      <p v-if="!cmp.right.results.length" class="muted">右侧无命中（如实展示）。</p>
     </div>
    </div>
    <details v-if="cmp.diff.overlap.length"><summary>重叠命中（{{cmp.diff.overlap.length}}）</summary>
     <ul class="kb-ab-list"><li v-for="item in cmp.diff.overlap" :key="'o'+item.chunk_id">{{item.filename}}#{{item.ordinal}} · 左#{{item.left_rank}}({{item.left_score?.toFixed(6)}}) → 右#{{item.right_rank}}({{item.right_score?.toFixed(6)}}) · 位次差 {{item.rank_delta}}</li></ul>
    </details>
    <details v-if="cmp.diff.only_left.length"><summary>仅左侧命中（{{cmp.diff.only_left.length}}）</summary>
     <ul class="kb-ab-list"><li v-for="item in cmp.diff.only_left" :key="'ol'+item.chunk_id">{{item.filename}}#{{item.ordinal}} · 左#{{item.rank}} 分数 {{item.score?.toFixed(6)}}</li></ul>
    </details>
    <details v-if="cmp.diff.only_right.length"><summary>仅右侧命中（{{cmp.diff.only_right.length}}）</summary>
     <ul class="kb-ab-list"><li v-for="item in cmp.diff.only_right" :key="'or'+item.chunk_id">{{item.filename}}#{{item.ordinal}} · 右#{{item.rank}} 分数 {{item.score?.toFixed(6)}}</li></ul>
    </details>
   </section>
  </section>
  <section aria-label="待保存用例">
   <h4>待保存用例（{{pendingCases.length}}）</h4>
   <p v-if="!pendingCases.length" class="muted">从召回结果逐块保存：每条用例=query+单一期望命中块（逐字引用，服务端校验）。</p>
   <ul v-else class="kb-case-list"><li v-for="(pending,index) in pendingCases" :key="index">{{pending.query}} → {{pending.filename}}#{{pending.expected.ordinal}} <button type="button" @click="removeCase(index)">移除</button></li></ul>
   <div class="form-grid">
    <label>新评测集名称<input v-model="newEvalsetName" maxlength="128" placeholder="例如：kb-recall-baseline" /></label>
    <label>绑定Agent（既有回归链same-Agent）<input v-model="newEvalsetAgent" maxlength="64" /></label>
   </div>
   <button type="button" :disabled="createBusy||!pendingCases.length||!newEvalsetName.trim()||!newEvalsetAgent.trim()" @click="createEvalset">创建评测集（draft，含上述用例）</button>
  </section>
  <section aria-label="评测集与回归">
   <h4>评测集（EvalSet）与质量回归</h4>
   <p v-if="evalsetError" role="alert" class="error">{{evalsetError}}</p>
   <div v-if="evalsets&&evalsets.length" class="table-scroll" tabindex="0"><table><thead><tr><th>评测集</th><th>状态</th><th>用例数</th><th>绑定版本</th><th>操作</th></tr></thead><tbody>
    <tr v-for="evalset in evalsets" :key="evalset.evalset_id">
     <td>{{evalset.name}}<small class="block muted">{{evalset.evalset_id}} · rev{{evalset.revision}} · agent {{evalset.agent_id}}{{evalset.evalset_digest?' · '+evalset.evalset_digest.slice(0,12)+'…':''}}</small></td>
     <td><span :class="['badge',evalset.state==='frozen'?'':'warning']">{{evalset.state==='frozen'?'已冻结':'draft'}}</span></td>
     <td>{{evalset.case_count}}</td><td>v{{evalset.kb_version}}</td>
     <td>
      <button v-if="evalset.state==='draft'" type="button" :disabled="createBusy||!pendingCases.length" @click="saveCasesTo(evalset)">替换保存用例</button>
      <button v-if="evalset.state==='draft'" type="button" :disabled="evalsetBusy" @click="freezeEvalset(evalset)">冻结</button>
      <button v-if="evalset.state==='frozen'" type="button" :disabled="regressionBusy===evalset.evalset_id||!!pendingRegression||!regressionVersion.trim()||!regressionDigest.trim()||!regressionConsent" @click="runRegression(evalset)">{{regressionBusy===evalset.evalset_id?'回归中…':(pendingRegression?'结果未确认（先收口）':'跑质量回归')}}</button>
     </td>
    </tr>
   </tbody></table></div>
   <p v-else-if="evalsets" class="muted">尚无评测集。</p>
   <p v-else class="muted">尚未读取评测集。</p>
   <fieldset class="kb-regression-form">
    <legend>回归发起参数（镜像既有链Start：Agent版本+候选配置摘要+显式consent）</legend>
    <div class="form-grid">
     <label>Agent版本<input v-model="regressionVersion" maxlength="32" /></label>
     <label>候选配置摘要（64位hex，来自已保存候选debug-readiness）<input v-model="regressionDigest" maxlength="64" /></label>
    </div>
    <label class="check"><input v-model="regressionConsent" type="checkbox" />我确认对冻结评测集发起质量回归（走既有固化/回归/报告链，政策不变）</label>
    <p class="muted">提交前本地校验：摘要须为恰好64位小写hex（不含空格）、须选冻结评测集、须显式consent；校验不通过不发请求。冻结/绑定不满足时由服务端拒绝，如实呈现。</p>
   </fieldset>
   <section v-if="regressionReceipt" aria-label="回归回执" class="citation">
    <p>回归 {{regressionReceipt.regression_id}} · 状态 {{regressionReceipt.status}}（既有质量回归链执行；报告政策不变）</p>
    <router-link v-if="regressionReceipt.href" class="button" :to="regressionReceipt.href">查看既有报告视图</router-link>
    <p v-else class="muted">回执未携带Agent绑定，无法构造报告视图跳转（如实呈现）。</p>
   </section>
  </section>
 </section>
</template>
<style scoped>
.kb-hit h5{margin:0 0 6px}.kb-hit-text{white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--border,#dfe3e8);border-radius:6px;padding:8px}.kb-case-list{list-style:none;padding:0;margin:8px 0}.kb-case-list li{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border,#dfe3e8)}.kb-regression-form{border:1px solid var(--border,#dfe3e8);border-radius:8px;padding:10px;margin-top:10px}.mono{font-family:monospace;font-size:12px;overflow-wrap:anywhere}.kb-ab-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:8px 0}.kb-ab-list{list-style:none;padding:0;margin:4px 0;font-size:13px}.kb-ab-list li{padding:2px 0;border-bottom:1px solid var(--border,#dfe3e8)}@media (max-width:720px){.kb-ab-grid{grid-template-columns:1fr}}pre{white-space:pre-wrap;overflow-wrap:anywhere}
</style>
