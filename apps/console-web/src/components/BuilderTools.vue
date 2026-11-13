<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {builderToolsCommand,parseBuilderTools} from '../builder-tools';
import type {BuilderToolCatalog} from '../builder-tools';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;currentConfig:string;blocked:boolean}>();
const emit=defineEmits<{(event:'prepare-command',value:string):void;(event:'authorization-lost'):void;(event:'busy-change',value:boolean):void}>();
const token=ref(''),query=ref(''),busy=ref(false),error=ref(''),notice=ref(''),catalog=ref<BuilderToolCatalog|null>(null),selected=ref<string[]>([]);
let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version,props.currentConfig]);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const command=computed(()=>{if(!catalog.value||!selected.value.length)return {value:'',error:''};try{return {value:builderToolsCommand(props.currentConfig,catalog.value,selected.value),error:''};}catch(e){return {value:'',error:e instanceof Error?e.message:'工具配置不兼容。'};}});
function clear(){sequence++;controller?.abort();token.value='';query.value='';catalog.value=null;selected.value=[];error.value='';notice.value='';busy.value=false;emit('busy-change',false);}
function identityCurrent(){const o=savedOperator();if(o.user!==props.operator.user||o.tenant!==props.operator.tenant||o.role!==props.operator.role){clear();error.value='工作身份已变化，请重新读取工具目录。';emit('authorization-lost');return false;}return true;}
async function read(){
 if(props.blocked||busy.value||!allowed.value||!token.value.trim()||!query.value.trim()||!identityCurrent())return;
 const id=++sequence,key=scope(),q=query.value.trim(),op={...props.operator},secret=token.value.trim();token.value='';catalog.value=null;selected.value=[];error.value='';notice.value='';controller?.abort();controller=new AbortController();busy.value=true;emit('busy-change',true);const active=controller;const timer=window.setTimeout(()=>active.abort(),45000);
 try{const r=await fetch('/console/builder/sessions/'+encodeURIComponent(props.sessionId)+'/capabilities/tools?query='+encodeURIComponent(q)+'&limit=20',{cache:'no-store',redirect:'error',signal:controller.signal,headers:{'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':secret}});if(!r.ok)throw new ConsoleRequestError(r.status,'当前工具目录读取失败，未采用旧目录。');const raw=await r.json();if(id!==sequence||key!==scope()||!identityCurrent())return;catalog.value=parseBuilderTools(raw,{operator:op,sessionId:props.sessionId,agentId:props.agentId,version:props.version},q);
 }catch(e){if(id===sequence&&key===scope()){catalog.value=null;error.value=e instanceof Error?e.message:'工具目录读取失败。';if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status))emit('authorization-lost');}}
 finally{window.clearTimeout(timer);if(id===sequence){busy.value=false;emit('busy-change',false);}}
}
function apply(){if(props.blocked||busy.value||!allowed.value||!identityCurrent()||!command.value.value)return;emit('prepare-command',command.value.value);notice.value='已请求将工具指令填入对话；如已有未发送内容，请先处理原文。核对后仍须明确发送，尚未保存或执行工具。';}
function identityEvent(){identityCurrent();}
watch(scope,clear);watch(query,()=>{sequence++;controller?.abort();catalog.value=null;selected.value=[];notice.value='';busy.value=false;emit('busy-change',false);});
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template>
 <section class="builder-tools" aria-label="当前会话授权工具"><h3>选择当前授权工具</h3><p>按当前用户和此 Agent 查询，最多20项，并非完整权限清单。选择不会执行工具或替代保存、执行时的权限及审批。</p>
  <form @submit.prevent="read"><label>工具搜索<input v-model="query" maxlength="1000" :disabled="busy||blocked" /></label><label>本次工具目录用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="busy||blocked" /></label><button type="submit" :disabled="busy||blocked||!allowed||!query.trim()||!token.trim()">读取当前会话工具目录</button></form><p>令牌发送后清空。新建前 Skill 目录暂不可选；已保存版本可通过原能力配置继续。</p>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><template v-if="catalog"><p v-if="!catalog.tools.length" role="status">本次未发现可核验匹配工具，不代表没有其他工具。</p><ul><li v-for="tool in catalog.tools" :key="tool.id"><label class="choice"><input v-model="selected" type="checkbox" :value="tool.name" :disabled="busy||blocked||tool.risk_level!=='read'" /><span>{{tool.name}} · {{tool.risk_level==='read'?'只读':'写入，本入口不可选'}} · {{tool.decision==='require_approval'?'使用需审批':'当前策略允许'}}<small>{{tool.description}}</small></span></label></li></ul><p v-if="catalog.degraded">目录当前降级，仅展示已取得的真实匹配，不推断其余授权。</p></template>
  <p v-if="command.error" role="alert">{{command.error}}</p><button type="button" :disabled="busy||blocked||!allowed||!command.value" @click="apply">将所选工具填入对话，待我发送</button>
 </section>
</template>
<style scoped>
.builder-tools{padding:16px;border:1px solid #d5e0df;border-radius:8px;margin:16px 0;min-width:0}.builder-tools form{display:flex;flex-wrap:wrap;gap:12px;align-items:end}.builder-tools label{display:block;flex:1;min-width:140px;margin:8px 0}.builder-tools input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box}.builder-tools ul{padding:0;list-style:none}.builder-tools .choice{display:flex;align-items:start;gap:8px}.choice input{flex:none;width:auto;margin-top:4px}.choice span{min-width:0;overflow-wrap:anywhere}.choice small{display:block}.builder-tools button{max-width:100%;white-space:normal}
</style>
