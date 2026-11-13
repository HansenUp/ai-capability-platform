<!-- R-KB批（B1路）召回测试工作台v1：query→top-k结果卡（服务端真实分数/高亮span/来源文档·块）+模式切换
     （关键词/向量/混合/重排）+参数面板（k/阈值/RRF k）+「保存为测试用例」（query+单一期望命中块逐字引用）→
     创建/编辑draft EvalSet→冻结（物化既有QualityDataset）→「跑质量回归」（镜像既有quality_regressions.Start，
     显式consent+agent版本+配置摘要，跳既有报告视图）。打分/高亮/参数回显全部以服务端响应为准并经
     parseKbRecall 严格回验；无命中/低分如实展示，不伪造；未冻结发起回归由服务端拒绝并如实呈现。 -->
<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import {createKbEvalSet,editKbEvalSet,fetchKbEvalSets,freezeKbEvalSet,highlightSegments,kbEvalCaseInput,kbRegressionHref,recallKb,startKbEvalRegression,type KbEvalCaseInput,type KbEvalSet,type KbIndexVersion,type KbRecall,type KbRecallHit,type KbRecallParams,type KbSummary} from '../rag-kb';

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
const activeVersions=computed(()=>props.versions.filter(row=>row.status==='active'||row.version===props.kb.active_version));
const effectiveVersion=computed(()=>version.value===''?(props.kb.active_version??props.versions[0]?.version??null):version.value);
const recallParams=computed<KbRecallParams>(()=>({mode:mode.value,k:k.value,threshold:threshold.value,rrf_k:rrfK.value}));
watch(()=>props.kb.kb_id,()=>{recall.value=null;evalsets.value=null;regressionReceipt.value=null;version.value='';pendingCases.value=[];error.value='';message.value='';evalsetError.value='';});
watch([query,mode,k,threshold,rrfK,version],()=>{recall.value=null;});
const segmentsOf=(hit:KbRecallHit)=>highlightSegments(hit.text,hit.spans);
async function runRecall(){
 const text=query.value.trim();
 if(busy.value||!text)return;
 busy.value=true;error.value='';message.value='';regressionReceipt.value=null;
 const read=await recallKb(props.kb.kb_id,{...recallParams.value,query:text,...(effectiveVersion.value!==null?{version:effectiveVersion.value}:{})},{token:props.token});
 busy.value=false;
 if(read.kind!=='ok'){error.value=read.message;return;}
 recall.value=read.value;
 message.value=read.value.matched?'检索完成：'+read.value.results.length+'条真实命中（分数/高亮来自服务端）。':'本次查询没有命中（如实展示，不伪造结果）。';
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
 const read=await fetchKbEvalSets(props.kb.kb_id,{token:props.token});
 evalsetBusy.value=false;
 if(read.kind!=='ok'){evalsetError.value=read.message;return;}
 evalsets.value=read.value;
}
async function createEvalset(){
 if(createBusy.value)return;
 if(!pendingCases.value.length){evalsetError.value='请先从召回结果保存至少一条用例';return;}
 createBusy.value=true;evalsetError.value='';
 const read=await createKbEvalSet(props.kb.kb_id,{request_id:crypto.randomUUID(),name:newEvalsetName.value,agent_id:newEvalsetAgent.value,kb_version:effectiveVersion.value??1,cases:pendingCases.value.map(({filename:_filename,...input})=>input)},{token:props.token});
 createBusy.value=false;
 if(read.kind!=='ok'){evalsetError.value=read.message;return;}
 message.value='评测集已创建（draft，rev'+read.value.revision+'）；可继续编辑或显式冻结。';
 pendingCases.value=[];newEvalsetName.value='';
 await loadEvalsets();emit('evalsets-changed');
}
async function saveCasesTo(evalset:KbEvalSet){
 if(createBusy.value||evalset.state!=='draft'||!pendingCases.value.length)return;
 createBusy.value=true;evalsetError.value='';
 const read=await editKbEvalSet(evalset.evalset_id,{request_id:crypto.randomUUID(),expected_revision:evalset.revision,name:evalset.name,cases:pendingCases.value.map(({filename:_filename,...input})=>input)},{token:props.token});
 createBusy.value=false;
 if(read.kind!=='ok'){evalsetError.value=read.message+'（冻结后不可改，请创建新评测集）';return;}
 message.value='已全量替换该draft评测集用例（rev'+read.value.revision+'）。';
 pendingCases.value=[];
 await loadEvalsets();emit('evalsets-changed');
}
async function freezeEvalset(evalset:KbEvalSet){
 if(evalsetBusy.value)return;
 evalsetBusy.value=true;evalsetError.value='';
 const read=await freezeKbEvalSet(evalset.evalset_id,{request_id:crypto.randomUUID(),expected_revision:evalset.revision},{token:props.token});
 evalsetBusy.value=false;
 if(read.kind!=='ok'){evalsetError.value=read.message;return;}
 message.value='评测集已冻结（digest '+read.value.evalset_digest+'；物化为既有QualityDataset '+read.value.dataset_id+'）；冻结后不可追加或修改。';
 await loadEvalsets();emit('evalsets-changed');
}
async function runRegression(evalset:KbEvalSet){
 if(regressionBusy.value||evalset.state!=='frozen')return;
 regressionBusy.value=evalset.evalset_id;error.value='';regressionReceipt.value=null;
 const read=await startKbEvalRegression(evalset.evalset_id,{request_id:crypto.randomUUID(),agent_version:regressionVersion.value,expected_config_digest:regressionDigest.value.trim(),consent:regressionConsent.value},{token:props.token});
 regressionBusy.value='';
 if(read.kind!=='ok'){error.value=read.message+'（未冻结或绑定不满足时由服务端拒绝，如实呈现）';return;}
 const href=kbRegressionHref(read.value);
 regressionReceipt.value={regression_id:read.value.regression_id,status:read.value.status,href};
 message.value='回归已提交至既有质量链：regression '+read.value.regression_id+'（'+read.value.status+'）。';
}
</script>
<template>
 <section class="panel" aria-label="召回测试工作台">
  <div class="section-heading"><h3>召回测试工作台 · {{props.kb.name}}</h3><button type="button" :disabled="evalsetBusy" @click="loadEvalsets">读取评测集</button></div>
  <p class="muted">分数、高亮span、模式与参数回显均来自服务端检索响应并严格回验；关键词/向量为合成或本地模型确定性计算，非生产语义检索。</p>
  <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="message" role="status">{{message}}</p>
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
      <button v-if="evalset.state==='frozen'" type="button" :disabled="regressionBusy===evalset.evalset_id||!regressionVersion.trim()||!regressionDigest.trim()||!regressionConsent" @click="runRegression(evalset)">{{regressionBusy===evalset.evalset_id?'回归中…':'跑质量回归'}}</button>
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
.kb-hit h5{margin:0 0 6px}.kb-hit-text{white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--border,#dfe3e8);border-radius:6px;padding:8px}.kb-case-list{list-style:none;padding:0;margin:8px 0}.kb-case-list li{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border,#dfe3e8)}.kb-regression-form{border:1px solid var(--border,#dfe3e8);border-radius:8px;padding:10px;margin-top:10px}.mono{font-family:monospace;font-size:12px;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere}
</style>
