<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {consumeTerminalTicket,parseTerminalPreview,parseTerminalResult,sameTerminalOperator,terminalAnchorKey,terminalOperatorAllowed,terminalRecoveryPath,terminalTicket,terminalTicketUsable,TERMINAL_FRESH_MS,type TerminalAnchor,type TerminalOperator,type TerminalPreview,type TerminalProof,type TerminalResult,type TerminalTicket} from '../builder-terminal-recovery';
const props=defineProps<{operator:TerminalOperator;anchor:TerminalAnchor;readOperator:()=>TerminalOperator;blocked?:boolean}>();
const emit=defineEmits<{(e:'authorization-lost'):void;(e:'busy-change',value:boolean):void;(e:'reconciled',value:TerminalResult):void}>();
const token=ref(''),reading=ref(false),posting=ref(false),preview=ref<TerminalPreview|null>(null),ticket=ref<TerminalTicket|null>(null),modal=ref(false),confirmed=ref(false),uncertain=ref(false),error=ref(''),notice=ref('');
const dialog=ref<HTMLElement|null>(null),actionButton=ref<HTMLButtonElement|null>(null);
let sequence=0,controller:AbortController|null=null,expiry:number|undefined;
const key=()=>terminalAnchorKey(props.anchor,props.operator),busy=computed(()=>reading.value||posting.value),allowed=computed(()=>terminalOperatorAllowed(props.operator));
const canConfirm=computed(()=>!props.blocked&&!busy.value&&allowed.value&&preview.value?.status==='verified_current_read'&&terminalTicketUsable(ticket.value,props.anchor,props.operator,Date.now()));
watch(()=>busy.value||modal.value||uncertain.value,value=>emit('busy-change',value),{immediate:true});
function clear(){sequence++;controller?.abort();controller=null;window.clearTimeout(expiry);token.value='';reading.value=false;posting.value=false;preview.value=null;ticket.value=null;modal.value=false;confirmed.value=false;uncertain.value=false;error.value='';notice.value='';}
function identityCurrent(){try{if(sameTerminalOperator(props.operator,props.readOperator()))return true;}catch{/* fail closed */}clear();error.value='工作身份已变化，本次令牌与终态依据已清空。';emit('authorization-lost');return false;}
function current(id:number,scope:string){return id===sequence&&scope===key()&&identityCurrent();}
class HTTPFailure extends Error{constructor(public status:number){super('原运行终态核对未获当前授权。');}}
async function request(secret:string,op:TerminalOperator,signal:AbortSignal,body?:unknown):Promise<unknown>{
 const response=await fetch('/console'+terminalRecoveryPath(props.anchor),{method:body===undefined?'GET':'POST',signal,cache:'no-store',redirect:'error',headers:{'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':secret,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body:JSON.stringify(body)})});
 if(!response.ok)throw new HTTPFailure(response.status);const text=await response.text();if(text.length>32768)throw new Error('untrusted receipt');return JSON.parse(text);
}
function failure(e:unknown){preview.value=null;ticket.value=null;modal.value=false;confirmed.value=false;window.clearTimeout(expiry);error.value='未取得同一原运行的可信终态回执。请提供当前令牌，只读核对；不会重发规划或自动收口。';if(e instanceof HTTPFailure&&[401,403,404].includes(e.status))emit('authorization-lost');}
async function read(){
 if(props.blocked||busy.value||modal.value||!allowed.value||!token.value.trim()||!identityCurrent())return;
 const secret=token.value.trim(),op={...props.operator},scope=key(),id=++sequence;token.value='';preview.value=null;ticket.value=null;error.value='';notice.value='';controller?.abort();const active=new AbortController();controller=active;reading.value=true;const timeout=window.setTimeout(()=>active.abort(),65000);
 try{const raw=await request(secret,op,active.signal);if(!current(id,scope))return;const value=parseTerminalPreview(raw,props.anchor,op);preview.value=value;window.clearTimeout(expiry);
  if(value.status==='verified_current_read'){
   ticket.value=terminalTicket(props.anchor,op,value.proof!.basis_digest,Date.now());expiry=window.setTimeout(()=>{ticket.value=null;token.value='';modal.value=false;confirmed.value=false;notice.value='本次终态核对已过期，请重新只读核对。';},TERMINAL_FRESH_MS);notice.value='已核对原运行的失败或取消终态。若要收口原规划，请重新填写令牌并明确确认。';
  }else if(value.status==='already_closed'){uncertain.value=false;notice.value='原规划已有服务端终态，本次仅作读取，没有再次修改。';}
  else notice.value='尚未取得可信的失败或取消终态，继续保留原请求；不能确认收口。';
 }catch(e){if(current(id,scope))failure(e);}finally{window.clearTimeout(timeout);if(id===sequence)reading.value=false;}
}
async function openConfirm(){if(!canConfirm.value||!token.value.trim()||!identityCurrent())return;confirmed.value=false;modal.value=true;await nextTick();dialog.value?.focus();}
async function closeConfirm(){if(posting.value)return;modal.value=false;confirmed.value=false;token.value='';await nextTick();actionButton.value?.focus();}
async function reconcile(){
 if(!modal.value||!canConfirm.value||!token.value.trim()||!identityCurrent())return;
 const secret=token.value.trim(),op={...props.operator},expected=preview.value?.proof as TerminalProof;token.value='';let body;
 try{const dispatch=consumeTerminalTicket(ticket.value,props.anchor,op,props.readOperator(),Date.now(),confirmed.value,true);ticket.value=dispatch.ticket;body=dispatch.body;}catch{ticket.value=null;modal.value=false;confirmed.value=false;error.value='请重新核对原运行，再明确确认。';return;}
 const scope=key(),id=++sequence;window.clearTimeout(expiry);controller?.abort();const active=new AbortController();controller=active;posting.value=true;modal.value=false;confirmed.value=false;uncertain.value=true;error.value='';notice.value='';const timeout=window.setTimeout(()=>active.abort(),65000);
 try{const raw=await request(secret,op,active.signal,body);if(!current(id,scope))return;const value=parseTerminalResult(raw,props.anchor,op,expected);ticket.value=null;preview.value=null;uncertain.value=false;notice.value=value.status==='reconciled'?'已收口这个原运行对应的规划，没有生成或保存提案，也没有重新推理。':'原规划已经收口，本次没有再次修改。';emit('reconciled',value);
 }catch(e){if(current(id,scope)){failure(e);notice.value='本次收口结果待核对。保留原请求，不能自动重发；请用当前令牌只读核对。';}}finally{window.clearTimeout(timeout);if(id===sequence)posting.value=false;}
}
function trap(event:KeyboardEvent){if(event.key!=='Tab'||!dialog.value)return;const nodes=Array.from(dialog.value.querySelectorAll<HTMLElement>('input:not(:disabled),button:not(:disabled)'));if(!nodes.length)return;const index=nodes.indexOf(document.activeElement as HTMLElement);if(event.shiftKey&&index<=0){event.preventDefault();nodes.at(-1)?.focus();}else if(!event.shiftKey&&(index<0||index===nodes.length-1)){event.preventDefault();nodes[0]?.focus();}}
function identityEvent(){identityCurrent();}
function beforeUnload(e:BeforeUnloadEvent){if(uncertain.value||posting.value||modal.value){e.preventDefault();e.returnValue='';}}
watch(key,clear);onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);window.addEventListener('beforeunload',beforeUnload);});onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);window.removeEventListener('beforeunload',beforeUnload);});
</script>
<template>
 <section aria-label="原失败运行终态收口" :aria-busy="busy">
  <h4>核对原运行并收口规划</h4><p>仅处理这个原请求对应的失败或取消运行。不会新建运行、收取提案、保存 Agent 或重新推理。</p>
  <p>目标 {{anchor.agent_id}}@{{anchor.version}} · 原运行 {{anchor.run_id}}</p>
  <label>本次原运行终态核对用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="busy||blocked" /></label><p>令牌发送即清空；确认收口前须重新填写。只读核对不是权限或物理停止证明。</p>
  <button type="button" :disabled="blocked||busy||modal||!allowed||!token.trim()" @click="read">只读核对原运行终态</button>
  <p v-if="preview?.status==='verified_current_read'">已核对到原运行{{preview.proof?.runtime_state==='failed'?'失败':'已取消'}}；原规划仍待本人确认收口。</p>
  <p v-else-if="preview?.status==='unknown'">原运行终态尚未得到可信确认，不能收口。</p><p v-else-if="preview?.status==='already_closed'">原规划已经收口，本次仅作读取。</p>
  <button v-if="ticket&&!ticket.consumed" ref="actionButton" type="button" :disabled="!canConfirm||!token.trim()" @click="openConfirm">准备收口这个原运行</button>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><p v-if="uncertain" role="status">原收口结果待核对，不能把超时当作未执行或另起请求。</p>
  <section v-if="modal" ref="dialog" role="alertdialog" aria-modal="true" aria-label="确认收口这个原运行" tabindex="-1" @keydown.esc.stop.prevent="closeConfirm" @keydown="trap">
   <h4>确认收口这个原运行</h4><p>只把原规划按已核对的失败或取消状态收口，不生成提案、保存配置或授权新运行；不证明推理进程已物理停止。</p>
   <label><input v-model="confirmed" type="checkbox" :disabled="posting" />我已核对原运行，明确确认收口这个原规划。</label>
   <button type="button" :disabled="!confirmed||!canConfirm||!token.trim()" @click="reconcile">确认收口这个原运行</button><button type="button" :disabled="posting" @click="closeConfirm">返回继续核对</button>
  </section>
 </section>
</template>
