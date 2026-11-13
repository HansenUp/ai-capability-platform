<script setup lang="ts">
import {builderInputLength} from '../builder-full-input';
import BuilderToolProcess from './BuilderToolProcess.vue';
import BuilderTerminalRecovery from './BuilderTerminalRecovery.vue';
import BuilderPlanningOutcomeHint from './BuilderPlanningOutcomeHint.vue';
import type {PlanningOutcomeAction} from '../builder-planning-outcome-help';
import {TERMINAL_SCOPE_KEYS,validateTerminalAnchor,type TerminalAnchor} from '../builder-terminal-recovery';
import {nativeModelRefusal} from '../builder-refusal';
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {parseConversationHistory,parseConversationTurn,turnIsActive,isExplicitCommandEvidence,conversationPlanningFields,conversationRevisionFields,type PendingRevisionTarget,type ConversationTurn} from '../builder-conversation';

const props=defineProps<{operator:Operator;sessionId:string;expectedRevision:number;agentId?:string;version?:string;blocked?:boolean;governanceBlocked?:boolean;revisionTarget?:PendingRevisionTarget}>();
const emit=defineEmits<{(e:'request-started',value:{requestId:string;planningMode:'managed-runtime-v1'|null}):void;(e:'proposal-created'):void;(e:'session-updated'):void;(e:'revision-mode-reset'):void;(e:'authorization-lost'):void;(e:'busy-change',busy:boolean):void}>();
const turns=ref<ConversationTurn[]>([]),message=ref(''),terminalToken=ref(''),busy=ref(false),error=ref(''),notice=ref(''),loaded=ref(false);
const unknown=ref<{requestId:string;kind:'plan'|'cancel';turnId?:string}|null>(null);
const managedMode=ref(false),managedRequestId=ref(''),terminalRecoveryBusy=ref(false),toolProcessBusy=ref(false);
const historyComplete=ref(false),composer=ref<HTMLTextAreaElement|null>(null);
const refusalHints=ref<Record<string,string>>({});
let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.sessionId,props.operator.tenant,props.operator.user,props.operator.role]);
const inputLength=computed(()=>builderInputLength(message.value));
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const active=computed(()=>turns.value.find(turnIsActive));
const activeManaged=computed(()=>active.value?.input.planning_mode==='managed-runtime-v1');
const unboundManagedTurns=ref<string[]>([]);
const canLogicalCancelActive=computed(()=>!!active.value&&(!activeManaged.value||historyComplete.value&&unboundManagedTurns.value.includes(active.value.id)));
const locked=computed(()=>busy.value||terminalRecoveryBusy.value||toolProcessBusy.value||props.blocked||!!unknown.value||!!active.value||!loaded.value||!historyComplete.value);
watch(()=>busy.value||terminalRecoveryBusy.value||toolProcessBusy.value||!!unknown.value||!!active.value,value=>emit('busy-change',value));
const terminalAnchors=ref<Record<string,TerminalAnchor>>({});
const terminalAnchor=computed(()=>active.value?terminalAnchors.value[active.value.id]??null:null);
function anchorForRawTurn(raw:unknown,turn:ConversationTurn):TerminalAnchor|null{
 if(!props.agentId||!props.version||!raw||typeof raw!=='object'||Array.isArray(raw))return null;
 const source=raw as Record<string,unknown>,input=source.input;
 if(source.id!==turn.id||source.request_id!==turn.request_id||!input||typeof input!=='object'||Array.isArray(input))return null;
 const binding=(input as Record<string,unknown>).managed_run;
 if(!binding||typeof binding!=='object'||Array.isArray(binding))return null;
 const metadata=binding as Record<string,unknown>,value:Record<string,unknown>={tenant_id:props.operator.tenant,user_id:props.operator.user,session_id:props.sessionId,turn_id:turn.id,agent_id:props.agentId,version:props.version};
 for(const key of TERMINAL_SCOPE_KEYS)if(!(key in value))value[key]=metadata[key];
 try{const anchor=value as TerminalAnchor;validateTerminalAnchor(anchor,props.operator);return anchor;}catch{return null;}
}
function outcomeMatches(value:PlanningOutcomeAction){return identityCurrent()&&value.sessionId===props.sessionId&&value.agentId===props.agentId&&value.version===props.version&&turns.value.some(t=>t.id===value.turnId&&t.request_id===value.requestId);}
async function readOriginalOutcome(value:PlanningOutcomeAction){if(!outcomeMatches(value)||busy.value||terminalRecoveryBusy.value||toolProcessBusy.value||props.governanceBlocked)return;await load();}
function prepareNewOutcome(value:PlanningOutcomeAction){
 if(!outcomeMatches(value)||locked.value||!allowed.value||message.value.trim()||props.revisionTarget)return;
 const original=turns.value.find(t=>t.id===value.turnId&&t.request_id===value.requestId);
 if(!original||!['failed','cancelled'].includes(original.state))return;
 terminalToken.value='';notice.value='原请求记录保持不变。请另行输入新需求；尚未发送规划请求。';void nextTick(()=>composer.value?.focus());
}
async function terminalReconciled(){await load();emit('session-updated');}
function clearSensitive(){unboundManagedTurns.value=[];terminalAnchors.value={};terminalRecoveryBusy.value=false;toolProcessBusy.value=false;refusalHints.value={};managedMode.value=false;managedRequestId.value='';sequence++;controller?.abort();turns.value=[];message.value='';terminalToken.value='';unknown.value=null;loaded.value=false;historyComplete.value=false;notice.value='';error.value='';busy.value=false;emit('busy-change',false);}
function identityCurrent(){const stored=savedOperator();if(stored.tenant!==props.operator.tenant||stored.user!==props.operator.user||stored.role!==props.operator.role){clearSensitive();error.value='工作身份已变化，旧对话和令牌已清空。请重新打开当前会话。';emit('authorization-lost');return false;}return true;}
function current(context:{id:number;scope:string}){return context.id===sequence&&context.scope===scope()&&identityCurrent();}
function begin(){if(!identityCurrent()||busy.value)return;controller?.abort();controller=new AbortController();const context={id:++sequence,scope:scope(),op:{...props.operator},sid:props.sessionId};busy.value=true;error.value='';notice.value='';emit('busy-change',true);return context;}
function finish(context:{id:number}){if(context.id===sequence)busy.value=false;}
function denied(e:unknown){if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){clearSensitive();emit('authorization-lost');}}
function explain(e:unknown){return e instanceof Error?e.message:'未取得可信对话回执，请只读核对。';}
function definitive(e:unknown){return e instanceof ConsoleRequestError&&[400,401,403,404,409,422].includes(e.status);}
async function request(path:string,context:{op:Operator},method='GET',body?:unknown,token?:string):Promise<unknown>{
 const activeController=controller;
 // Catalog verification may take30s before the bounded300s planner RPC; allow the final receipt.
 const managedRequest=!!body&&typeof body==='object'&&(body as Record<string,unknown>).planning_mode==='managed-runtime-v1';
 const plannerRequest=method==='POST'&&/\/conversation$/.test(path);
 const timer=window.setTimeout(()=>activeController?.abort(),plannerRequest?(managedRequest?1830000:360000):method==='GET'?15000:120000);
 try{
  const response=await fetch('/console'+path,{method,signal:activeController?.signal,cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Console-User':context.op.user,'X-Console-Role':context.op.role,'X-Console-Tenant':context.op.tenant,...(token?{'X-AI-User-Token':token}:{})},body:body===undefined?undefined:JSON.stringify(body)});
  if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：对话未获成功确认，请核对当前权限、草稿版本和模型状态。`);
  return await response.json();
 }finally{window.clearTimeout(timer);}
}
function adopt(turn:ConversationTurn){turns.value=[...turns.value.filter(t=>t.id!==turn.id),turn];if(turn.state==='completed'&&turn.result?.decision==='propose'){notice.value=isExplicitCommandEvidence(turn.result.evidence)?'已按精确指令生成提案，本轮未调用规划模型。':'模型已生成待确认提案，尚未保存草稿。请核对下方服务端差异并明确确认。';emit('proposal-created');}else if(turn.state==='completed'&&turn.result?.decision==='clarify'){notice.value='请补充必要信息后再发送。';void nextTick(()=>composer.value?.focus());}else if(turn.state==='failed'){notice.value='本轮没有可确认的新提案；不会自动重试，可使用四步表单继续。';}}
async function load(){
 if(!props.sessionId||!allowed.value)return;const context=begin();if(!context)return;
 unboundManagedTurns.value=[];historyComplete.value=false;
 try{
  const raw=await request(`/builder/sessions/${encodeURIComponent(context.sid)}/conversation`,context);
  if(!current(context))return;
  const parsed=parseConversationHistory(raw,context.sid,context.op);turns.value=parsed.turns;historyComplete.value=parsed.complete;loaded.value=true;const rawTurns=(raw as {turns:unknown[]}).turns;unboundManagedTurns.value=parsed.complete?rawTurns.flatMap((value,index)=>{const item=value as {input?:Record<string,unknown>};return item.input?.planning_mode==='managed-runtime-v1'&&!Object.prototype.hasOwnProperty.call(item.input,'managed_run')?[parsed.turns[index].id]:[];}):[];const hints:Record<string,string>={},anchors:Record<string,TerminalAnchor>={};for(let i=0;i<parsed.turns.length;i++){const turn=parsed.turns[i],hint=nativeModelRefusal(rawTurns[i],{operator:context.op,sessionId:context.sid,turnId:turn.id,requestId:turn.request_id});if(hint)hints[turn.id]=hint.text;const anchor=anchorForRawTurn(rawTurns[i],turn);if(anchor)anchors[turn.id]=anchor;}terminalAnchors.value=anchors;refusalHints.value=hints;const recentTurn=parsed.turns.at(-1),latestManaged=recentTurn?.input.planning_mode==='managed-runtime-v1'?recentTurn:undefined;if(latestManaged&&!managedRequestId.value)managedRequestId.value=latestManaged.request_id;
  const uncertain=unknown.value;
  if(uncertain){const turn=turns.value.find(t=>t.request_id===uncertain.requestId&&(!uncertain.turnId||t.id===uncertain.turnId));if(turn&&!turnIsActive(turn)){unknown.value=null;if(turn.state==='cancelled')emit('revision-mode-reset');notice.value='已读取本轮持久回执，没有再次发送规划请求。';if(turn.state==='completed'&&turn.result?.decision==='propose')emit('proposal-created');}else error.value='本轮仍未取得终态回执；只可继续读取或显式停止已登记的规划，不会自动重发。';}
 }catch(e){if(current(context)){denied(e);error.value=explain(e);loaded.value=false;}}
 finally{finish(context);}
}
async function send(){
 if(locked.value||!allowed.value||!message.value.trim()||inputLength.value>2000||!terminalToken.value.trim())return;
 if(!Number.isSafeInteger(props.expectedRevision)||props.expectedRevision<0){error.value='草稿基线不可核验，请先读取当前会话。';return;}
 let revisionFields:ReturnType<typeof conversationRevisionFields>;try{revisionFields=conversationRevisionFields(props.revisionTarget);}catch(e){error.value=explain(e);return;}
 let planningFields:ReturnType<typeof conversationPlanningFields>;try{planningFields=conversationPlanningFields(managedMode.value,!!props.revisionTarget);}catch(e){error.value=explain(e);return;}
 const input={request_id:crypto.randomUUID(),message:message.value,expected_revision:props.expectedRevision,...revisionFields,...planningFields};
 const context=begin();if(!context)return;const token=terminalToken.value.trim();terminalToken.value='';managedRequestId.value=input.planning_mode==='managed-runtime-v1'?input.request_id:'';emit('request-started',{requestId:input.request_id,planningMode:input.planning_mode??null});
 try{
  const raw=await request(`/builder/sessions/${encodeURIComponent(context.sid)}/conversation`,context,'POST',input,token);
  if(!current(context))return;
  if(!raw||typeof raw!=='object'||!('turn' in raw))throw new Error('对话回执结构不可核验，请只读核对。');
  const turn=parseConversationTurn(raw.turn);
  if(turn.request_id!==input.request_id||turn.input.message!==input.message||turn.input.expected_revision!==input.expected_revision||turn.input.revise_proposal_id!==input.revise_proposal_id||turn.input.revise_proposal_digest!==input.revise_proposal_digest||turn.input.planning_mode!==input.planning_mode)throw new Error('对话回执与本轮请求不匹配，请只读核对。');
  const hint=nativeModelRefusal(raw.turn,{operator:context.op,sessionId:context.sid,turnId:turn.id,requestId:turn.request_id});
  const hints={...refusalHints.value};if(hint)hints[turn.id]=hint.text;else delete hints[turn.id];refusalHints.value=hints;
  const anchor=anchorForRawTurn(raw.turn,turn);if(anchor)terminalAnchors.value={...terminalAnchors.value,[turn.id]:anchor};
  message.value='';adopt(turn);if(turnIsActive(turn))unknown.value={requestId:input.request_id,turnId:turn.id,kind:'plan'};
 }catch(e){if(current(context)){denied(e);error.value=explain(e);if(!definitive(e))unknown.value={requestId:input.request_id,kind:'plan'};}}
 finally{finish(context);}
}
async function cancel(){
 const turn=active.value;if(!turn||busy.value||!allowed.value)return;
 if(turn.input.planning_mode==='managed-runtime-v1'&&!canLogicalCancelActive.value){notice.value='请在受管工具过程内使用当前用户令牌停止原Run。';return;}
 const context=begin();if(!context)return;
 unboundManagedTurns.value=[];
 try{
  const raw=await request(`/builder/sessions/${encodeURIComponent(context.sid)}/conversation/${encodeURIComponent(turn.id)}/cancel`,context,'POST');
  if(!current(context))return;
  if(!raw||typeof raw!=='object'||!('state' in raw)||raw.state!=='cancelled')throw new Error('停止规划未取得可信回执，请只读核对。');
  turns.value=turns.value.map(t=>t.id===turn.id?{...t,state:'cancelled'}:t);unknown.value=null;emit('revision-mode-reset');notice.value='已停止本轮继续产生提案；不代表模型推理已物理停止，不会重新派发。';
 }catch(e){if(current(context)){denied(e);error.value=explain(e);if(!definitive(e))unknown.value={requestId:turn.request_id,turnId:turn.id,kind:'cancel'};}}
 finally{finish(context);}
}
function managedProcessUpdated(value:{sessionId:string|null;turnId:string|null;phase:string;turnState:string|null}){if(value.sessionId===props.sessionId&&value.phase==='terminal'&&['completed','failed','cancelled'].includes(value.turnState??'')&&!busy.value)void load();}
function identityEvent(){identityCurrent();}
function mayLeave(){return !(message.value.trim()||unknown.value)||window.confirm('有未发送需求或待核对规划，是否离开？已登记规划可从会话只读恢复。');}
function unload(e:BeforeUnloadEvent){if(message.value.trim()||unknown.value){e.preventDefault();e.returnValue='';}}
watch(()=>JSON.stringify(props.revisionTarget??null),()=>{managedMode.value=false;message.value='';terminalToken.value='';if(props.revisionTarget)void nextTick(()=>composer.value?.focus());});
watch(()=>scope(),()=>{clearSensitive();void load();},{immediate:true});
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);window.addEventListener('beforeunload',unload);});
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate((to,from)=>to.fullPath===from.fullPath||mayLeave());
onBeforeUnmount(()=>{clearSensitive();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);window.removeEventListener('beforeunload',unload);});
function prepareMessage(value:string):boolean{if(locked.value||!allowed.value||value.length>2000||!identityCurrent())return false;if(message.value.trim()){error.value='对话已有未发送内容，请先发送或清空，再填入工具指令。';return false;}message.value=value;terminalToken.value='';void nextTick(()=>composer.value?.focus());return true;}
defineExpose({prepareMessage});
const stateName=(state:string)=>({planning:'正在规划',completed:'已取得结果',failed:'本轮未取得可确认结果',unknown:'结果待核对',cancelled:'已停止规划'} as Record<string,string>)[state]??state;
</script>
<template>
 <section class="conversation panel" aria-label="自然语言搭建对话" :aria-busy="busy">
  <div class="conversation-heading"><div><h2>描述你想创建的 Agent</h2><p class="muted">模型可以请求补充信息或提出配置方案；只有核对服务端差异并确认后才保存。</p></div><button type="button" :disabled="busy||terminalRecoveryBusy||toolProcessBusy||!allowed" @click="load">只读刷新对话</button></div>
  <details class="command-help"><summary>精确指令（不调用规划模型）</summary><p>在下方输入完整指令。字符串使用 JSON 双引号；只生成待确认提案，仍须人工核对保存。修改未保存提案前，先查看完整配置并勾选修订。</p><ul><li><code>/set system_prompt "你是维修问答助手。"</code></li><li><code>/set model_alias "default-chat"</code>；<code>/set harness "mock"</code></li><li><code>/set config {"data_class":"public","tools":[]}</code>（完整替换）</li><li><code>/merge config {"x_rag":{"retain":true}}</code>（合并配置）</li><li><code>/create rag "设备保修.txt" neural_generation</code>；也支持 <code>keyword</code></li><li><code>/create model local-standalone-generation-v1</code></li></ul><p>模板仍以当前身份可读取的目录为准；普通自然语言仍走规划模型，不会自动改成精确指令。</p></details>
  <p v-if="revisionTarget" role="status">本轮基于尚未保存的待确认提案 {{revisionTarget.id}} 继续规划；实际Agent基线 revision {{expectedRevision}} 不变。仍须核对新差异并人工确认。</p><p v-if="!allowed" role="alert">当前身份没有搭建权限，对话不会提升权限。</p>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <section v-if="unknown||active" class="planning-lock" aria-label="规划结果恢复"><p>规划尚未取得可信终态，已停止发送新需求。读取不会重新调用模型。</p><button type="button" :disabled="busy" @click="load">只读核对本轮规划</button><button v-if="canLogicalCancelActive" type="button" :disabled="busy||!allowed" @click="cancel">停止本轮继续规划</button><p v-if="canLogicalCancelActive&&activeManaged">原记录未登记受管Run；此操作仅取消原需求继续产生提案，保留原未知结果，不声称物理停止模型。</p></section>
  <ol v-if="turns.length" class="conversation-history" aria-label="持久搭建对话记录"><li v-for="turn in turns" :key="turn.id"><p class="human"><strong>你的需求</strong><span>{{turn.input.message}}</span></p><p class="turn-state">{{stateName(turn.state)}}</p><p v-if="turn.input.revise_proposal_id" class="muted">本轮修订未保存提案 {{turn.input.revise_proposal_id}}，不是已保存Agent配置。</p><p v-if="turn.result?.decision==='clarify'" class="assistant"><strong>需要补充</strong><span>{{turn.result.question}}</span></p><p v-else-if="turn.result?.decision==='propose'" class="assistant"><span v-if="isExplicitCommandEvidence(turn.result.evidence)">已按精确指令生成提案，本轮未调用规划模型。</span>已生成待确认配置。请核对当前会话的提案差异；本条回复不代表已保存或已发布。</p><p v-else-if="turn.result?.decision==='refuse'" class="assistant" aria-label="模型给出的拒绝说明">本轮请求未被采用。{{refusalHints[turn.id]||'请确认请求符合当前用户权限和已支持的配置范围。'}}</p><p v-else-if="turn.state==='failed'" class="assistant">本轮没有可确认的新提案，也未因此保存草稿。{{turn.result?.reason||'可在四步表单继续配置。'}}</p><BuilderPlanningOutcomeHint v-if="agentId&&version" :turn="turn" :scope="{operator,sessionId,agentId,version,requestId:turn.request_id,turnId:turn.id}" :state="{historyComplete,hasPendingProposal:!!revisionTarget||!!active||!!unknown,blocked:busy||terminalRecoveryBusy||toolProcessBusy||!!props.governanceBlocked,composerHasText:!!message.trim()}" @read-original="readOriginalOutcome" @prepare-new-input="prepareNewOutcome" /></li></ol>
  <p v-else-if="loaded" class="muted">还没有已读取的对话记录。请描述用途、使用对象和需要的能力。</p>
  <p v-if="loaded&&!historyComplete" role="status">对话记录不完整，不能据此确认没有在途规划；请继续只读核对。</p>
  <label class="managed-choice"><input v-model="managedMode" type="checkbox" :disabled="busy||!!active||!!unknown||!!revisionTarget||!allowed" />使用受管工具循环（实验模式，尚未准出）</label><p v-if="managedMode">本轮由平台受管Agent在真实Runtime工具循环中读取范围和生成候选；不提供模型确认、保存、发布或审批工具。最终仍须人工核对。未保存提案修订暂不支持此模式。</p>
  <form @submit.prevent="send"><fieldset :disabled="locked||!allowed"><label>本轮自然语言需求<textarea ref="composer" v-model="message" rows="4" :aria-invalid="inputLength>2000" aria-describedby="conversation-input-limit" placeholder="例如：创建面向新员工的答疑 Agent，回答简短，不调用写入工具。" /></label><p id="conversation-input-limit" :role="inputLength>2000?'alert':undefined">{{inputLength}} / 2000 字符。保留完整原文；超限请自行精简，不会截断或自动分次发送。</p><label>本次规划用户令牌<input v-model="terminalToken" type="password" autocomplete="off" /></label><p class="muted">令牌只用于本轮当前身份核验，提交后立即清空，不写入对话或本地存储。规划失败时会如实显示，不自动重试。</p><button type="submit" class="primary" :disabled="!message.trim()||inputLength>2000||!terminalToken.trim()">发送需求并规划</button></fieldset></form>
  <fieldset class="tool-process-lock" :disabled="terminalRecoveryBusy||props.governanceBlocked" aria-label="原受管工具过程">
  <BuilderToolProcess v-if="managedRequestId" :operator="operator" :session-id="sessionId" :request-id="managedRequestId" @busy-change="toolProcessBusy=$event" @process-updated="managedProcessUpdated" @proposal-ready="emit('proposal-created')" @authorization-lost="clearSensitive();emit('authorization-lost')" />
  </fieldset>
  <BuilderTerminalRecovery v-if="terminalAnchor" :operator="operator" :anchor="terminalAnchor" :read-operator="savedOperator" :blocked="busy||toolProcessBusy||props.governanceBlocked" @busy-change="terminalRecoveryBusy=$event" @authorization-lost="clearSensitive();emit('authorization-lost')" @reconciled="terminalReconciled" />
 </section>
</template>
<style scoped>
.tool-process-lock{border:0;padding:0;margin:0;min-width:0}
.managed-choice{display:flex;gap:8px;align-items:start}.managed-choice input{width:auto;flex:none;margin-top:4px}.command-help{margin:12px 0}.command-help li{margin:7px 0;overflow-wrap:anywhere}.command-help code{white-space:pre-wrap;overflow-wrap:anywhere}.conversation{margin-bottom:22px}.conversation h2{font-size:1.15rem}.conversation-heading{display:flex;justify-content:space-between;align-items:start;gap:16px;flex-wrap:wrap}.conversation-heading>div{flex:1;min-width:200px}.conversation-history{padding:0;list-style:none}.conversation-history li{padding:16px 0;border-bottom:1px solid #e2e8f0;overflow-wrap:anywhere}.human,.assistant{white-space:pre-wrap;line-height:1.65}.human strong,.human span,.assistant strong,.assistant span{display:block}.turn-state{font-size:.85rem;color:#526366}.planning-lock{border-left:4px solid #b7791f;padding:12px;background:#fffbeb}.planning-lock button{margin:4px 10px 4px 0}fieldset{border:0;padding:0;min-width:0}label{display:block;margin:14px 0}textarea,input{display:block;width:100%;box-sizing:border-box;margin-top:6px}textarea{resize:vertical}button{max-width:100%;overflow-wrap:anywhere}@media(max-width:700px){.conversation-heading{display:block}.conversation-heading>div{min-width:0}}
</style>
