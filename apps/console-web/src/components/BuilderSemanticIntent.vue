<script setup lang="ts">
import {builderInputLength} from '../builder-full-input';
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {object,parseSemanticHistory,parseSemanticTurn,semanticDigest,semanticClarification,semanticReplyContext,semanticRevisionEvidence,semanticCurrentResource,semanticRevisionLabel,semanticConfirmationTarget,parseSemanticConfirmationResult,parseSemanticConfirmationRead,reconcileSemanticConfirmationRead,parseSemanticLogicalCancel,semanticLogicalCancelInfo,abortSemanticLocalWait,type SemanticConfirmationRead,type SemanticTurn} from '../builder-semantic-intent';
import {parseSemanticPlanningEvidence,semanticPlanningEvidenceTarget,type SemanticPlanningEvidence} from '../builder-semantic-planning-evidence';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;expectedRevision:number;sessionRevision?:number;blocked:boolean}>();
const emit=defineEmits<{(event:'busy-change',value:boolean):void;(event:'authorization-lost'):void;(event:'proposal-created'):void;(event:'semantic-session',value:boolean):void}>();
const token=ref(''),message=ref(''),busy=ref(false),error=ref(''),notice=ref(''),rows=ref<SemanticTurn[]>([]),ready=ref(false),otherActive=ref(false),pendingAction=ref(false),unknownRequest=ref<{kind:'plan'|'intent'|'cancel';requestId:string;turnId?:string}|null>(null);
const composer=ref<HTMLTextAreaElement|null>(null),credentialInput=ref<HTMLInputElement|null>(null);
const localWaitEnded=ref(false),planningEvidence=ref<SemanticPlanningEvidence|null>(null);
const consumerConfirmed=ref(false),consumerStates=ref<Record<string,SemanticConfirmationRead>>({});
const syntheticConfirmed=ref(false),intentConfirmed=ref(false),templateConfirmed=ref(false),cancelConfirmed=ref(false);
let sequence=0,controller:AbortController|null=null;
const target=()=>({sessionId:props.sessionId,agentId:props.agentId,version:props.version,expectedRevision:props.expectedRevision,operator:{...props.operator}});
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version,props.expectedRevision,props.sessionRevision]);
const inputLength=computed(()=>builderInputLength(message.value));
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const latest=computed(()=>rows.value.at(-1)??null),preview=computed(()=>latest.value?.semantic_preview??null);
watch(()=>latest.value?.id,()=>{planningEvidence.value=null;});
const cancelledRuntime=computed(()=>latest.value?.state==='cancelled'&&['builder-semantic-extract-v5','builder-semantic-extract-v6','builder-semantic-extract-v7','builder-semantic-extract-v8','builder-semantic-extract-v9'].includes(String(latest.value.input.semantic_extract_protocol))?semanticLogicalCancelInfo(latest.value):null);
const confirmationTarget=computed(()=>semanticConfirmationTarget(latest.value));
const confirmationState=computed(()=>latest.value?consumerStates.value[latest.value.id]??null:null);
const consumerUnknown=computed(()=>Object.values(consumerStates.value).some(value=>value.state==='unknown'));
const replyContext=computed(()=>semanticReplyContext(latest.value));
const latestClarification=computed(()=>latest.value?semanticClarification(latest.value):null);
const revisionEvidence=computed(()=>semanticRevisionEvidence(preview.value));
const currentResource=computed(()=>semanticCurrentResource(preview.value));
const compactResourceWire=computed(()=>['builder-semantic-extract-v8','builder-semantic-extract-v9'].includes(String(preview.value?.extract_protocol)));
const roleClaimPolicy=computed(()=>preview.value?.extract_protocol==='builder-semantic-extract-v9');
const exactQuoteSpans=computed(()=>['builder-semantic-extract-v6','builder-semantic-extract-v7','builder-semantic-extract-v8','builder-semantic-extract-v9'].includes(String(preview.value?.extract_protocol)));
const selectorLowering=computed(()=>preview.value?.extract_protocol==='builder-semantic-extract-v4');
const visibleEvidence=computed(()=>{const p=preview.value?.resource_preview;if(!object(p))return null;return {current_profile:p.current_profile,current_context_digest:p.current_context_digest,bound_extraction:p.bound_extraction,semantic_truth_verified:p.semantic_truth_verified,human_intent_confirmed:p.human_intent_confirmed};});
const awaitingIntent=computed(()=>latest.value?.state==='planning'&&!!preview.value?.candidate);
const unresolved=computed(()=>consumerUnknown.value||otherActive.value||!!unknownRequest.value||rows.value.some(r=>['planning','unknown'].includes(r.state)));
const canPlan=computed(()=>allowed.value&&!props.blocked&&!busy.value&&ready.value&&!unresolved.value&&!pendingAction.value&&!!token.value.trim()&&!!message.value.trim()&&inputLength.value<=2000&&syntheticConfirmed.value);
const canCancel=computed(()=>ready.value&&allowed.value&&!props.blocked&&!busy.value&&!pendingAction.value&&!otherActive.value&&!!latest.value&&['planning','unknown'].includes(latest.value.state)&&!!token.value.trim()&&cancelConfirmed.value);
const canConfirm=computed(()=>ready.value&&allowed.value&&!props.blocked&&!busy.value&&!unknownRequest.value&&!pendingAction.value&&awaitingIntent.value&&!!token.value.trim()&&intentConfirmed.value&&(!preview.value?.template_additions.length||templateConfirmed.value));
const canReadConsumer=computed(()=>ready.value&&allowed.value&&!props.blocked&&!busy.value&&!otherActive.value&&!pendingAction.value&&!!confirmationTarget.value&&!!token.value.trim());
const canStartConsumer=computed(()=>canReadConsumer.value&&confirmationState.value?.state==='not_started'&&confirmationState.value.request_issued===false&&consumerConfirmed.value);
watch(()=>busy.value||unresolved.value,value=>emit('busy-change',value),{immediate:true});
const root=()=>'/builder/semantic/sessions/'+encodeURIComponent(props.sessionId)+'/turns';
function focusFreshInput(){
 // Focus only: cancellation success must not clear unknown or mark unread history ready.
 if(ready.value&&!pendingAction.value&&!unresolved.value&&!props.blocked)composer.value?.focus();else credentialInput.value?.focus();
}
defineExpose({focusFreshInput});
function resetChoices(){consumerConfirmed.value=false;intentConfirmed.value=false;templateConfirmed.value=false;cancelConfirmed.value=false;}
function clear(){planningEvidence.value=null;sequence++;controller?.abort();token.value='';message.value='';rows.value=[];consumerStates.value={};localWaitEnded.value=false;ready.value=false;otherActive.value=false;pendingAction.value=false;unknownRequest.value=null;busy.value=false;syntheticConfirmed.value=false;resetChoices();error.value='';notice.value='';emit('busy-change',false);}
function identityCurrent(){const op=savedOperator();if(op.user!==props.operator.user||op.tenant!==props.operator.tenant||op.role!==props.operator.role){clear();error.value='工作身份已变化，原语义内容和令牌已清空。请重新打开当前会话。';emit('semantic-session',false);emit('authorization-lost');return false;}return true;}
function isCurrent(c:{id:number;scope:string}){return c.id===sequence&&c.scope===scope()&&identityCurrent();}
function definitive(e:unknown){return e instanceof ConsoleRequestError&&[400,401,403,404,409,422].includes(e.status);}
function begin(){if(busy.value||!allowed.value||!identityCurrent())return null;const credential=token.value.trim();token.value='';if(!credential){error.value='请提供本次语义操作用户令牌。';return null;}controller?.abort();controller=new AbortController();const context={id:++sequence,scope:scope(),op:{...props.operator},credential,controller};busy.value=true;localWaitEnded.value=false;error.value='';notice.value='';resetChoices();return context;}
async function call(path:string,method:string,body:unknown,c:NonNullable<ReturnType<typeof begin>>){
 const response=await fetch('/console'+path,{method,signal:c.controller.signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':c.op.user,'X-Console-Tenant':c.op.tenant,'X-Console-Role':c.op.role,'X-AI-User-Token':c.credential},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：本次语义操作未获确认，请只读核对原请求。`);
 return await response.json() as unknown;
}
function deny(e:unknown){if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){clear();emit('authorization-lost');}}
function adopt(turn:SemanticTurn){emit('semantic-session',true);rows.value=[...rows.value.filter(t=>t.id!==turn.id),turn];resetChoices();}
async function read(){
 const c=begin();if(!c)return;ready.value=false;const timer=window.setTimeout(()=>c.controller.abort(),20000);
 try{const raw=await call(root(),'GET',undefined,c);if(!isCurrent(c))return;const data=parseSemanticHistory(raw,target());rows.value=data.turns;emit('semantic-session',data.turns.length>0);otherActive.value=data.otherActive;pendingAction.value=typeof data.pendingActionId==='string'&&!!data.pendingActionId;ready.value=true;
  const uncertain=unknownRequest.value;if(uncertain){const original=rows.value.find(r=>r.request_id===uncertain.requestId||(uncertain.kind==='intent'&&r.result?.decision==='propose'||uncertain.kind==='cancel'&&r.state==='cancelled')&&r.id===uncertain.turnId);
   if(original&&original.state!=='unknown'&&(original.state!=='planning'||!!original.semantic_preview)){unknownRequest.value=null;if(original.result?.decision==='propose')emit('proposal-created');notice.value='已读取原请求的持久回执，没有重新规划或保存。';}
   else notice.value='原请求结果仍未收口；只读核对不证明请求未执行，禁止自动重投。';
  }else notice.value='已读取当前会话的原语义记录，未调用模型、保存或发布。';
 }catch(e){if(isCurrent(c)){ready.value=false;deny(e);error.value=e instanceof Error?e.message:'原语义记录读取失败。';}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
async function plan(){
 if(!canPlan.value||!identityCurrent())return;const original=message.value,requestId=crypto.randomUUID();const c=begin();if(!c)return;const timer=window.setTimeout(()=>c.controller.abort(),150000);
 try{const raw=await call(root(),'POST',{request_id:requestId,message:original,expected_revision:props.expectedRevision},c);if(!isCurrent(c))return;if(!object(raw))throw new Error('语义响应不可核验。');const turn=parseSemanticTurn(raw.turn,target());if(turn.request_id!==requestId||turn.input.message!==original)throw new Error('服务端原请求与本次完整需求不一致。');adopt(turn);message.value='';syntheticConfirmed.value=false;notice.value=turn.semantic_preview?.candidate?'已取得完整待核对方案；尚未生成待保存提案，也没有保存或执行。':'本轮尚需澄清，请阅读原问题后明确补充，不会自动改写需求。';
 }catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'语义规划结果未知。';if(!definitive(e))unknownRequest.value={kind:'plan',requestId};}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
async function confirmIntent(){
 if(!canConfirm.value||!latest.value||!preview.value||!identityCurrent())return;const turn=latest.value,p=preview.value,requestId=crypto.randomUUID();const c=begin();if(!c)return;const timer=window.setTimeout(()=>c.controller.abort(),30000);
 try{const raw=await call(root()+'/'+encodeURIComponent(turn.id)+'/intent-confirm','POST',{request_id:requestId,preview_digest:p.preview_digest,candidate_digest:p.candidate_digest,template_profile_digest:p.template_profile_digest},c);if(!isCurrent(c))return;
  if(!object(raw)||!object(raw.action)||!object(raw.session)||raw.session.id!==props.sessionId||raw.session.pending_action_id!==raw.action.id||typeof raw.action.id!=='string'||!semanticDigest(raw.action.payload_digest)||raw.action.state!=='pending')throw new Error('人工意图确认回执与待保存提案不一致。');
  pendingAction.value=true;adopt({...turn,state:'completed',result:{decision:'propose',action_id:raw.action.id,saved:false,human_intent_confirmed:true}});notice.value='已按本次明确确认生成待保存提案。Agent 草稿尚未保存，请继续在待确认差异区确认保存。';emit('proposal-created');
 }catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'意图确认结果未知。';if(!definitive(e))unknownRequest.value={kind:'intent',requestId,turnId:turn.id};}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
async function cancelOriginal(){
 if(!canCancel.value||!latest.value||!identityCurrent())return;const turn=latest.value;const c=begin();if(!c)return;const timer=window.setTimeout(()=>c.controller.abort(),30000);
 try{const raw=await call(root()+'/'+encodeURIComponent(turn.id)+'/cancel','POST',{input_digest:turn.input_digest},c);if(!isCurrent(c))return;if(!object(raw))throw new Error('原请求取消回执不可核验。');const cancelled=parseSemanticLogicalCancel(raw.turn,turn,target()),info=semanticLogicalCancelInfo(cancelled);adopt(cancelled);unknownRequest.value=null;message.value='';syntheticConfirmed.value=false;notice.value=info.isV5?'已逻辑收口这个原语义请求并阻止采用迟到提案；原Runtime准入结果仍未知，不证明原Run或远端推理已物理停止。请只读核对原Runtime，不重投原请求。':'已明确放弃这个原语义请求并保留记录。仅为逻辑取消，不证明远端推理已物理停止；未创建或执行 Agent。';
 }catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'原请求逻辑取消结果未知。';if(!definitive(e))unknownRequest.value={kind:'cancel',requestId:turn.request_id,turnId:turn.id};}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
function endLocalWait(){if(abortSemanticLocalWait(controller,busy.value))localWaitEnded.value=true;}
async function readPlanningEvidence(turn:SemanticTurn){
 if(busy.value||!allowed.value||!token.value.trim()||!semanticPlanningEvidenceTarget(turn,target()))return;const c=begin();if(!c)return;planningEvidence.value=null;const timer=window.setTimeout(()=>c.controller.abort(),30000);
 try{const raw=await call(root()+'/'+encodeURIComponent(turn.id)+'/runtime-evidence','GET',undefined,c);if(!isCurrent(c))return;const checked=await parseSemanticPlanningEvidence(raw,turn,target());if(!isCurrent(c))return;planningEvidence.value=checked;notice.value='已只读核对原受管规划证据；没有创建Run、重投规划或授权后续动作，未知请求仍需原入口核对。';}
 catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'原受管规划证据当前不可读取。';}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
function consumerPath(turnId:string){return root()+'/'+encodeURIComponent(turnId)+'/confirmation-consumer';}
async function readConsumer(){
 if(!canReadConsumer.value||!latest.value)return;const turn=latest.value,c=begin();if(!c)return;if(!consumerStates.value[turn.id]?.request_issued){const fresh={...consumerStates.value};delete fresh[turn.id];consumerStates.value=fresh;}const timer=window.setTimeout(()=>c.controller.abort(),30000);
 try{const raw=await call(consumerPath(turn.id),'GET',undefined,c);if(!isCurrent(c))return;const checked=parseSemanticConfirmationRead(raw,turn,target());const result=reconcileSemanticConfirmationRead(consumerStates.value[turn.id],checked);consumerStates.value={...consumerStates.value,[turn.id]:result};notice.value=result.state==='completed'?'已读取原保存结果的受管子Run回执，没有重新派发。':result.state==='unknown'?'原保存结果读取仍待核对，只读查询不会重投或解除未知锁。':'服务端确认尚未派发该读取请求；请核对范围后决定是否记录只读子Run。';
 }catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'原保存结果读取状态未知。';}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
async function startConsumer(){
 if(!canStartConsumer.value||!latest.value)return;const turn=latest.value,c=begin();if(!c)return;consumerStates.value={...consumerStates.value,[turn.id]:{protocol:'builder-semantic-confirmation-consumer-read-v1',session_id:props.sessionId,turn_id:turn.id,state:'unknown',result:null,request_issued:true,retry_automatically:false}};const timer=window.setTimeout(()=>c.controller.abort(),150000);
 try{const raw=await call(consumerPath(turn.id),'POST',undefined,c);if(!isCurrent(c))return;const result=parseSemanticConfirmationResult(raw,turn,target());consumerStates.value={...consumerStates.value,[turn.id]:{protocol:'builder-semantic-confirmation-consumer-read-v1',session_id:props.sessionId,turn_id:turn.id,state:'completed',result,request_issued:true,retry_automatically:false}};notice.value='已记录读取原人工保存结果的新受管子Run；不是原Run续跑，也未授权后续业务动作。';
 }catch(e){if(isCurrent(c)){deny(e);error.value=e instanceof Error?e.message:'读取原保存结果的请求未知。';notice.value='本次读取已派发或结果未知，请只读核对原读取回执；不会自动创建第二次请求。';}}
 finally{window.clearTimeout(timer);if(c.id===sequence)busy.value=false;}
}
function identityEvent(){void identityCurrent();}
watch(scope,clear);
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
const pretty=(value:unknown)=>JSON.stringify(value,null,2);
</script>
<template>
 <section class="semantic-intent panel" aria-label="自然语言语义搭建" :aria-busy="busy">
  <h2>通过自然语言准备 Agent 配置</h2><p>当前仅用于公开合成验证。远端模型理解需求；目标 Agent 使用当前核验的本地文本模型。规划、确认配置含义和保存草稿分别操作，不会自动运行或发布。</p>
  <button v-if="busy" type="button" :disabled="localWaitEnded" @click="endLocalWait">结束等待并核对原请求</button><p v-if="localWaitEnded" role="status">仅结束本页面等待，不证明原HTTP、Runtime或远端推理已停止。原请求标识及已派发锁保留；请重新提供令牌，只读核对原请求后再决定是否显式逻辑取消，不重投。</p>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <label>本次语义操作用户令牌<input ref="credentialInput" v-model="token" type="password" autocomplete="off" :disabled="busy||!allowed" /></label><p class="muted">每次操作开始即清空令牌，不保存到会话或本地存储。</p>
  <button type="button" @click="read" :disabled="busy||!allowed||!token.trim()">只读核对原语义请求</button>
  <button v-if="latest&&semanticPlanningEvidenceTarget(latest,target())" type="button" :disabled="busy||!allowed||!token.trim()" @click="readPlanningEvidence(latest)">读取原受管规划执行证据</button>
  <section v-if="planningEvidence" aria-label="原受管规划只读执行证据"><h3>读取时原规划状态：{{planningEvidence.runtime.state}}</h3><p>原轮次：<code>{{planningEvidence.turn_id}}</code>；原Run：<code>{{planningEvidence.run_id}}</code>。本次读取不创建Run、不重新推理、不保存配置，也不改变未知请求或原保存结果读取锁。</p><p>执行完成也不代表模型判断正确或已获发布资格；尚在提交或执行中时不能推断已取得提案。</p><details><summary>查看原模型响应与错误（只读）</summary><pre>{{pretty(planningEvidence.runtime.model_evidence)}}</pre></details><details><summary>查看原受管规划结果（只读）</summary><pre>{{pretty(planningEvidence.runtime.result)}}</pre></details></section>
  <p v-if="unknownRequest" role="status">原请求 {{unknownRequest.requestId}} 结果待核对。不会因超时创建第二次规划或确认请求，请只读恢复。</p>
  <p v-if="otherActive" role="status">该会话有其他未收口规划，请先在原入口恢复，不在此重发。</p>
  <p v-if="pendingAction" role="status">已有待保存提案，请先在待确认差异区完成保存或取消。</p>
  <details v-if="rows.length" aria-label="已核对的完整语义历史"><summary>查看当前会话完整语义历史（{{rows.length}}轮）</summary><p>以下保留原始人类需求与持久问题。历史记录不代表仍可采用的配置，也不会替代当前授权、配置确认或保存。</p><ol><li v-for="turn in rows" :key="turn.id"><article :aria-label="'历史轮次 '+turn.request_id"><h3>原请求 {{turn.request_id}}</h3><p>状态：{{turn.state}}</p><h4>原始人类需求</h4><pre>{{turn.input.message}}</pre><template v-if="semanticClarification(turn).modelQuestion"><h4>模型原始问题</h4><pre>{{semanticClarification(turn).modelQuestion}}</pre></template><template v-if="semanticClarification(turn).serviceBlock"><h4>服务端兼容阻断</h4><p>{{semanticClarification(turn).serviceBlock}}</p></template><template v-if="semanticClarification(turn).serviceQuestion"><h4>服务端补充说明</h4><pre>{{semanticClarification(turn).serviceQuestion}}</pre></template><button v-if="semanticPlanningEvidenceTarget(turn,target())" type="button" :disabled="busy||!allowed||!token.trim()" @click="readPlanningEvidence(turn)">读取这一轮原受管规划执行证据</button></article></li></ol></details>
  <section v-if="replyContext" aria-label="本次澄清回复上下文"><h3>回复上一轮明确问题</h3><p>原请求：{{replyContext.requestId}}。请在下方填写本轮完整原始回复；此前问题与需求会保留在同一会话，不会替你填写答案或自动保存。</p><template v-if="replyContext.modelQuestion"><h4>模型原始问题</h4><pre>{{replyContext.modelQuestion}}</pre></template><template v-if="replyContext.serviceBlock"><h4>服务端兼容阻断</h4><p>{{replyContext.serviceBlock}}</p></template><template v-if="replyContext.serviceQuestion"><h4>服务端补充说明</h4><pre>{{replyContext.serviceQuestion}}</pre></template></section>
  <form @submit.prevent="plan"><fieldset :disabled="busy||blocked||!allowed||!ready||unresolved||pendingAction">
   <label>本次自然语言完整需求<textarea ref="composer" v-model="message" rows="5" :aria-invalid="inputLength>2000" aria-describedby="semantic-input-limit" /></label>
   <p id="semantic-input-limit" :role="inputLength>2000?'alert':undefined">{{inputLength}} / 2000 字符。保留完整原文；超限请自行精简，不会截断或自动分次发送。</p>
   <label class="check"><input v-model="syntheticConfirmed" type="checkbox" />确认仅发送公开合成验证需求，由模型规划；尚未授权保存、运行或发布</label>
   <button type="submit" :disabled="!canPlan">规划这次完整需求一次</button>
  </fieldset></form>
  <section v-if="confirmationTarget" aria-label="原保存结果受管读取"><h3>核对原人工保存结果</h3><p>只有原人工保存已完成且当前配置未变化，服务端才允许记录新的只读受管子Run。该操作不调用模型、不保存配置，也不授权调试、发布或其他后续动作。</p><p>原规划父Run：<code>{{confirmationTarget.parentRunId}}</code>；原人工动作：<code>{{confirmationTarget.actionId}}</code></p><button type="button" :disabled="!canReadConsumer" @click="readConsumer">只读核对原保存结果读取回执</button><p v-if="!confirmationState" role="status">请先只读核对原读取状态；尚未确认可派发，不会自动创建Run。</p><p v-else-if="confirmationState.state==='unknown'" role="status">原读取请求已派发或结果未知。只读历史不会解除此锁；请核对原读取回执，不重新派发。</p><p v-else-if="confirmationState.state==='not_started'" role="status">服务端确认尚未派发原保存结果读取请求。</p><template v-if="confirmationState?.state==='completed'&&confirmationState.result"><p role="status">原保存结果读取已完成。</p><p>新读取子Run：<code>{{confirmationState.result.run_id}}</code></p><p>父Run：<code>{{confirmationState.result.result.parent_run_id}}</code>；原人工动作：<code>{{confirmationState.result.result.action_id}}</code>；保存revision：{{confirmationState.result.result.saved_revision}}</p><p>同Run续跑：否（same_run_resume=false）。后续动作授权：否（authorizes_actions=false）。</p></template><label class="check"><input v-model="consumerConfirmed" type="checkbox" :disabled="!canReadConsumer||confirmationState?.state!=='not_started'" />我明确核对原人工保存结果，允许记录一次只读新子Run；不授权后续业务动作</label><button type="button" :disabled="!canStartConsumer" @click="startConsumer">核对原保存结果并记录受管读取</button></section>
  <section v-if="latest" aria-label="原语义请求与配置方案"><h3>原请求 {{latest.request_id}}</h3><p>状态：{{latest.state==='planning'&&preview?.candidate?'等待确认配置含义':latest.state}}</p><details><summary>查看原始完整需求</summary><pre>{{latest.input.message}}</pre></details>
   <section v-if="latest.result?.decision==='clarify'" aria-label="本轮澄清与兼容结果" role="status"><p>本轮需要明确补充，尚未保存配置。</p><template v-if="latestClarification?.modelQuestion"><h4>模型原始问题</h4><pre>{{latestClarification.modelQuestion}}</pre></template><template v-if="latestClarification?.serviceBlock"><h4>服务端兼容阻断</h4><p>{{latestClarification.serviceBlock}}</p></template><template v-if="latestClarification?.serviceQuestion"><h4>服务端补充说明</h4><pre>{{latestClarification.serviceQuestion}}</pre></template></section>
   <template v-if="preview?.raw_candidate"><p v-if="selectorLowering">模型返回原文引用选择；系统按事先约定的解析规则得到以下配置，不能将这些派生值当作模型直接生成的内容。</p><details open><summary>{{currentResource?'需求与当前资源组合方案（尚未保存）':'原文绑定配置预览'}}</summary><pre>{{pretty(preview.raw_candidate)}}</pre></details></template>
   <section v-if="currentResource" aria-label="当前授权资源与运行模板建议"><h4>当前授权资源与运行模板建议</h4><p v-if="roleClaimPolicy">“配置请求”仅是模型对需求角色的未核验判断，不是已获你确认、当前权限或执行授权；仍须核对完整方案并明确确认。</p><p v-if="compactResourceWire">模型提交命名字段的紧凑编辑；系统按事先约定的映射得到完整来源记录。派生长字段不是模型直接输出，不会根据省略字段猜测保留或补齐。</p><p>以下模型、执行方式及运行配置来自当前授权目录，不是你原文中提供的内部值。你无需复制模型别名、执行内核或JSON到需求里；选择资源不代表已保存或获准执行。</p><p>建议使用当前可用的本地文本模型；运行模板仅适用于当前已核验能力范围。</p><details><summary>查看当前目录与模板技术来源（只读）</summary><pre>{{pretty(currentResource)}}</pre></details></section>
   <section v-if="revisionEvidence.length" aria-label="明确保留与更正的来源证据"><h4>本轮配置来源与变更范围</h4><p v-if="exactQuoteSpans">{{currentResource?'模型选择原文意图与当前目录引用；字段位置由服务器按唯一原文定位规则解析，不是模型直接输出坐标，也没有修补原文。':'模型仅选择原文引用；字段位置由服务器按唯一原文定位规则解析，不是模型直接输出坐标，也没有修补原文。'}}</p><p v-if="currentResource">每个字段明确区分人类原文、当前目录选择与待采用模板；模板填充不冒充人类原始配置。</p><p>下列值由系统按其明确来源解析，并非模型直接生成。保留必须有明确原文依据；更正须绑定被替代字段。来源可定位不代表语义判断正确，仍需你核对完整配置并确认。</p><ol><li v-for="item in revisionEvidence" :key="item.field"><h4>{{item.field}}：{{semanticRevisionLabel(item)}}</h4><p>原人类轮次：{{item.turn_id}}；来源引用：{{item.source_ref}}</p><p v-if="item.supersedes">被替代或明确保留的基线字段引用：{{item.supersedes}}</p><details><summary>查看此字段原文与解析值</summary><h5>原始人类依据</h5><pre>{{item.original_quote}}</pre><p v-if="item.value_origin">值来源：{{item.value_origin==='current_catalog_selection'?'当前授权目录，不是人类原文值':'待明确采用的运行模板，当前原始配置为空'}}</p><h5>准备保存的字段值</h5><pre>{{pretty(item.derived_typed_value)}}</pre><p>基线摘要：{{item.baseline_digest}}</p></details></li></ol></section>
   <section v-if="preview?.template_additions.length" aria-label="当前模型模板新增项"><h4>单独提议的模型运行配置</h4><p>这些新增项来自当前核验的模型模板，不是模型从需求中提取的原文。模板摘要：<code>{{preview.template_profile_digest}}</code></p><ol><li v-for="item in preview.template_additions" :key="item.path.join('/')"><code>{{item.path.join('.')}}</code><p>此前未设置；建议新增：</p><pre>{{pretty(item.value)}}</pre><p>来源：当前已核验的本地模型模板</p></li></ol></section>
   <template v-if="preview?.candidate"><details open><summary>确认后准备保存的完整配置</summary><pre>{{pretty(preview.candidate)}}</pre></details>
    <p>请逐项核对人设、模型、执行器与完整配置。定位到原文不代表模型理解一定正确；只有你的明确确认才可生成待保存提案。</p>
    <label v-if="preview.template_additions.length" class="check"><input v-model="templateConfirmed" type="checkbox" :disabled="busy||blocked||!awaitingIntent||pendingAction||!!unknownRequest" />我明确采用以上当前模板新增项，原始提取内容保持不变</label>
    <label class="check"><input v-model="intentConfirmed" type="checkbox" :disabled="busy||blocked||!awaitingIntent||pendingAction||!!unknownRequest" />我已核对完整四项配置，确认它们准确表达我的需求；此操作仅生成待保存提案</label>
    <button type="button" @click="confirmIntent" :disabled="!canConfirm">确认配置含义并生成待保存提案</button>
   </template>
   <section v-if="cancelledRuntime" aria-label="逻辑取消后的原Runtime状态"><h4>原会话已逻辑收口</h4><p v-if="cancelledRuntime.runtimeAdmissionStatus==='not_dispatched'">原启动有专属派发前取消证明，未派发受管规划；不代表停止了其他Run或远端计算。</p><p v-else>仅阻止后续采用原请求的迟到提案，不证明原Run或远端推理已物理停止。</p><p v-if="cancelledRuntime.runtimeRunId">已持久化的原Runtime请求Run：<code>{{cancelledRuntime.runtimeRunId}}</code></p><p v-else-if="cancelledRuntime.runtimeAdmissionStatus!=='not_dispatched'">尚无可核验的原Runtime Run标识；不能据此断言没有创建Run。</p><p v-if="cancelledRuntime.runtimeAdmissionStatus==='not_dispatched'">原Runtime准入状态：未派发（not_dispatched），原请求保持取消，不自动重新规划。</p><p v-else>原Runtime准入状态：未知（runtime_admission_status=unknown）。后续仅可只读核对原Runtime，不重投原请求。</p></section>
   <section v-if="['planning','unknown'].includes(latest.state)&&!pendingAction" aria-label="原语义请求逻辑取消"><p>可明确放弃此原请求，保留原文和已有结果；这只解除本会话的后续规划阻断，不证明远端计算已停止。</p><label class="check"><input v-model="cancelConfirmed" type="checkbox" :disabled="busy||blocked" />我确认放弃此原请求，不重投或采用迟到结果，也不宣称远端已停止</label><button type="button" :disabled="!canCancel" @click="cancelOriginal">明确逻辑取消这个原语义请求</button></section>
   <details v-if="preview"><summary>查看模型原始引用选择</summary><pre>{{pretty(preview.extraction)}}</pre></details><details v-if="preview"><summary>查看原文绑定与规划依据</summary><pre>{{pretty(visibleEvidence)}}</pre></details>
  </section>
 </section>
</template>
<style scoped>
.semantic-intent{min-width:0;margin:20px 0;border-left:4px solid #426d68}label{display:block;margin:12px 0}label input:not([type=checkbox]),textarea{display:block;width:100%;box-sizing:border-box;margin-top:6px}.check{display:flex;align-items:start;gap:8px}.check input{flex:none;margin-top:4px}fieldset{border:0;padding:0;min-width:0}button{max-width:100%;white-space:normal;margin:6px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;box-sizing:border-box;max-width:100%;padding:12px;background:#f4f6f9}p,code,li{overflow-wrap:anywhere}details{margin:14px 0}h3,h4{font-size:1rem}ol{padding-left:20px}
</style>
