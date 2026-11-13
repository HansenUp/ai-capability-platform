<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {builderSkillsCommand,parseBuilderSkills} from '../builder-skills';
import type {SkillCatalog} from '../capability-catalog';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;currentConfig:string;blocked:boolean}>();
const emit=defineEmits<{(event:'prepare-command',value:string):void;(event:'authorization-lost'):void;(event:'busy-change',value:boolean):void}>();
const token=ref(''),busy=ref(false),error=ref(''),notice=ref(''),catalog=ref<SkillCatalog|null>(null),selected=ref<string[]>([]);
let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version,props.currentConfig]);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const command=computed(()=>{if(!catalog.value||!selected.value.length)return {value:'',error:''};try{return {value:builderSkillsCommand(props.currentConfig,catalog.value,selected.value),error:''};}catch(e){return {value:'',error:e instanceof Error?e.message:'Skill配置不兼容。'};}});
function clear(){sequence++;controller?.abort();token.value='';catalog.value=null;selected.value=[];error.value='';notice.value='';busy.value=false;emit('busy-change',false);}
function identityCurrent(){const o=savedOperator();if(o.user!==props.operator.user||o.tenant!==props.operator.tenant||o.role!==props.operator.role){clear();error.value='工作身份已变化，请重新读取Skill目录。';emit('authorization-lost');return false;}return true;}
async function read(){
 if(props.blocked||busy.value||!allowed.value||!token.value.trim()||!identityCurrent())return;
 const id=++sequence,key=scope(),op={...props.operator},secret=token.value.trim();token.value='';catalog.value=null;selected.value=[];error.value='';notice.value='';controller?.abort();controller=new AbortController();busy.value=true;emit('busy-change',true);const active=controller;const timer=window.setTimeout(()=>active.abort(),45000);
 try{const headers={'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':secret};const readiness=await fetch('/console/agents/'+encodeURIComponent(props.agentId)+'/versions/'+encodeURIComponent(props.version)+'/debug-readiness',{cache:'no-store',redirect:'error',signal:controller.signal,headers});if(!readiness.ok)throw new ConsoleRequestError(readiness.status,'保存版本摘要读取失败。');const snapshot=await readiness.json();if(snapshot.agent_id!==props.agentId||snapshot.version!==props.version||typeof snapshot.config_digest!=='string'||!/^[a-f0-9]{64}$/.test(snapshot.config_digest))throw new Error('保存版本摘要范围不匹配。');if(id!==sequence||key!==scope()||!identityCurrent())return;const r=await fetch('/console/builder/sessions/'+encodeURIComponent(props.sessionId)+'/capabilities/skills?limit=20',{cache:'no-store',redirect:'error',signal:controller.signal,headers:{'X-Console-User':op.user,'X-Console-Tenant':op.tenant,'X-Console-Role':op.role,'X-AI-User-Token':secret}});if(!r.ok)throw new ConsoleRequestError(r.status,'当前Skill目录读取失败，未采用旧目录。');const raw=await r.json();if(id!==sequence||key!==scope()||!identityCurrent())return;catalog.value=parseBuilderSkills(raw,{operator:op,sessionId:props.sessionId,agentId:props.agentId,version:props.version},snapshot.config_digest);
 }catch(e){if(id===sequence&&key===scope()){catalog.value=null;error.value=e instanceof Error?e.message:'Skill目录读取失败。';if(e instanceof ConsoleRequestError&&[401,403,404].includes(e.status))emit('authorization-lost');}}
 finally{window.clearTimeout(timer);if(id===sequence){busy.value=false;emit('busy-change',false);}}
}
function apply(){if(props.blocked||busy.value||!allowed.value||!identityCurrent()||!command.value.value)return;emit('prepare-command',command.value.value);notice.value='已请求将Skill指令填入对话；如已有未发送内容，请先处理原文。核对后仍须明确发送，尚未保存或执行Skill。';}
function identityEvent(){identityCurrent();}
watch(scope,clear);
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template>
 <section class="builder-skills" aria-label="当前已保存版本可选Skill"><h3>选择已保存版本的Skill</h3><p>仅列出当前用户、此版本已保存工具范围和依赖策略核验匹配，最多20项。只读免审批Skill可在本入口选择；选择不代表Skill已执行。</p>
  <form @submit.prevent="read"><label>本次Skill目录用户令牌<input v-model="token" type="password" autocomplete="off" :disabled="busy||blocked" /></label><button type="submit" :disabled="busy||blocked||!allowed||!token.trim()">读取当前版本Skill目录</button></form><p>令牌发送后清空。目录按已保存版本读取，保存新增引用时仍需提供本次用户令牌重新核验。</p>
  <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><template v-if="catalog"><p v-if="!catalog.items.length" role="status">本次未发现可核验匹配Skill，不代表没有其他Skill。</p><ul><li v-for="skill in catalog.items" :key="skill.name+'@'+skill.version"><label class="choice"><input v-model="selected" type="checkbox" :value="skill.name+'@'+skill.version" :disabled="busy||blocked||skill.risk_level!=='read'||skill.requires_approval" /><span>{{skill.name}}@{{skill.version}} · {{skill.risk_level==='read'?'只读':'写入'}} · {{skill.requires_approval?'依赖需审批，本入口不可选':'本次依赖许可已核验'}}<small>依赖 {{skill.capabilities.join(' / ')||'无'}} · manifest {{skill.manifest_sha256}}</small></span></label></li></ul></template>
  <p v-if="command.error" role="alert">{{command.error}}</p><button type="button" :disabled="busy||blocked||!allowed||!command.value" @click="apply">将所选Skill填入对话，待我发送</button>
 </section>
</template>
<style scoped>
.builder-skills{padding:16px;border:1px solid #d5e0df;border-radius:8px;margin:16px 0;min-width:0}.builder-skills form{display:flex;flex-wrap:wrap;gap:12px;align-items:end}.builder-skills label{display:block;flex:1;min-width:140px;margin:8px 0}.builder-skills input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box}.builder-skills ul{padding:0;list-style:none}.builder-skills .choice{display:flex;align-items:start;gap:8px}.choice input{flex:none;width:auto;margin-top:4px}.choice span{min-width:0;overflow-wrap:anywhere}.choice small{display:block}.builder-skills button{max-width:100%;white-space:normal}
</style>
