<script setup lang="ts">
import {builderInputLength} from '../builder-full-input';
import BuilderToolProcess from './BuilderToolProcess.vue';
import {nativeModelRefusal} from '../builder-refusal';
import {semanticClarification,abortSemanticLocalWait} from '../builder-semantic-intent';
import {conversationPlanningFields} from '../builder-conversation';
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {parseConversationStart,parseStartRecovery,canOpenConversationStart,canAutoHandoffConversationStart,type ConversationStart,type StartRecovery,type SemanticStartProtocol} from '../builder-conversation-start';
const props=defineProps<{operator:Operator;blocked?:boolean}>();
const emit=defineEmits<{(e:'request-started',value:{requestId:string;planningMode:'managed-runtime-v1'|null}):void;(e:'session-ready',sessionId:string):void;(e:'authorization-lost'):void;(e:'busy-change',value:boolean):void}>();
const message=ref(''),tokenInput=ref(''),busy=ref(false),pending=ref<StartRecovery|null>(null),outcome=ref<ConversationStart|null>(null),error=ref(''),notice=ref(''),storageReady=ref(true),composer=ref<HTMLTextAreaElement|null>(null);
const localWaitEnded=ref(false);
const managedMode=ref(false),managedRequestId=ref(''),refusalText=ref('');
let controller:AbortController|null=null,sequence=0,recoveryKey='';
let handoffSessionId='';
const inputLength=computed(()=>builderInputLength(message.value));
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const canOpen=computed(()=>canOpenConversationStart(outcome.value));
const semanticQuestion=computed(()=>outcome.value?.semanticTurn?semanticClarification(outcome.value.semanticTurn):null);
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role]);
watch(()=>busy.value||!!pending.value,value=>emit('busy-change',value));
function clear(){localWaitEnded.value=false;refusalText.value='';managedMode.value=false;managedRequestId.value='';sequence++;controller?.abort();message.value='';tokenInput.value='';pending.value=null;outcome.value=null;handoffSessionId='';busy.value=false;error.value='';notice.value='';storageReady.value=true;emit('busy-change',false);}
function identityCurrent(){const current=savedOperator();if(current.tenant!==props.operator.tenant||current.user!==props.operator.user||current.role!==props.operator.role){clear();error.value='工作身份已变化，旧需求、令牌和启动结果已清空。请重新打开当前身份的搭建入口。';emit('authorization-lost');return false;}return true;}
function current(context:{id:number;scope:string}){return context.id===sequence&&context.scope===scope()&&identityCurrent();}
function remember(value:StartRecovery|null){pending.value=value;try{if(value)sessionStorage.setItem(recoveryKey,JSON.stringify(value));else sessionStorage.removeItem(recoveryKey);storageReady.value=true;}catch{storageReady.value=false;}}
function restore(){recoveryKey='builder.start.recovery:'+JSON.stringify([props.operator.tenant,props.operator.user]);try{pending.value=parseStartRecovery(JSON.parse(sessionStorage.getItem(recoveryKey)??'null'));}catch{pending.value=null;}if(pending.value?.planning_mode==='managed-runtime-v1'){managedRequestId.value=pending.value.request_id;emit('request-started',{requestId:pending.value.request_id,planningMode:'managed-runtime-v1'});}if(pending.value)notice.value='已恢复本标签的原请求标识；它不是创建成功证据，请使用当前身份只读核对。';}
async function call(path:string,context:{op:Operator;token:string;controller:AbortController},method='GET',body?:unknown):Promise<unknown>{
 const response=await fetch('/console'+path,{method,signal:context.controller.signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':context.op.user,'X-Console-Role':context.op.role,'X-Console-Tenant':context.op.tenant,'X-AI-User-Token':context.token},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：搭建启动未取得可信回执。未知请求保留原标识，只读核对，不自动重新发起。`);return await response.json();
}
async function perform(action:(context:{id:number;scope:string;op:Operator;token:string;controller:AbortController})=>Promise<void>,timeoutMs=130000){
 if(busy.value||!allowed.value||!identityCurrent())return;const token=tokenInput.value.trim();tokenInput.value='';if(!token){error.value='请提供本次直接搭建用户令牌。';return;}controller?.abort();controller=new AbortController();const context={id:++sequence,scope:scope(),op:{...props.operator},token,controller};busy.value=true;localWaitEnded.value=false;error.value='';notice.value='';const timeout=window.setTimeout(()=>context.controller.abort(),timeoutMs);
 try{await action(context);}catch(e){if(current(context)){if(e instanceof ConsoleRequestError&&[401,403].includes(e.status)){clear();restore();emit('authorization-lost');}error.value=e instanceof Error?e.message:'搭建启动结果未得到可信确认。';}}finally{window.clearTimeout(timeout);if(context.id===sequence)busy.value=false;}
}
function adopt(raw:unknown,context:{op:Operator},requestId:string,expectedMessage?:string,expectedMode?:'managed-runtime-v1',expectedProtocol?:SemanticStartProtocol){
 const result=parseConversationStart(raw,context.op,requestId,expectedMessage,expectedMode,expectedProtocol);
 refusalText.value=result.turn?nativeModelRefusal((raw as {turn:unknown}).turn,{operator:context.op,sessionId:result.sessionId,turnId:result.turn.id,requestId:result.turn.request_id})?.text??'':'';
 outcome.value=result;if(result.planningMode==='managed-runtime-v1')managedRequestId.value=requestId;message.value='';if(result.state==='completed'||result.state==='failed')remember(null);else if(result.planningProtocol)remember({request_id:requestId,planning_protocol:result.planningProtocol});
 notice.value=(result.semanticTurn??result.turn)?.state==='cancelled'?(result.planningProtocol&&result.semanticTurn?.result?.runtime_admission_status==='not_dispatched'?'原启动已在派发前逻辑取消；未派发受管规划，不代表停止了其他Run或远端推理。可显式打开已分配会话核对。':result.planningProtocol?'已取得初始规划逻辑收口回执；不证明原Run或远端推理已停止。可显式打开已分配会话核对后继续配置。':'已取得初始规划停止回执，未创建Agent；可以进入已分配会话继续配置。'):result.state==='failed'?'已分配真实搭建会话，但本轮规划未产生可采用提案；可打开会话核对或继续配置。':result.state==='planning'||result.state==='unknown'?'已分配真实搭建会话，初始规划仍待核对；未取得登记前不会开放新的规划。':'已分配真实搭建会话；Agent尚未保存，提案仍需核对差异并由你确认。';
 if(canAutoHandoffConversationStart(result)){handoffSessionId=result.sessionId;emit('session-ready',result.sessionId);}
}
async function start(){
 if(props.blocked||pending.value||!message.value.trim()||inputLength.value>2000)return;const input={request_id:crypto.randomUUID(),message:message.value,...conversationPlanningFields(managedMode.value)};
 await perform(async context=>{remember({request_id:input.request_id,...(input.planning_mode?{planning_mode:input.planning_mode}:{})});if(input.planning_mode==='managed-runtime-v1')managedRequestId.value=input.request_id;emit('request-started',{requestId:input.request_id,planningMode:input.planning_mode??null});try{const raw=await call('/builder/conversation-starts',context,'POST',input);if(!current(context))return;adopt(raw,context,input.request_id,input.message,input.planning_mode);}catch(e){if(current(context)&&e instanceof ConsoleRequestError&&[400,413,422,429].includes(e.status))remember(null);throw e;}},input.planning_mode==='managed-runtime-v1'?1830000:360000);
}
async function recover(){const original=pending.value;if(!original)return;await perform(async context=>{const raw=await call('/builder/conversation-starts/'+encodeURIComponent(original.request_id),context);if(!current(context)||pending.value?.request_id!==original.request_id)return;adopt(raw,context,original.request_id,undefined,original.planning_mode,original.planning_protocol);});}
async function cancel(){const original=pending.value;if(!original)return;await perform(async context=>{const raw=await call('/builder/conversation-starts/'+encodeURIComponent(original.request_id)+'/cancel',context,'POST');if(!current(context)||pending.value?.request_id!==original.request_id)return;adopt(raw,context,original.request_id,undefined,original.planning_mode,original.planning_protocol);});}
function endLocalWait(){if(abortSemanticLocalWait(controller,busy.value))localWaitEnded.value=true;}
function managedProposalReady(value:{sessionId:string;proposalActionId:string}){if(!identityCurrent()||!managedRequestId.value)return;remember(null);handoffSessionId=value.sessionId;emit('session-ready',value.sessionId);}
function open(){if(outcome.value&&canOpen.value&&identityCurrent()){handoffSessionId=outcome.value.sessionId;emit('session-ready',outcome.value.sessionId);}}
function mayLeave(){return !(pending.value||message.value.trim())||window.confirm('本次需求尚未发送或启动结果待核对，是否离开？原请求标识会保留，不能将未知结果当作未发生。');}
function unload(e:BeforeUnloadEvent){if(pending.value||message.value.trim()){e.preventDefault();e.returnValue='';}}
watch(()=>scope(),()=>{clear();restore();},{immediate:true});
onMounted(()=>{window.addEventListener('storage',identityCurrent);window.addEventListener('focus',identityCurrent);window.addEventListener('beforeunload',unload);if(!pending.value)void nextTick(()=>composer.value?.focus());});
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate((to,from)=>to.fullPath===from.fullPath||(!!handoffSessionId&&to.path==='/manage/builder-assistant'&&to.query.session===handoffSessionId&&identityCurrent())||mayLeave());
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityCurrent);window.removeEventListener('focus',identityCurrent);window.removeEventListener('beforeunload',unload);});
</script>
<template>
 <section class="conversation-start panel" aria-label="直接描述需求开始搭建" :aria-busy="busy"><h2>直接描述你想创建的 Agent</h2><p>无需先填写 Agent ID。平台先分配当前用户的搭建会话，模型可以澄清或提出配置方案；只有你核对并确认后才保存 Agent。</p><details class="command-help"><summary>精确模板指令（不调用规划模型）</summary><p>可输入 <code>/create rag "设备保修.txt" neural_generation</code>（或 <code>keyword</code>），以及 <code>/create model local-standalone-generation-v1</code>。文件名须使用 JSON 双引号，模板来自当前授权目录。生成后可在对话中精确修改人设和配置，再人工确认保存；普通自然语言仍由规划模型处理。</p></details><p v-if="!allowed" role="alert">当前身份没有创建 Agent 的管理权限；对话入口不会提升权限。</p><p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><p v-if="!storageReady" role="alert">本标签未能更新恢复标识，请保留原请求 ID，未确认前不要刷新或关闭。</p>
  <button v-if="busy" type="button" :disabled="localWaitEnded" @click="endLocalWait">结束等待并核对原搭建启动</button><p v-if="localWaitEnded" role="status">仅结束本地等待，原启动请求保持待核对；不证明Runtime或远端推理已停止。请重新提供令牌，只读恢复原启动，不重发。</p>
  <label>本次直接搭建用户令牌<input v-model="tokenInput" type="password" autocomplete="off" :disabled="busy||!allowed" /></label><p class="muted">只在本次请求中核验当前身份，发送后立即清空，不写会话、浏览器存储或提案。</p>
  <section v-if="pending" aria-label="搭建启动未知恢复" class="start-unknown"><h3>搭建启动结果待核对</h3><p>原请求 {{pending.request_id}}。已停止发送新需求；只读恢复不重新调用规划，不换请求 ID 重投。404也不能证明请求没有发生。</p><button :disabled="busy||!allowed||!tokenInput.trim()" @click="recover">只读恢复本次搭建启动</button><button :disabled="busy||!allowed||!tokenInput.trim()" @click="cancel">停止本次未知启动规划</button><p>停止只阻止本次初始规划继续产生提案，不代表推理进程已物理停止。未取得停止回执时继续只读核对。</p></section>
  <label class="managed-choice"><input v-model="managedMode" type="checkbox" :disabled="busy||!!pending||blocked||!allowed" />使用受管工具循环（实验模式，尚未准出）</label><p v-if="managedMode">显式选择真实Runtime受管Agent工具循环；模型只能读取和提出候选，没有确认、保存或发布权限。未勾选时由服务端的新建协议设置决定规划通路；已创建启动始终按原持久协议恢复。</p>
  <form @submit.prevent="start"><fieldset :disabled="busy||blocked||!!pending||!allowed"><label>想创建什么 Agent<textarea ref="composer" v-model="message" rows="4" :aria-invalid="inputLength>2000" aria-describedby="start-input-limit" placeholder="例如：为新员工创建一个简短答疑助手，先说明用途和需要的能力。" /></label><p id="start-input-limit" :role="inputLength>2000?'alert':undefined">{{inputLength}} / 2000 字符。保留完整原文；超限请自行精简，不会截断或自动分次发送。</p><button type="submit" class="primary" :disabled="!message.trim()||inputLength>2000||!tokenInput.trim()">描述需求并开始搭建</button></fieldset></form>
  <section v-if="outcome" aria-label="实际已分配搭建会话"><h3>搭建会话已分配，Agent尚未保存</h3><p>目标 {{outcome.agentId}} · {{outcome.version}}</p><section v-if="outcome.planningProtocol" aria-label="新建原语义规划回执"><p>原启动规划协议：{{outcome.planningProtocol}}。仅分配会话或提出方案，尚未保存Agent。</p><p v-if="outcome.semanticTurn?.result?.runtime_admission_status==='not_dispatched'">本次原启动有派发前取消回执，未派发受管规划；这不是其他Run或远端计算已停止的证据。</p><template v-if="semanticQuestion?.modelQuestion"><h4>模型原始问题</h4><pre>{{semanticQuestion.modelQuestion}}</pre></template><p v-if="semanticQuestion?.serviceBlock">服务端兼容阻断：{{semanticQuestion.serviceBlock}}</p><p v-if="semanticQuestion?.serviceQuestion">服务端补充说明：{{semanticQuestion.serviceQuestion}}</p><p v-if="outcome.semanticTurn?.state==='planning'||outcome.semanticTurn?.state==='unknown'">打开原会话可核对持久语义请求；不会因此重新规划。</p></section><p v-if="outcome.turn?.result?.decision==='clarify'">需要补充：{{outcome.turn.result.question}}</p><p v-if="outcome.turn?.result?.decision==='refuse'" aria-label="模型给出的拒绝说明">{{refusalText||'本轮请求未被采用，请在会话中核对已支持范围与当前权限。'}}</p><button :disabled="busy||!allowed||!canOpen" @click="open">打开已分配的搭建会话</button></section>
  <BuilderToolProcess v-if="managedRequestId" :operator="operator" :request-id="managedRequestId" :startup="true" @proposal-ready="managedProposalReady" @authorization-lost="clear();restore();emit('authorization-lost')" />
 </section>
</template>
<style scoped>
.managed-choice{display:flex;gap:8px;align-items:start}.managed-choice input{width:auto;flex:none;margin-top:4px}.command-help{margin:12px 0}.command-help code{white-space:pre-wrap;overflow-wrap:anywhere}

.conversation-start{margin-bottom:20px}.conversation-start h2{font-size:1.2rem}.conversation-start p{overflow-wrap:anywhere}label{display:block;margin:14px 0}input,textarea{display:block;width:100%;box-sizing:border-box;margin-top:6px}textarea{resize:vertical}fieldset{border:0;padding:0;min-width:0}button{max-width:100%;overflow-wrap:anywhere;margin:4px 8px 4px 0}.start-unknown{border-left:4px solid #b7791f;background:#fffbeb;padding:14px;margin:16px 0}
</style>
