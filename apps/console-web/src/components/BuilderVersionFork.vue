<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {forkSource,forkReceipt,forkNoEffect,forkStorageKey,parseForkIntent,type ForkIntent} from '../builder-version-fork';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;blocked:boolean}>();
const emit=defineEmits<{(event:'session-ready',sid:string):void;(event:'busy-change',busy:boolean):void;(event:'authorization-lost'):void}>();
const token=ref(''),newVersion=ref(''),digest=ref(''),confirmed=ref(false),busy=ref(false),intent=ref<ForkIntent|null>(null),error=ref(''),notice=ref(''),corrupt=ref(false);
let sequence=0,controller:AbortController|null=null;
const scope=()=>({operator:{...props.operator},sessionId:props.sessionId,agentId:props.agentId,version:props.version});
const key=()=>forkStorageKey(scope());const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
watch(()=>busy.value||!!intent.value||corrupt.value,v=>emit('busy-change',v));
function identity(){const op=savedOperator();if(op.tenant!==props.operator.tenant||op.user!==props.operator.user||op.role!==props.operator.role){token.value='';digest.value='';emit('authorization-lost');return false;}return true;}
function load(){sequence++;controller?.abort();token.value='';digest.value='';confirmed.value=false;busy.value=false;intent.value=null;corrupt.value=false;error.value='';notice.value='';try{const raw=sessionStorage.getItem(key());if(raw){intent.value=parseForkIntent(JSON.parse(raw));newVersion.value=intent.value.new_version;notice.value='发现原复制请求，只能先只读核对回执。';}}catch(e){error.value=e instanceof Error?e.message:'原复制记录不可读。';corrupt.value=true;emit('busy-change',true);}}
async function act(kind:'source'|'create'|'read'){
 if(busy.value||corrupt.value||!allowed.value||!token.value.trim()||!identity()||(kind!=='read'&&(props.blocked||intent.value)))return;
 if(kind==='create'&&(!digest.value||!confirmed.value||!newVersion.value.trim()||newVersion.value.trim()===props.version||newVersion.value.trim().length>32))return;
 const frozen=scope(),frozenKey=key(),id=++sequence,credential=token.value.trim();token.value='';busy.value=true;error.value='';notice.value='';controller=new AbortController();
 let request=intent.value;
 try{
  if(kind==='create'){request={request_id:crypto.randomUUID(),new_version:newVersion.value.trim(),source_digest:digest.value};sessionStorage.setItem(frozenKey,JSON.stringify(request));intent.value=request;}
  const path='/console/builder/sessions/'+encodeURIComponent(frozen.sessionId)+'/version-forks'+(kind==='source'?'/source':kind==='read'?'/'+encodeURIComponent(request!.request_id):'');
  const response=await fetch(path,{method:kind==='create'?'POST':'GET',cache:'no-store',redirect:'error',signal:controller.signal,headers:{'X-Console-User':frozen.operator.user,'X-Console-Role':frozen.operator.role,'X-Console-Tenant':frozen.operator.tenant,'X-AI-User-Token':credential,...(kind==='create'?{'Content-Type':'application/json'}:{})},...(kind==='create'?{body:JSON.stringify(request)}:{})});
  if(id!==sequence||frozenKey!==key()||!identity())return;
  if(!response.ok&&kind==='create'){let rejected:unknown;try{rejected=await response.json();}catch{}if(forkNoEffect(response.status,rejected)){sessionStorage.removeItem(frozenKey);intent.value=null;digest.value='';confirmed.value=false;throw new Error('本次复制已明确拒绝且未创建新提案。请重新核对发布源并选择可用的新版本号。');}}
  if(!response.ok)throw new ConsoleRequestError(response.status,kind==='source'?'当前发布源不可读取。':'原复制请求尚无可验证成功回执；保留请求编号，仅可只读核对。');
  const raw=await response.json();if(id!==sequence||frozenKey!==key()||!identity())return;
  if(kind==='source'){digest.value=forkSource(raw,frozen);notice.value='已核对当前已发布源。复制只会生成待确认提案，不保存、不发布。';}
  else {const sid=forkReceipt(raw,frozen,request!);sessionStorage.removeItem(frozenKey);intent.value=null;notice.value=raw.action.state==='completed'?'原提案已有保存回执，仅只读打开新会话。':raw.action.state==='cancelled'?'原提案已取消，仅只读打开新会话，没有重新创建或保存。':'已生成新版本待确认提案；尚未保存或发布。';emit('session-ready',sid);}
 }catch(e){if(id===sequence){error.value=e instanceof Error?e.message:'请求结果未知，请只读核对原请求。';if(e instanceof ConsoleRequestError&&[401,403].includes(e.status))emit('authorization-lost');}}
 finally{if(id===sequence)busy.value=false;}
}
watch(key,load);onMounted(()=>{load();window.addEventListener('storage',identity);window.addEventListener('focus',identity);});onBeforeUnmount(()=>{sequence++;controller?.abort();token.value='';window.removeEventListener('storage',identity);window.removeEventListener('focus',identity);emit('busy-change',false);});
</script>
<template><section class="version-fork" aria-label="从当前发布版本创建新版本"><h2>从当前发布版本创建新版本</h2><p>复制 {{agentId}} · {{version}} 的权威完整配置到同一 Agent 的新版本提案。仍需人工确认保存，之后重新调试、评测和发布。</p>
<label>本次复制版本用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="busy||!allowed" /></label>
<button :disabled="busy||corrupt||blocked||!!intent||!allowed||!token.trim()" @click="act('source')">核对当前已发布源</button>
<template v-if="digest&&!intent"><label>新版本号<input v-model="newVersion" maxlength="32" :disabled="busy||blocked" /></label><label><input v-model="confirmed" type="checkbox" :disabled="busy||blocked" />确认复制权威源为待确认提案，不立即保存或发布</label><button :disabled="busy||blocked||!confirmed||!token.trim()||!newVersion.trim()||newVersion.trim()===version" @click="act('create')">创建新版本待确认提案</button></template>
<div v-if="intent"><p role="status">复制请求 {{intent.request_id}} 的结果待核对。保留同一请求，不自动重新提交。</p><button :disabled="busy||!allowed||!token.trim()" @click="act('read')">只读核对原复制请求</button></div><p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p></section></template>
<style scoped>.version-fork{border:1px solid #d5e0df;border-radius:8px;padding:16px;margin:20px 0;min-width:0}.version-fork label{display:block;margin:12px 0}.version-fork input[type=password],.version-fork input:not([type]){max-width:100%;box-sizing:border-box}.version-fork p{overflow-wrap:anywhere}.version-fork button{margin:6px}</style>
