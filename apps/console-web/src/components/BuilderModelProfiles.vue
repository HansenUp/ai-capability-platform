<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {applyLocalTargetProfile,parseLocalProfiles,parseCreateLocalProfiles,type ProfileCatalog} from '../builder-model-profiles';

const props=defineProps<{operator:Operator;sessionId?:string;agentId?:string;version?:string;currentConfig:string;blocked:boolean;currentModelAlias?:string;applyLabel?:string}>();
const emit=defineEmits<{(event:'apply-profile',value:{model_alias:string;harness:string;config:Record<string,unknown>}):void;(event:'authorization-lost'):void;(event:'busy-change',value:boolean):void}>();
const token=ref(''),busy=ref(false),error=ref(''),notice=ref(''),catalog=ref<ProfileCatalog|null>(null);
let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version]);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const createContext=computed(()=>props.sessionId===undefined);
const selected=computed(()=>catalog.value?.profiles[0]);
const application=computed(()=>{if(!selected.value)return null;try{return {value:applyLocalTargetProfile(props.currentConfig,selected.value),error:''};}catch(e){return {value:null,error:e instanceof Error?e.message:'当前配置与模型不兼容。'};}});
function clear(){sequence++;controller?.abort();token.value='';catalog.value=null;error.value='';notice.value='';busy.value=false;emit('busy-change',false);}
function identityCurrent(){const op=savedOperator();if(op.user!==props.operator.user||op.tenant!==props.operator.tenant||op.role!==props.operator.role){clear();error.value='工作身份已变化，请重新读取当前会话。';emit('authorization-lost');return false;}return true;}
async function load(){
 if(props.blocked||busy.value||!allowed.value||!token.value.trim()||!identityCurrent())return;
 const id=++sequence,key=scope(),op={...props.operator};controller?.abort();controller=new AbortController();busy.value=true;emit('busy-change',true);error.value='';notice.value='';catalog.value=null;const terminalToken=token.value.trim();token.value='';
 try{
  const response=await fetch((createContext.value?'/console/builder/create-context/model-profiles':'/console/builder/sessions/'+encodeURIComponent(props.sessionId! )+'/model-profiles'),{cache:'no-store',redirect:'error',signal:controller.signal,headers:{'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':terminalToken}});
  if(!response.ok)throw new ConsoleRequestError(response.status,'未取得当前用户可核验的本地目标模型。');
  const raw=await response.json();if(id!==sequence||key!==scope()||!identityCurrent())return;
  catalog.value=createContext.value?parseCreateLocalProfiles(raw,op):parseLocalProfiles(raw,{sessionId:props.sessionId!,agentId:props.agentId!,version:props.version!,operator:op});
 }catch(e){if(id===sequence&&key===scope()){catalog.value=null;error.value=e instanceof Error?e.message:'模型读取失败。';if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status)){token.value='';emit('authorization-lost');}}}
 finally{if(id===sequence){busy.value=false;emit('busy-change',false);}}
}
function apply(){if(props.blocked||busy.value||!allowed.value||!identityCurrent()||!application.value?.value)return;emit('apply-profile',application.value.value);notice.value='模型配置已用于本次编辑，尚未保存、执行或发布。请继续核对提案差异并确认。';}
function identityEvent(){void identityCurrent();}
watch(scope,clear);
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});
onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template>
 <section class="model-profiles" aria-label="可运行本地模型选择">
  <h3>选择可运行的本地模型</h3><p>规划模型与目标 Agent 的执行模型独立。当前目录仅提供已核验的本地独立生成模板；选择后，保存与执行仍会重新校验。</p>
  <div class="profile-read-controls"><label>模型目录用户令牌<input v-model="token" type="password" autocomplete="off" @keydown.enter.stop.prevent="load" :disabled="busy||blocked||!allowed" /></label><button type="button" @click="load" :disabled="busy||blocked||!allowed||!token.trim()">读取可运行本地模型</button></div>
  <p class="muted">令牌读取时立即清空，不写入提案、会话或本地存储。</p><p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
  <div v-if="catalog">
   <p v-if="!catalog.available" role="status">当前锁定目标模型不可用，没有可用于提案的模型模板。</p>
   <template v-else><h4>{{catalog.metadata.model_id}}</h4><p>模型别名：local-qwen。使用已核本地生成权重；模板的 mock 执行内核不表示 Echo 回答。读取可用不等于执行授权或质量通过。</p>
    <p>仅支持公开文本，不兼容工具、RAG、Skill、Hook、资源挂载、交互续跑和模型版本混合配置。不会自动删除现有能力或降低数据级别。</p>
    <p>当前模型：{{currentModelAlias||'未指定'}}。采用模板将明确替换模型配置；未知扩展字段保留，最终变更仍需核对差异并人工确认。</p>
    <p v-if="application?.error" role="alert">{{application.error}}</p><button type="button" :disabled="busy||blocked||!allowed||!application?.value" @click="apply">{{applyLabel||'用于本次提案'}}</button>
   </template>
  </div>
 </section>
</template>
<style scoped>
.model-profiles{border:1px solid #d5e0df;border-radius:8px;padding:16px;margin:16px 0;min-width:0}.model-profiles .profile-read-controls{display:flex;gap:12px;align-items:end;flex-wrap:wrap}.model-profiles label{display:block;flex:1;min-width:180px}.model-profiles input{display:block;width:100%;box-sizing:border-box;margin-top:6px}.model-profiles p,.model-profiles h4{overflow-wrap:anywhere}.model-profiles button{max-width:100%;white-space:normal}
</style>
