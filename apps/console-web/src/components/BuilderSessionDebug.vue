<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router';
import BuilderQualityCapture from './BuilderQualityCapture.vue';
import BuilderFailedRunHint from './BuilderFailedRunHint.vue';
import {builderDebugAnswerReview} from '../builder-debug-answer-review';
import type {FailedRunNewInput} from '../builder-failed-run';
import RagSources from './RagSources.vue';
import type {QualityNewDebugRequest} from '../builder-quality-scope';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {draftEvents,draftQualityHref,debugMetrics,type DraftAttempt,type DraftEvent} from '../draft-debug';
import {draftMockBlockers,draftRealBlockers} from '../draft-debug-readiness';
import {parseBuilderDebugSource,parseBuilderDebugActive,parseBuilderDebugAttempt,parseBuilderRunEvidence,redactBuilderDebugContent,type BuilderRunEvidence,type BuilderDebugSource} from '../builder-session-debug';

const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;blocked?:boolean}>();
const emit=defineEmits<{(e:'busy-change',value:boolean):void;(e:'authorization-lost'):void}>();
const source=ref<BuilderDebugSource|null>(null),attempt=ref<DraftAttempt|null>(null),events=ref<DraftEvent[]>([]),busy=ref(false),error=ref(''),notice=ref('');
const tokenInput=ref(''),input=ref('仅处理本地公开合成输入。'),mode=ref<'mock_only'|'local_real'>('local_real'),modeConfirmed=ref(false),unknownAck=ref(false),ledgerReady=ref(false),busyOther=ref(false),uncertain=ref(false),recoveryId=ref('');
type Pending={kind:'prepare'|'execute'|'cancel'|'ack'|'reconcile';title:string;path:string;body:Record<string,unknown>;id:string;scope:string};
const pending=ref<Pending|null>(null),panel=ref<HTMLElement|null>(null);let origin:HTMLElement|null=null,sequence=0,controller:AbortController|null=null;
const qualityBusy=ref(false),runEvidence=ref<BuilderRunEvidence|null>(null);
const newDebugInput=ref<HTMLTextAreaElement|null>(null);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const target=()=>({agentId:props.agentId,version:props.version});
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version]);
const root=()=>`/builder/sessions/${encodeURIComponent(props.sessionId)}/debug`;
const unresolved=computed(()=>qualityBusy.value||uncertain.value||!!pending.value||!!(attempt.value&&!attempt.value.acknowledged));
const blockers=computed(()=>source.value?(mode.value==='local_real'?draftRealBlockers(source.value.snapshot.config):draftMockBlockers(source.value.snapshot.config)):[]);
const qualityHref=computed(()=>draftQualityHref(attempt.value,ledgerReady.value&&!uncertain.value));
const metrics=computed(()=>debugMetrics(attempt.value));
const output=computed(()=>events.value.filter(e=>e.type==='text.delta').map(e=>typeof e.payload.text==='string'?e.payload.text:typeof e.payload.delta==='string'?e.payload.delta:'').join(''));
const answerReviewConsent=ref(false);
const answerReview=computed(()=>{try{const review=builderDebugAnswerReview(attempt.value,{operator:props.operator,sessionId:props.sessionId,agentId:props.agentId,version:props.version},events.value,ledgerReady.value,uncertain.value);return review?{...review,canPrepareNewInput:review.canPrepareNewInput&&!!source.value&&!busyOther.value}:null;}catch{return null;}});
watch(()=>[props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version,attempt.value?.attempt_id,attempt.value?.acknowledged,events.value],()=>{answerReviewConsent.value=false;});
async function prepareAfterAnswerReview(){
 const review=answerReview.value;if(!review||!review.canPrepareNewInput||!answerReviewConsent.value||props.blocked||busy.value||qualityBusy.value||pending.value||!allowed.value||!identityCurrent())return;
 answerReviewConsent.value=false;input.value='';modeConfirmed.value=false;tokenInput.value='';
 notice.value='已准备新的调试输入，原执行和回答保持不变。请填写新的公开合成输入并重新确认；尚未登记或执行，也没有改变质量结论。';
 await nextTick();newDebugInput.value?.focus();newDebugInput.value?.scrollIntoView({block:'center',behavior:'smooth'});
}
watch(()=>busy.value||unresolved.value,value=>emit('busy-change',value));
function clear(){answerReviewConsent.value=false;runEvidence.value=null;sequence++;controller?.abort();source.value=null;attempt.value=null;events.value=[];tokenInput.value='';input.value='仅处理本地公开合成输入。';modeConfirmed.value=false;unknownAck.value=false;ledgerReady.value=false;busyOther.value=false;uncertain.value=false;recoveryId.value='';pending.value=null;qualityBusy.value=false;error.value='';notice.value='';busy.value=false;emit('busy-change',false);}
async function prepareNewDebug(value:QualityNewDebugRequest){
 if(props.blocked||busy.value||qualityBusy.value||pending.value||uncertain.value||!allowed.value||!identityCurrent()||value.sessionId!==props.sessionId||value.agentId!==props.agentId||value.version!==props.version)return;
 input.value='';modeConfirmed.value=false;tokenInput.value='';
 notice.value='已准备新的调试输入，原报告与执行回执仍保留。请填写新问题，并重新核对草稿与本人账本；尚未登记、执行或修改旧报告。';
 await nextTick();newDebugInput.value?.focus();newDebugInput.value?.scrollIntoView({block:'center',behavior:'smooth'});
}
async function prepareAfterFailedRun(value:FailedRunNewInput){
 const original=attempt.value;
 if(props.blocked||busy.value||qualityBusy.value||pending.value||uncertain.value||!ledgerReady.value||!allowed.value||!identityCurrent()||!original?.acknowledged||original.status!=='COMMITTED'||original.result?.run_state!=='failed'||value.sessionId!==props.sessionId||value.agentId!==props.agentId||value.version!==props.version||value.attemptId!==original.attempt_id||value.runId!==original.result.run_id||value.snapshotDigest!==original.snapshot_digest)return;
 input.value='';modeConfirmed.value=false;tokenInput.value='';
 notice.value='已切回新的调试输入，原失败回执和已保存配置仍保留。填写新问题并重新明确确认后，才会登记和执行新的调试；原登记不会重跑。';
 await nextTick();newDebugInput.value?.focus();newDebugInput.value?.scrollIntoView({block:'center',behavior:'smooth'});
}
function identityCurrent(){const actual=savedOperator();if(actual.tenant!==props.operator.tenant||actual.user!==props.operator.user||actual.role!==props.operator.role){clear();error.value='工作身份已变化，调试输入、输出和令牌已清空。';emit('authorization-lost');return false;}return true;}
function current(context:{id:number;scope:string}){return context.id===sequence&&context.scope===scope()&&identityCurrent();}
function definitive(e:unknown){return e instanceof ConsoleRequestError&&[400,401,403,404,409,422].includes(e.status);}
function deny(e:unknown){if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){clear();emit('authorization-lost');}}
async function call(path:string,method:string,body:unknown,context:{op:Operator;token:string;controller:AbortController}){
 const response=await fetch('/console'+path,{method,signal:context.controller.signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':context.op.user,'X-Console-Role':context.op.role,'X-Console-Tenant':context.op.tenant,'X-AI-User-Token':context.token},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：调试授权或回执未获确认，请只读恢复原登记。`);
 return await response.json() as unknown;
}
async function perform(action:(context:{id:number;scope:string;op:Operator;token:string;controller:AbortController})=>Promise<void>,timeout=20000){
 if(busy.value||!allowed.value||!identityCurrent())return;
 const token=tokenInput.value.trim();tokenInput.value='';if(!token){error.value='请提供本次调试用户令牌。';return;}
 controller?.abort();controller=new AbortController();const context={id:++sequence,scope:scope(),op:{...props.operator},token,controller};const timer=window.setTimeout(()=>context.controller.abort(),timeout);busy.value=true;error.value='';notice.value='';
 try{await action(context);}catch(e){if(current(context)){deny(e);error.value=e instanceof Error?e.message:'调试结果未取得可信回执。';}}finally{window.clearTimeout(timer);if(context.id===sequence)busy.value=false;}
}
function adopt(raw:unknown,id?:string){const row=parseBuilderDebugAttempt(raw,target(),id);if(attempt.value?.debug_id!==row.debug_id||row.result?.content_available===false){events.value=[];runEvidence.value=null;}attempt.value=row;recoveryId.value=row.attempt_id;return row;}
async function inspect(context:{id:number;scope:string;op:Operator;token:string;controller:AbortController}){
 if(!recoveryId.value)return;const id=recoveryId.value;const raw=await call(root()+'/attempts/'+encodeURIComponent(id),'GET',undefined,context);if(!current(context))return;adopt(raw,id);uncertain.value=false;notice.value='已只读恢复原调试回执，未重新登记或执行。';
}
async function readSourceAndLedger(){await perform(async context=>{
 const rawActive=await call(root()+'/attempts','GET',undefined,context);if(!current(context))return;const active=parseBuilderDebugActive(rawActive,target());busyOther.value=active.busyOther;ledgerReady.value=true;
 if(uncertain.value&&recoveryId.value){await inspect(context);return;}
 if(active.active){source.value=null;adopt(active.active);notice.value='已只读恢复本人既有登记，未重新登记或执行。';return;}
 if(active.previous){source.value=null;adopt(active.previous);notice.value='已从服务端书签恢复当前授权的原调试回执，未重新执行。';if(!active.previous.acknowledged||active.busyOther)return;try{const rawSource=await call(root()+'/source','GET',undefined,context);if(current(context))source.value=parseBuilderDebugSource(rawSource,target());}catch(e){if(!(e instanceof ConsoleRequestError&&e.status===404))throw e;notice.value+=' 当前版本不再可编辑，仍可核对原回执和质量来源。';}return;}
 if(active.busyOther){source.value=null;notice.value='当前用户在其他目标有未收口操作，本会话不会创建新登记。';return;}
 const rawSource=await call(root()+'/source','GET',undefined,context);if(!current(context))return;source.value=parseBuilderDebugSource(rawSource,target());attempt.value=null;events.value=[];
 notice.value='已核对当前已保存草稿与本人账本，尚未登记或执行。';
 });}
async function recover(){await perform(inspect);}
async function readEvents(){await perform(async context=>{const row=attempt.value;if(!row)return;events.value=[];const raw=await call(root()+'/attempts/'+row.attempt_id+'/events','GET',undefined,context);if(!current(context)||attempt.value?.attempt_id!==row.attempt_id)return;events.value=draftEvents(raw,row);notice.value='已读取该冻结快照的持久调试事件。';});}
async function readRunEvidence(){runEvidence.value=null;await perform(async context=>{const row=attempt.value;if(!row)return;try{const raw=await call(root()+'/attempts/'+row.attempt_id+'/run-evidence','GET',undefined,context);if(!current(context)||attempt.value?.attempt_id!==row.attempt_id)return;runEvidence.value=parseBuilderRunEvidence(raw,row,{sessionId:props.sessionId,operator:context.op});notice.value=runEvidence.value.complete?'已读取原冻结快照对应的实际Run来源；不代表当前来源授权或质量通过。':'原Run来源仍不完整，未展示为完整检索证据。';}catch(e){if(!current(context))return;runEvidence.value=null;if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){events.value=[];source.value=null;if(attempt.value)attempt.value=redactBuilderDebugContent(attempt.value);error.value='本次Run来源当前不可读取，旧来源内容已清空；仍可只读核对原登记并按真实回执收口。';return;}throw e;}});}
function open(kind:Pending['kind'],event:Event){
 if(busy.value||pending.value||uncertain.value||!allowed.value||!identityCurrent()||!tokenInput.value.trim())return;let item:Pending|undefined;
 if(kind==='prepare'){
  if(props.blocked||!source.value||!ledgerReady.value||busyOther.value||(attempt.value&&!attempt.value.acknowledged)||!modeConfirmed.value||!input.value.trim()||blockers.value.length)return;
  const id=crypto.randomUUID();recoveryId.value=id;item={kind,title:'确认登记当前草稿快照（尚未执行）',path:root()+'/attempts',id,scope:scope(),body:{attempt_id:id,text:input.value,expected_digest:source.value.snapshot_digest,mock_override:mode.value==='mock_only',execution_mode:mode.value}};
 }else{
  const row=attempt.value;if(!row||row.acknowledged)return;const body={fingerprint:row.fingerprint,revision:row.revision};const path=root()+'/attempts/'+row.attempt_id;
  if(kind==='execute'&&row.status==='PREPARED')item={kind,title:'确认执行已冻结草稿一次',path:path+'/execute',body,id:row.attempt_id,scope:scope()};
  if(kind==='cancel'&&row.status==='PREPARED')item={kind,title:'确认取消未执行登记并收口',path:path+'/acknowledge',body:{...body,cancel_prepared:true},id:row.attempt_id,scope:scope()};
  if(kind==='reconcile'&&row.status==='EXECUTING')item={kind,title:'核对中断执行，不重新派发',path:path+'/reconcile',body,id:row.attempt_id,scope:scope()};
  if(kind==='ack'&&(row.status==='COMMITTED'||row.status==='FAILED_UNKNOWN'&&unknownAck.value))item={kind,title:'本人确认当前调试结果并收口',path:path+'/acknowledge',body:{...body,acknowledge_unknown:row.status==='FAILED_UNKNOWN'&&unknownAck.value},id:row.attempt_id,scope:scope()};
 }
 if(item){origin=event instanceof SubmitEvent?event.submitter as HTMLElement:event.currentTarget as HTMLElement;pending.value=Object.freeze({...item,body:Object.freeze({...item.body})});void nextTick(()=>panel.value?.focus());}
}
function close(){if(busy.value)return;pending.value=null;void nextTick(()=>origin?.focus());}
async function confirm(){
 const item=pending.value;if(!item||busy.value||item.scope!==scope()||!identityCurrent())return;
 await perform(async context=>{
  try{const raw=await call(item.path,'POST',item.body,context);if(!current(context))return;const next=parseBuilderDebugAttempt(raw,target(),item.id);if(item.kind==='prepare'&&next.snapshot_digest!==item.body.expected_digest)throw new Error('调试登记快照发生变化，未采用结果。');adopt(next,item.id);pending.value=null;uncertain.value=false;modeConfirmed.value=false;notice.value=item.kind==='prepare'?'本次草稿已登记，尚未执行。':next.acknowledged?'本次调试回执已确认收口。':'已取得原调试回执；请读取事件并核对结果。';}
  catch(e){if(current(context)){pending.value=null;events.value=[];if(!definitive(e))uncertain.value=true;}throw e;}
 },item.kind==='execute'&&attempt.value?.execution_mode==='local_real'?210000:25000);
}
function mayLeave(){if(busy.value||unresolved.value){error.value='调试登记尚未收口，请先恢复原回执并确认，避免丢失恢复上下文。';return false;}return true;}
function unload(e:BeforeUnloadEvent){if(unresolved.value||busy.value){e.preventDefault();e.returnValue='';}}
watch(()=>scope(),clear,{immediate:true});watch(mode,()=>{modeConfirmed.value=false;});
onMounted(()=>{window.addEventListener('storage',identityCurrent);window.addEventListener('focus',identityCurrent);window.addEventListener('beforeunload',unload);});
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate((to,from)=>to.fullPath===from.fullPath||mayLeave());
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityCurrent);window.removeEventListener('focus',identityCurrent);window.removeEventListener('beforeunload',unload);});
const stateName=(state:string)=>({PREPARED:'已登记，尚未执行',EXECUTING:'执行中',COMMITTED:'已取得执行回执',FAILED_UNKNOWN:'结果未知',CANCELED:'已取消'} as Record<string,string>)[state]??state;
</script>
<template>
 <section class="session-debug panel" aria-label="同会话草稿调试" :aria-busy="busy"><div class="debug-heading"><h2>调试这个草稿</h2><router-link :to="{path:'/manage/draft-debug',query:{agent:agentId,version}}">打开完整草稿调试台</router-link></div><p class="muted">目标 {{agentId}} · {{version}}。复用当前用户的隔离调试账本；同一目标的其他搭建会话可以恢复相同登记，并非会话独占。不会自动发布或执行。</p>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><p v-if="!allowed" role="alert">当前身份没有调试草稿的管理权限。</p>
  <label>本次会话调试用户令牌<input v-model="tokenInput" type="password" autocomplete="off" :disabled="busy||!!pending" /></label><p class="muted">仅本次操作使用，发送后立即清空，不写会话或本地存储。执行真实模型或工具前仍需原权限及审批。</p>
  <button type="button" :disabled="busy||qualityBusy||!!pending||!allowed||!tokenInput.trim()" @click="readSourceAndLedger">核对会话草稿与本人调试账本</button><p v-if="source">已核对冻结源摘要：<code>{{source.snapshot_digest}}</code></p><p v-if="busyOther" role="status">其他目标存在未收口操作，请在原调试台恢复，不会在此创建新登记。</p>
  <section v-if="uncertain" class="debug-unknown" aria-label="会话调试未知恢复"><h3>调试结果待核对</h3><p>原登记 {{recoveryId}} 未取得可信回执。只读恢复不会重新登记或执行，不能把超时当作未发生。</p></section>
  <form @submit.prevent="open('prepare',$event)"><fieldset :disabled="busy||!!pending||unresolved||blocked||!ledgerReady||busyOther||!source||!allowed"><label>本次草稿执行模式<select v-model="mode" aria-label="本次草稿执行模式"><option value="local_real">本地真实隔离执行</option><option value="mock_only">本机 Mock 回显</option></select></label><p class="muted">真实隔离表示平台实际运行该草稿；是否调用语言模型取决于草稿配置，Mock不会因此变成模型推理。</p><label>本次会话调试输入<textarea ref="newDebugInput" v-model="input" rows="3" maxlength="8192" /></label><label class="check"><input v-model="modeConfirmed" type="checkbox" />{{mode==='local_real'?'确认使用公开合成输入并按当前草稿真实隔离执行':'确认仅使用本机Mock回显；不证明源模型、工具或检索已运行'}}</label><ul v-if="blockers.length"><li v-for="reason in blockers" :key="reason">{{reason}}</li></ul><button type="submit" :disabled="!modeConfirmed||!input.trim()||!tokenInput.trim()||!!blockers.length">登记本次会话草稿调试</button></fieldset></form>
  <section v-if="attempt" aria-label="会话调试精确回执"><h3>{{stateName(attempt.status)}}</h3><p>登记 {{attempt.attempt_id}} · revision {{attempt.revision}} · {{attempt.execution_mode==='local_real'?'真实隔离执行':'Mock回显'}}</p><p>Token：{{metrics.tokens??'未知'}} · 耗时：{{metrics.elapsed===null?'未知':metrics.elapsed+' ms'}} · {{metrics.cost}}</p><p v-if="attempt.acknowledged">本次调试回执已确认收口；Run是否完成以实际权威状态为准。</p><div class="debug-actions"><button v-if="attempt.status==='PREPARED'&&!attempt.acknowledged" :disabled="busy||!!pending||uncertain||!tokenInput.trim()" @click="open('execute',$event)">执行此已登记调试一次</button><button v-if="attempt.status==='PREPARED'&&!attempt.acknowledged" :disabled="busy||!!pending||uncertain||!tokenInput.trim()" @click="open('cancel',$event)">取消此未执行登记</button><button v-if="attempt.status==='EXECUTING'" :disabled="busy||!!pending||uncertain||!tokenInput.trim()" @click="open('reconcile',$event)">核对本次中断执行</button><button :disabled="busy||!!pending||!tokenInput.trim()" @click="readEvents">读取本次持久调试事件</button></div><label v-if="attempt.status==='FAILED_UNKNOWN'" class="check"><input v-model="unknownAck" type="checkbox" />我已核对未知结果，确认不会重跑原登记</label><button v-if="!attempt.acknowledged&&['COMMITTED','FAILED_UNKNOWN'].includes(attempt.status)" :disabled="busy||!!pending||uncertain||!tokenInput.trim()||(attempt.status==='FAILED_UNKNOWN'&&!unknownAck)" @click="open('ack',$event)">本人确认本次会话调试回执</button><router-link v-if="qualityHref" :to="qualityHref" class="button">将此真实隔离 Run 固化为评测用例</router-link><router-link v-if="typeof attempt.result?.run_id==='string'" :to="{path:'/manage/runs',query:{run:attempt.result.run_id}}" class="button">查看此隔离 Run 的实际状态</router-link></section>
  <BuilderFailedRunHint v-if="attempt" :operator="operator" :session-id="sessionId" :agent-id="agentId" :version="version" :attempt="attempt" :events="events" :ledger-ready="ledgerReady" :uncertain="uncertain" :blocked="blocked||busy||qualityBusy||!!pending||!allowed" @request-new-input="prepareAfterFailedRun" />
  <button v-if="recoveryId" type="button" :disabled="busy||!!pending||!tokenInput.trim()" @click="recover">只读恢复本次原调试登记</button>
  <section v-if="answerReview" class="answer-review" aria-label="实际回答人工核对"><h3>核对这次实际回答</h3><p>本次执行已完成；这不代表回答符合你的需求，也不代表质量评测通过。请对照下方原始输出核对，页面不会自动判定答案正确或错误。</p><p v-if="!answerReview.acknowledged">若需另开调试，请先在原回执处明确确认收口；确认收口仅记录已查看回执，不认可答案正确。</p><p v-else-if="!answerReview.canPrepareNewInput">请先只读核对原登记、本人账本和当前可编辑草稿；其他目标未收口或当前版本不可编辑时不能登记新调试，未知结果不自动重跑。</p><label class="answer-choice"><input v-model="answerReviewConsent" type="checkbox" :disabled="blocked||busy||qualityBusy||!!pending||!answerReview.canPrepareNewInput" />我已核对原回答，保留原回执并准备新的调试输入</label><button type="button" :disabled="blocked||busy||qualityBusy||!!pending||!answerReview.canPrepareNewInput||!answerReviewConsent" @click="prepareAfterAnswerReview">填写新的调试输入，保留这次回答</button><p>本操作只清空本页输入并移动焦点；不会重跑原登记、改写已保存配置、固化用例或发布。</p></section>
  <section v-if="events.length" aria-label="会话草稿实际输出"><h3>持久调试输出与证据</h3><pre v-if="output">{{output}}</pre><details><summary>查看实际事件（{{events.length}}）</summary><ol><li v-for="event in events" :key="event.seq"><strong>{{event.seq}} · {{event.type}}</strong><pre>{{JSON.stringify(event.payload,null,2)}}</pre></li></ol></details></section>
  <button v-if="attempt?.execution_mode==='local_real'&&typeof attempt.result?.run_id==='string'" type="button" :disabled="busy||!!pending||!tokenInput.trim()" @click="readRunEvidence">读取原Run检索与生成来源</button>
  <section v-if="runEvidence" aria-label="原Run来源读取回执"><p>实际Run状态：{{runEvidence.runState}} · {{runEvidence.complete?'来源读取完整':'来源尚不完整'}}</p><p v-if="runEvidence.complete&&!runEvidence.reference">此原冻结快照没有RAG引用，不声称存在检索来源。</p><RagSources :value="runEvidence.evidence" :answer="output" /><details><summary>查看原Run持久来源事件</summary><pre>{{JSON.stringify(runEvidence.items,null,2)}}</pre></details></section>
  <BuilderQualityCapture v-if="qualityHref&&typeof attempt?.result?.run_id==='string'" :operator="operator" :session-id="sessionId" :agent-id="agentId" :version="version" :run-id="attempt.result.run_id" :blocked="busy||!!pending||uncertain" @request-new-debug="prepareNewDebug" @busy-change="qualityBusy=$event" @authorization-lost="clear();emit('authorization-lost')" />
  <section v-if="pending" ref="panel" role="alertdialog" aria-label="会话草稿调试操作确认" tabindex="-1" class="debug-confirm" @keydown.esc.stop.prevent="close"><h3>{{pending.title}}</h3><p>{{agentId}} · {{version}}，登记 {{pending.id}}。只有本次明确确认才提交，不自动重发。</p><button :disabled="busy" @click="confirm">确认本次会话调试操作</button><button :disabled="busy" @click="close">取消本次调试确认</button></section>
 </section>
</template>
<style scoped>
.answer-review{border-left:4px solid #426d68;padding:12px;margin-block:16px;min-width:0}.answer-choice{display:flex;align-items:flex-start;gap:8px}.answer-choice input{flex:none}.session-debug{margin:20px 0;min-width:0}.debug-heading,.debug-actions{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.debug-heading h2{font-size:1.15rem}label{display:block;margin:14px 0}label input:not([type=checkbox]),textarea,select{display:block;box-sizing:border-box;width:100%;margin-top:6px}.check{display:flex;gap:8px;align-items:start}fieldset{border:0;padding:0;min-width:0}.session-debug p,.session-debug code{overflow-wrap:anywhere}.session-debug button,.session-debug a{max-width:100%;overflow-wrap:anywhere;margin:6px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;background:#f4f6f9;padding:12px;max-width:100%;box-sizing:border-box}.debug-unknown{padding:12px;border-left:4px solid #b7791f;background:#fffbeb}.debug-confirm{border:2px solid #426d68;padding:16px;border-radius:8px;margin:16px 0}.debug-confirm:focus-visible{outline:3px solid #2d6a63;outline-offset:3px}@media(max-width:700px){.debug-heading{display:block}}
</style>
