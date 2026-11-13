<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {allowedStopOperator,canUseStopTicket,FRESH_READ_MS,issueStopTicket,parseStopPreview,parseStopResult,
 resourcePins,sameStopOperator,stopAnchorKey,stopRecoveryPath,takeStopTicket,
 type ResourcePins,type StopAnchor,type StopOperator,type StopPreview,type StopResult,type StopTicket} from '../cancelled-runtime-stop';
const props=defineProps<{operator:StopOperator;anchor:StopAnchor;readOperator:()=>StopOperator}>();
const emit=defineEmits<{(event:'authorization-lost'):void;(event:'stop-observed',value:StopResult):void}>();
const token=ref(''),reading=ref(false),posting=ref(false),preview=ref<StopPreview|null>(null),ticket=ref<StopTicket|null>(null);
const pinned=ref<ResourcePins|null>(null),showConfirm=ref(false),confirmed=ref(false),unknownStop=ref(false),error=ref(''),notice=ref('');
const dialog=ref<HTMLElement|null>(null),stopButton=ref<HTMLButtonElement|null>(null);
let sequence=0,controller:AbortController|null=null,expiry:number|undefined;
const key=()=>stopAnchorKey(props.anchor,props.operator);
const allowed=computed(()=>allowedStopOperator(props.operator));
const busy=computed(()=>reading.value||posting.value);
const canStop=computed(()=>allowed.value&&!busy.value&&canUseStopTicket(ticket.value,props.anchor,props.operator,Date.now()));
function clear(){sequence++;controller?.abort();controller=null;window.clearTimeout(expiry);token.value='';reading.value=false;posting.value=false;
 preview.value=null;ticket.value=null;pinned.value=null;showConfirm.value=false;confirmed.value=false;unknownStop.value=false;error.value='';notice.value='';}
function identityCurrent(){try{if(sameStopOperator(props.operator,props.readOperator()))return true;}catch{/* fail closed */}
 clear();error.value='工作身份已变化，本次令牌和停止依据已清空。';emit('authorization-lost');return false;}
function current(id:number,original:string){return id===sequence&&original===key()&&identityCurrent();}
class RecoveryHTTPError extends Error{constructor(public status:number){super('未取得原运行的可信停止回执，请只读核对。');}}
async function request(secret:string,op:StopOperator,signal:AbortSignal,body?:unknown):Promise<unknown>{
 const response=await fetch('/console'+stopRecoveryPath(props.anchor),{method:body===undefined?'GET':'POST',signal,cache:'no-store',redirect:'error',
  headers:{'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':secret,
   ...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body:JSON.stringify(body)})});
 if(!response.ok)throw new RecoveryHTTPError(response.status);
 const text=await response.text();if(text.length>32768)throw new Error('untrusted receipt');
 try{return JSON.parse(text);}catch{throw new Error('untrusted receipt');}
}
function failed(e:unknown){ticket.value=null;preview.value=null;showConfirm.value=false;confirmed.value=false;window.clearTimeout(expiry);
 error.value='未取得当前身份下同一原运行的可信回执。请重新提供令牌，只读核对原运行。';
 if(e instanceof RecoveryHTTPError&&[401,403,404].includes(e.status)){pinned.value=null;emit('authorization-lost');}}
async function read(){
 if(busy.value||showConfirm.value||!allowed.value||!token.value.trim()||!identityCurrent())return;
 const original=key(),id=++sequence,secret=token.value.trim(),op={...props.operator};token.value='';ticket.value=null;preview.value=null;
 error.value='';notice.value='';controller?.abort();const active=new AbortController();controller=active;reading.value=true;
 const timeout=window.setTimeout(()=>active.abort(),55000);
 try{const raw=await request(secret,op,active.signal);if(!current(id,original))return;
  const value=parseStopPreview(raw,props.anchor,op,pinned.value);preview.value=value;
  if(value.status==='verified_current_read'&&pinned.value===null)pinned.value=resourcePins(value);
  ticket.value=issueStopTicket(value,props.anchor,op,Date.now());window.clearTimeout(expiry);
  if(ticket.value){expiry=window.setTimeout(()=>{ticket.value=null;token.value='';showConfirm.value=false;confirmed.value=false;
    notice.value='这次原运行核对已过期，请再次只读核对。';},FRESH_READ_MS);
   notice.value='已核对到原运行仍未终结。若要再次请求停止，请重新填写令牌并明确确认。';
  }else notice.value=value.status==='unknown'?'原运行状态仍未知，请保留标识；本页不会自动重发停止。':'已读取原运行状态，本次没有可再次停止的运行。';
 }catch(e){if(current(id,original))failed(e);}finally{window.clearTimeout(timeout);if(id===sequence)reading.value=false;}
}
async function openConfirm(){if(!canStop.value||!token.value.trim()||!identityCurrent())return;confirmed.value=false;showConfirm.value=true;await nextTick();dialog.value?.focus();}
async function closeConfirm(){if(posting.value)return;showConfirm.value=false;confirmed.value=false;token.value='';await nextTick();stopButton.value?.focus();}
async function stop(){
 if(posting.value||reading.value||!showConfirm.value||!token.value.trim()||!identityCurrent())return;
 const secret=token.value.trim(),op={...props.operator};token.value='';
 let body:{confirmed:true;run_id:string;definition_digest:string;basis_digest:string};
 try{const dispatch=takeStopTicket(ticket.value,props.anchor,op,props.readOperator(),Date.now(),confirmed.value,true);
  ticket.value=dispatch.consumed;body=dispatch.body;
 }catch{ticket.value=null;showConfirm.value=false;confirmed.value=false;error.value='请重新核对原运行并再次明确确认。';return;}
 const original=key(),id=++sequence;window.clearTimeout(expiry);controller?.abort();const active=new AbortController();controller=active;
 posting.value=true;showConfirm.value=false;confirmed.value=false;error.value='';notice.value='';
 const timeout=window.setTimeout(()=>active.abort(),55000);
 try{const raw=await request(secret,op,active.signal,body);if(!current(id,original))return;
  const value=parseStopResult(raw,props.anchor,op,pinned.value);ticket.value=null;preview.value=null;
  unknownStop.value=value.status==='unknown';emit('stop-observed',value);
  notice.value=value.status==='unknown'?'停止回执仍未知。先只读核对原运行，再由本人决定是否再次请求停止。':
   value.idempotent_terminal?'原运行已有执行器终态，本次没有再次请求停止。':
   value.stop_requested?'已向同一原运行请求停止。请只读核对后续状态；此回执不证明物理进程已停止。':'已读取原运行回执；未取得新的停止请求证据。';
 }catch(e){if(current(id,original)){unknownStop.value=true;failed(e);notice.value='本次停止结果待核对；不会自动重发。';}}
 finally{window.clearTimeout(timeout);if(id===sequence)posting.value=false;}
}
function trap(event:KeyboardEvent){if(event.key!=='Tab'||!dialog.value)return;const nodes=Array.from(dialog.value.querySelectorAll<HTMLElement>('input:not(:disabled),button:not(:disabled)'));
 if(!nodes.length)return;const index=nodes.indexOf(document.activeElement as HTMLElement);if(event.shiftKey&&index<=0){event.preventDefault();nodes.at(-1)?.focus();}
 else if(!event.shiftKey&&(index<0||index===nodes.length-1)){event.preventDefault();nodes[0]?.focus();}}
function identityEvent(){identityCurrent();}
watch(key,clear);onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template>
 <section class="cancelled-stop" aria-label="已取消请求的原运行停止恢复">
  <h4>核对并停止已取消请求的原运行</h4>
  <p>业务请求已取消。此处只核对并再次请求停止同一个执行器运行，不会生成提案或保存草稿。</p>
  <p>原运行 <code>{{anchor.run_id}}</code> · 目标 {{anchor.target_agent_id}}@{{anchor.target_version}}</p>
  <label>本次原运行核对／停止用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="busy" /></label>
  <p>每次发送后令牌立即清空。只读核对后，如需再次停止，须重新填写当前令牌并确认。</p>
  <button type="button" :disabled="busy||showConfirm||!allowed||!token.trim()" @click="read">只读核对原运行</button>
  <p v-if="preview" role="status">{{preview.status==='unknown'?'原运行状态待核对':preview.runtime_state==='working'?'原运行仍在处理':preview.runtime_state==='submitted'?'原运行已登记，尚未终结':'已读取原运行的执行器终态'}}。</p>
  <p v-if="unknownStop" role="status">上次停止结果未知。新的只读状态不证明上次请求没有执行，不会自动重投。</p>
  <button v-if="canStop" ref="stopButton" type="button" :disabled="!token.trim()" @click="openConfirm">再次请求停止同一原运行</button>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <section v-if="showConfirm" ref="dialog" role="alertdialog" aria-modal="true" aria-label="再次停止同一原运行确认" tabindex="-1"
   @keydown.esc.stop.prevent="closeConfirm" @keydown="trap">
   <h4>确认再次请求停止这个原运行</h4><p><code>{{anchor.run_id}}</code>。停止不能撤销已有工具效果，回执不代表物理推理已结束。</p>
   <label><input v-model="confirmed" type="checkbox" :disabled="posting" />我已核对原运行，明确要求再次停止它。</label>
   <button type="button" :disabled="posting||!confirmed||!token.trim()||!canStop" @click="stop">确认再次停止原运行</button>
   <button type="button" :disabled="posting" @click="closeConfirm">返回继续核对</button>
  </section>
 </section>
</template>
<style scoped>
.cancelled-stop{margin:14px 0;padding:14px;border:1px solid #b8ccc3;border-radius:8px}.cancelled-stop p,.cancelled-stop code{overflow-wrap:anywhere}
.cancelled-stop label{display:block;margin:12px 0}.cancelled-stop input[type=password]{display:block;width:100%;box-sizing:border-box}
.cancelled-stop button{margin:6px 10px 6px 0;max-width:100%;white-space:normal}.cancelled-stop [role=alertdialog]{padding:14px;border:2px solid #456c61}
</style>
