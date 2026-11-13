<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import AgentLifecycle from '../views/AgentLifecycle.vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {currentRegressionReference,releaseReferenceHint} from '../builder-release';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;blocked:boolean}>();
const emit=defineEmits<{(event:'busy-change',value:boolean):void;(event:'authorization-lost'):void;(event:'mutation-completed'):void}>();
const mounted=ref(false),token=ref(''),reading=ref(false),childBusy=ref(false),reference=ref<string|undefined>(),error=ref(''),notice=ref('');
let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version]);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
watch(()=>reading.value||childBusy.value,v=>emit('busy-change',v));
function clear(){sequence++;controller?.abort();token.value='';reference.value=undefined;error.value='';notice.value='';reading.value=false;childBusy.value=false;emit('busy-change',false);}
function currentIdentity(){const op=savedOperator();if(op.tenant!==props.operator.tenant||op.user!==props.operator.user||op.role!==props.operator.role){clear();emit('authorization-lost');return false;}return true;}
async function readHint(){
 if(reading.value||childBusy.value||props.blocked||!allowed.value||!token.value.trim()||!currentIdentity())return;
 const id=++sequence,key=scope(),op={...props.operator},sid=props.sessionId;const credential=token.value.trim();token.value='';controller?.abort();controller=new AbortController();reading.value=true;error.value='';notice.value='';
 const context={sessionId:sid,agentId:props.agentId,version:props.version,operator:op};
 async function read(path:string){const response=await fetch('/console/builder/sessions/'+encodeURIComponent(sid)+'/quality/'+path,{cache:'no-store',redirect:'error',signal:controller?.signal,headers:{'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,'X-AI-User-Token':credential}});if(!response.ok)throw new ConsoleRequestError(response.status,'未能核验当前会话的质量引用。');return response.json();}
 try{
  const state=await read('state');if(id!==sequence||key!==scope()||!currentIdentity())return;
  const rid=currentRegressionReference(state,context);if(!rid){notice.value='当前没有可读取的回归引用。可在下方按原规则准备0%候选，再完成实际回归；不会自动发布。';return;}
  const report=await read('regressions/'+encodeURIComponent(rid)+'/report');if(id!==sequence||key!==scope()||!currentIdentity())return;
  reference.value=releaseReferenceHint(report,rid,context);notice.value='已填入当前报告引用，仅是待核验提示；仍需在发布面板重新检查并人工确认。';
 }catch(e){if(id===sequence&&key===scope()){error.value=e instanceof Error?e.message:'报告引用不可核验。';if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){reference.value=undefined;emit('authorization-lost');}}}
 finally{if(id===sequence)reading.value=false;}
}
function toggle(event:Event){if((event.target as HTMLDetailsElement).open)mounted.value=true;}
watch(scope,clear);
onMounted(()=>{window.addEventListener('storage',currentIdentity);window.addEventListener('focus',currentIdentity);});
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',currentIdentity);window.removeEventListener('focus',currentIdentity);});
</script>
<template>
 <details class="session-release" aria-label="当前会话发布与灰度" @toggle="toggle"><summary>当前会话发布与灰度</summary>
  <p>仅针对 {{agentId}} · {{version}}。复用原发布检查、人工确认和未知结果恢复；不会因模型回复或报告提示自动发布，也不是生产部署。</p>
  <form @submit.prevent="readHint"><label>本次发布引用用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="reading||childBusy||blocked||!allowed" /></label><button type="submit" :disabled="reading||childBusy||blocked||!allowed||!token.trim()">读取当前回归引用（未验证）</button></form>
  <p>令牌只用于本次只读核验，立即清空，不写入发布参数或本地存储。</p><p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <fieldset :disabled="(blocked&&!childBusy)||!allowed"><AgentLifecycle v-if="mounted" :key="scope()" :embedded="true" :session-id="sessionId" :release-only="true" :agent="agentId" :version="version" :evaluation-reference="reference" @busy-change="childBusy=$event" @mutation-completed="emit('mutation-completed')" /></fieldset>
 </details>
</template>
<style scoped>
.session-release{border:1px solid #d5e0df;border-radius:8px;padding:16px;margin:20px 0;min-width:0}.session-release summary{cursor:pointer;font-weight:600}.session-release form{display:flex;gap:12px;align-items:end;flex-wrap:wrap}.session-release label{display:block;flex:1;min-width:180px}.session-release input{display:block;width:100%;box-sizing:border-box;margin-top:6px}.session-release fieldset{border:0;padding:0;min-width:0}.session-release p{overflow-wrap:anywhere}
</style>
