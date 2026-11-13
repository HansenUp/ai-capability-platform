<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router';
import BuilderQualityRegression from './BuilderQualityRegression.vue';
import {builderCaptureRecovery} from '../builder-capture-recovery';
import FaithfulnessEvidence from './FaithfulnessEvidence.vue';
import {parseFaithfulnessEvaluation} from '../faithfulness-evidence';
import type {QualityNewDebugRequest} from '../builder-quality-scope';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {type QualityPreview,type QualityCapture} from '../quality-chain';
import type {QualityRunSource} from '../quality-flow';
import {builderQualitySource,builderQualityPreview,builderQualityCapture,builderCaptureIntent,builderQualityStateCapture,type BuilderCaptureIntent} from '../builder-quality';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;runId:string;blocked?:boolean}>();
const emit=defineEmits<{(e:'busy-change',value:boolean):void;(e:'authorization-lost'):void;(e:'captured',value:{requestId:string;captureId:string}):void;(e:'request-new-debug',value:QualityNewDebugRequest):void}>();
const previewHeading=ref<HTMLElement|null>(null),unknownHeading=ref<HTMLElement|null>(null);
const replacementRead=ref(false),legacyLookupAvailable=ref(false);
const source=ref<QualityRunSource|null>(null),preview=ref<QualityPreview|null>(null),capture=ref<QualityCapture|null>(null),pending=ref<BuilderCaptureIntent|null>(null);
const tokenInput=ref(''),includeOutput=ref(true),consent=ref(false),busy=ref(false),error=ref(''),notice=ref(''),recoveryStorageAvailable=ref(true),regressionBusy=ref(false),verifiedCaptureRequestId=ref('');let controller:AbortController|null=null,sequence=0,recoveryKey='';
watch(()=>!!preview.value,async shown=>{if(shown){await nextTick();previewHeading.value?.focus();}});
watch(()=>!!pending.value,async shown=>{if(shown){await nextTick();unknownHeading.value?.focus();}});
const actualEvaluation=computed(()=>preview.value?.rag_evidence?.quality_evaluation?parseFaithfulnessEvaluation(preview.value.rag_evidence.quality_evaluation):null);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version,props.runId]);
const target=()=>({agentId:props.agentId,version:props.version,runId:props.runId});
const root=()=>`/builder/sessions/${encodeURIComponent(props.sessionId)}/quality`;
watch(()=>busy.value||!!pending.value||regressionBusy.value,value=>emit('busy-change',value));
function clear(){replacementRead.value=false;legacyLookupAvailable.value=false;sequence++;controller?.abort();source.value=null;preview.value=null;capture.value=null;pending.value=null;tokenInput.value='';consent.value=false;busy.value=false;recoveryStorageAvailable.value=true;regressionBusy.value=false;verifiedCaptureRequestId.value='';error.value='';notice.value='';emit('busy-change',false);}
function identityCurrent(){const value=savedOperator();if(value.tenant!==props.operator.tenant||value.user!==props.operator.user||value.role!==props.operator.role){clear();error.value='身份已变化，旧来源、预览和令牌已清空。';emit('authorization-lost');return false;}return true;}
function current(context:{id:number;scope:string}){return context.id===sequence&&context.scope===scope()&&identityCurrent();}
function remember(value:BuilderCaptureIntent|null){pending.value=value;try{if(value)sessionStorage.setItem(recoveryKey,JSON.stringify(value));else sessionStorage.removeItem(recoveryKey);recoveryStorageAvailable.value=true;}catch{recoveryStorageAvailable.value=false;}}
function restore(){recoveryKey='builder.capture.recovery:'+JSON.stringify([props.operator.tenant,props.operator.user,props.sessionId,props.agentId,props.version,props.runId]);try{pending.value=builderCaptureIntent(JSON.parse(sessionStorage.getItem(recoveryKey)??'null'),props.runId);}catch{pending.value=null;}if(pending.value)notice.value='已恢复本标签的待核对请求标识；它不是成功回执，只能读取服务端原请求。';}
async function call(path:string,context:{op:Operator;token:string;controller:AbortController},method='GET',body?:unknown):Promise<unknown>{
 const response=await fetch('/console'+path,{method,signal:context.controller.signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':context.op.user,'X-Console-Role':context.op.role,'X-Console-Tenant':context.op.tenant,'X-AI-User-Token':context.token},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：质量来源或回执未获确认；未知写入只读核对原请求。`);return await response.json();
}
async function perform(action:(context:{id:number;scope:string;op:Operator;token:string;controller:AbortController})=>Promise<void>,recovery=false,replacement=false){
 if(busy.value||!allowed.value||!identityCurrent())return;const token=tokenInput.value.trim();tokenInput.value='';if(!token){error.value='请提供本次固化用户令牌。';return;}controller?.abort();controller=new AbortController();const context={id:++sequence,scope:scope(),op:{...props.operator},token,controller};busy.value=true;error.value='';notice.value='';const timer=window.setTimeout(()=>context.controller.abort(),replacement?250000:130000);
 try{await action(context);}catch(e){if(current(context)){if(e instanceof ConsoleRequestError&&([401,403].includes(e.status)||e.status===404&&!recovery)){clear();emit('authorization-lost');}error.value=e instanceof Error?e.message:'没有取得可信质量回执。';}}finally{window.clearTimeout(timer);if(context.id===sequence)busy.value=false;}
}
async function readSource(){if(pending.value||regressionBusy.value)return;await perform(async context=>{
 source.value=null;preview.value=null;capture.value=null;verifiedCaptureRequestId.value='';consent.value=false;replacementRead.value=false;legacyLookupAvailable.value=false;
 const raw=await call(root()+'/runs/'+encodeURIComponent(props.runId),context);if(!current(context))return;const nextSource=builderQualitySource(raw,target());
 const rawRecovery=await call(root()+'/capture-recovery',context);if(!current(context))return;
 const recovered=await builderCaptureRecovery(rawRecovery,context.op,props.sessionId,target());if(!current(context))return;
 if(!recovered)throw new Error('服务端未给出固化请求恢复协议，请保留原请求并核对当前服务版本。');
 if(recovered.pending){remember(recovered.pending);notice.value='已从服务端找回原固化请求，结果仍未知。新固化保持锁定，请用当前令牌只读核对原请求；不会重新发送。';return;}
 source.value=nextSource;replacementRead.value=!!recovered.capture;
 if(recovered.capture&&recovered.originalRunId===props.runId){const intent={request_id:(rawRecovery as {request_id:string}).request_id,run_id:props.runId,preview_digest:recovered.capture.preview_digest};adopt(recovered.capture,intent);notice.value='已当前授权核对原请求和实际固化回执，未再次固化。';return;}
 legacyLookupAvailable.value=recovered.originalRunId===null;
 notice.value='已核对当前会话的已完成实际 Run，尚未读取到此 Run 的新版持久固化回执。若曾在旧版本固化，可另行读取旧回执；不会自动查询其它回归。';
 });}
async function readLegacy(){if(pending.value||regressionBusy.value||!source.value||!legacyLookupAvailable.value)return;await perform(async context=>{
 const raw=await call(root()+'/state',context);if(!current(context))return;
 const recovered=await builderCaptureRecovery((raw as Record<string,unknown>).capture_request,context.op,props.sessionId,target());if(!current(context))return;
 if(recovered?.pending){remember(recovered.pending);legacyLookupAvailable.value=false;notice.value='已发现当前服务端原固化请求仍未知，只读核对前保持新固化锁定。';return;}
 const restored=builderQualityStateCapture(raw,context.op,props.sessionId,target());
 if(restored){adopt(restored.capture,restored.intent);notice.value='已当前授权读取旧固化回执；未制造新持久意图或再次固化。';}else notice.value='没有取得这个Run的旧固化回执。';
 });}

async function makePreview(){if(pending.value||regressionBusy.value||!source.value||props.blocked)return;const expected={...source.value},fields=includeOutput.value?['input','output']:['input'];await perform(async context=>{preview.value=null;capture.value=null;verifiedCaptureRequestId.value='';consent.value=false;const raw=await call(root()+'/captures/preview',context,'POST',{run_id:expected.run_id,expected_last_seq:expected.last_seq,fields});if(!current(context))return;preview.value=builderQualityPreview(raw,expected,fields);notice.value='已生成脱敏预览，请核对内容并明确授权，尚未固化。';});}
function adopt(raw:unknown,intent:BuilderCaptureIntent){replacementRead.value=true;capture.value=builderQualityCapture(raw,target(),intent);verifiedCaptureRequestId.value=intent.request_id;remember(null);consent.value=false;notice.value='已取得实际固化回执；固化本身不代表评测通过或可发布。';emit('captured',{requestId:intent.request_id,captureId:capture.value.capture_id});}
async function save(){if(pending.value||regressionBusy.value||!preview.value||!source.value||!consent.value||props.blocked)return;const selected=preview.value;const intent={request_id:crypto.randomUUID(),run_id:selected.run_id,preview_digest:selected.preview_digest};const body={...intent,fields:[...selected.fields],expected_last_seq:selected.source_last_seq,consent:true};await perform(async context=>{remember(intent);/* Keep the original UUID on every unknown/rejected confirmation until current receipt reconciliation. */const raw=await call(root()+'/captures',context,'POST',body);if(!current(context))return;adopt(raw,intent);},false,replacementRead.value);}
async function recover(){const intent=pending.value;if(!intent)return;await perform(async context=>{
 const raw=await call(root()+'/captures/by-request/'+encodeURIComponent(intent.request_id),context);if(!current(context)||pending.value?.request_id!==intent.request_id)return;
 if(intent.run_id!==props.runId){builderQualityCapture(raw,{...target(),runId:intent.run_id},intent);remember(null);source.value=null;notice.value='已只读核对服务端原固化回执。该请求属于同会话的另一原Run；请重新读取当前来源，不会再次固化原Run。';return;}
 adopt(raw,intent);
 },true);}

function mayLeave(){if(busy.value||pending.value||regressionBusy.value){error.value='当前固化或评测尚未核对，请先读取原请求回执，不要重新生成请求标识。';return false;}return true;}
function unload(e:BeforeUnloadEvent){if(pending.value){e.preventDefault();e.returnValue='';}}
watch(()=>scope(),()=>{clear();restore();},{immediate:true});watch(includeOutput,()=>{preview.value=null;consent.value=false;});
onMounted(()=>{window.addEventListener('storage',identityCurrent);window.addEventListener('focus',identityCurrent);window.addEventListener('beforeunload',unload);});
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate((to,from)=>to.fullPath===from.fullPath||mayLeave());
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityCurrent);window.removeEventListener('focus',identityCurrent);window.removeEventListener('beforeunload',unload);});
</script>
<template>
 <section class="builder-capture" aria-label="同会话显式固化评测用例" :aria-busy="busy"><h3>从这个实际 Run 固化用例</h3><p>来源 {{runId}}，绑定 {{agentId}} · {{version}}。只在用户核对脱敏内容并确认后固化，不自动加入数据集，不代表评测或发布通过。</p><p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <label>本次固化用户令牌<input v-model="tokenInput" type="password" autocomplete="off" :disabled="busy" /></label><p class="muted">令牌只用于本次操作，发送后清空，不写入用例或本地存储。</p>
  <p v-if="!recoveryStorageAvailable" role="alert">本标签未能更新恢复标识。请保留原请求 ID，未确认前不要关闭或刷新；当前仍保持只读恢复与防重锁。</p>
  <section v-if="pending" class="capture-unknown" aria-label="会话固化未知恢复"><h4 ref="unknownHeading" tabindex="-1">固化结果待核对</h4><p>原请求 {{pending.request_id}} · 原来源 {{pending.run_id}}。已锁住新固化，只读恢复不会重发。刷新仅恢复最小请求标识，不把浏览器记录当成功证据。</p><button :disabled="busy||!allowed||!tokenInput.trim()" @click="recover">只读核对本次固化回执</button></section>
  <button :disabled="busy||regressionBusy||!!pending||!allowed||!tokenInput.trim()" @click="readSource">核对本会话质量来源 Run</button><button v-if="legacyLookupAvailable" :disabled="busy||regressionBusy||!!pending||!allowed||!tokenInput.trim()" @click="readLegacy">读取此会话旧固化回执</button><p v-if="source">已完成 Run · 最后事件序号 {{source.last_seq}}</p>
  <label class="check"><input v-model="includeOutput" type="checkbox" :disabled="busy||regressionBusy||!!pending" />同时选择输出作为预期答案</label><button :disabled="busy||regressionBusy||blocked||!!pending||!source||!tokenInput.trim()" @click="makePreview">生成本会话脱敏预览</button>
  <section v-if="preview" aria-label="会话脱敏预览"><h4 ref="previewHeading" tabindex="-1">核对将保存的内容</h4><p>脱敏政策 {{preview.redaction_policy_version}} · 来源事件序号 {{preview.source_last_seq}}</p><FaithfulnessEvidence v-if="actualEvaluation" :value="actualEvaluation" /><h5>输入</h5><pre>{{preview.input}}</pre><h5>预期答案</h5><pre>{{preview.expected_output??'未选择输出；不能取得发布质量资格'}}</pre><p v-for="warning in preview.warnings" :key="warning">{{warning}}</p><label class="check"><input v-model="consent" type="checkbox" :disabled="busy||regressionBusy||!!pending" />我已核对本会话脱敏内容，并明确授权固化此用例</label><button :disabled="busy||regressionBusy||blocked||!!pending||!consent||!tokenInput.trim()" @click="save">确认固化当前会话用例</button></section>
  <section v-if="capture" aria-label="会话实际固化回执"><h4>用例已实际固化</h4><p>用例 {{capture.capture_id}} · 来源 {{capture.source_run_id}}</p><p>可继续构建数据集并执行新的回归；当前不因此授予发布资格。</p></section>
  <BuilderQualityRegression v-if="capture&&verifiedCaptureRequestId" :key="capture.capture_id" :operator="operator" :session-id="sessionId" :agent-id="agentId" :version="version" :capture-id="capture.capture_id" :capture-request-id="verifiedCaptureRequestId" :blocked="blocked||busy||!!pending" @request-new-debug="emit('request-new-debug',$event)" @busy-change="regressionBusy=$event" @authorization-lost="clear();emit('authorization-lost')" />
 </section>
</template>
<style scoped>
.builder-capture{border-top:1px solid #cbd5e1;padding-top:18px;margin-top:22px}.builder-capture p{overflow-wrap:anywhere}label{display:block;margin:14px 0}input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box;margin-top:6px}.check{display:flex;gap:8px;align-items:start}button{max-width:100%;margin:6px 0;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6f9;padding:12px;box-sizing:border-box;max-width:100%}.capture-unknown{border-left:4px solid #b7791f;background:#fffbeb;padding:12px}

@media(max-width:600px){.builder-capture{padding:12px 0 0;border-left:0;border-right:0;min-width:0}.builder-capture>section{padding:12px 8px;margin:12px 0;min-width:0}.builder-capture :deep(.builder-regression){padding-left:0;padding-right:0}.builder-capture pre{padding:8px;max-height:22rem;overflow:auto}.check{line-height:1.6}.check input{flex:0 0 auto;min-height:20px;min-width:20px}button{min-height:44px}h4:focus{outline:2px solid #2f6fed;outline-offset:3px}}
</style>
