<script setup lang="ts">
/**
 * selected执行准入状态区（只读）。挂在"已保存版本工具兼容核对"卡内selected分支，
 * 表单（AgentBuilder）与对话（BuilderAssistant）双入口共用，同revision读取一致。
 * 契约已冻结（见 src/selected-admission.ts）；端点未接时显示"准入服务未接"，绝不伪称通过；
 * deny投影binding=null，不显示"绑定 revision 0"类伪造值。
 */
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {savedOperator,type Operator} from '../console-client';
import {ADMISSION_DECISION_LABELS,admissionReasonText,fetchSelectedAdmission,type AdmissionRead} from '../selected-admission';
const props=defineProps<{operator:Operator;agentId:string;version:string;revision:number;status:string;tools:string[];sessionId?:string;sessionRevision?:number;blocked?:boolean}>();
const emit=defineEmits<{(event:'authorization-lost'):void}>();
const credential=ref(''),busy=ref(false),read=ref<AdmissionRead|null>(null),error=ref('');let sequence=0,controller:AbortController|null=null;
const scope=()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.agentId,props.version,props.revision,props.status,props.sessionId,props.sessionRevision,props.tools]);
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
function clear(){sequence++;controller?.abort();controller=null;credential.value='';busy.value=false;read.value=null;error.value='';}
function identityCurrent(){const now=savedOperator();if(now.tenant!==props.operator.tenant||now.user!==props.operator.user||now.role!==props.operator.role){clear();error.value='工作身份已变化，请刷新后重新读取执行准入。';emit('authorization-lost');return false;}return true;}
async function readAdmission(){
 if(busy.value||props.blocked||!allowed.value||!credential.value.trim()||!identityCurrent())return;
 const token=credential.value.trim(),key=scope(),id=++sequence,operator={...props.operator};
 credential.value='';read.value=null;error.value='';busy.value=true;controller=new AbortController();const active=controller,timer=window.setTimeout(()=>active.abort(),25000);
 try{const value=await fetchSelectedAdmission({operator,agentId:props.agentId,version:props.version,revision:props.revision,status:props.status,tools:props.tools,...(props.sessionId?{sessionId:props.sessionId,sessionRevision:props.sessionRevision}:{})},token,active.signal);
  if(id!==sequence||key!==scope()||props.blocked||!identityCurrent())return;read.value=value;
 }catch(e){if(id===sequence){error.value=e instanceof Error?e.message:'执行准入读取未知，请只读重查。';}}finally{window.clearTimeout(timer);if(id===sequence)busy.value=false;}
}
watch(scope,clear);watch(()=>props.blocked,value=>{if(value)clear();});function identityEvent(){identityCurrent();}
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});onBeforeUnmount(()=>{clear();window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template><section class="selected-admission" aria-label="selected执行准入状态"><h4>执行准入状态</h4><p>许可与执行资格分离：上方许可核对不构成执行资格。此处只读取当前准入判定；真实执行仍在Run创建时由服务端fresh判定，本读取不授权执行。</p><form @submit.prevent="readAdmission()"><label>本次执行准入读取用户令牌<input v-model="credential" type="password" autocomplete="off" :disabled="busy||blocked||!allowed" /></label><div class="actions"><button :disabled="busy||blocked||!allowed||!credential.trim()">读取selected执行准入状态</button></div></form><p v-if="busy" role="status">正在读取执行准入…</p><p v-if="error" role="alert">{{error}}</p><section v-if="read" aria-label="本次执行准入读取结果"><p v-if="read.kind==='unavailable'" role="status">准入服务未接：当前未取得执行准入判定，不视为通过。</p><template v-else-if="read.kind==='ok'"><p>整体判定：<strong :class="'admission-'+read.admission.decision">{{ ADMISSION_DECISION_LABELS[read.admission.decision] }}</strong><template v-if="read.admission.reason_codes.length"> · {{ admissionReasonText(read.admission.reason_codes) }}</template></p><ul><li v-for="tool in read.admission.tools" :key="tool.name">{{tool.name}} · {{ ADMISSION_DECISION_LABELS[tool.decision] }}<template v-if="tool.reason_codes.length"> · {{ admissionReasonText(tool.reason_codes) }}</template></li></ul><p v-if="read.admission.binding">绑定 revision {{ read.admission.binding.revision }} · 执行资格 {{ read.admission.executes_actions?'可执行':'不可执行' }} · 质量资格 {{ read.admission.quality_eligible?'具备':'不具备' }}；许可不构成授权，拒绝时不登记试跑。</p><p v-else>拒绝判定不携带版本绑定与执行/质量资格；许可不构成授权，拒绝时不登记试跑。</p></template><p v-else role="status">待判定：{{ read.message }}</p></section></section></template>
<style scoped>.selected-admission{margin-top:8px;padding-top:8px;border-top:1px dashed #d5e0df;min-width:0}.selected-admission h4{margin:0 0 4px}.selected-admission label{display:block}.selected-admission input{display:block;width:100%;box-sizing:border-box}.selected-admission .actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}.selected-admission ul{margin:6px 0;padding-left:20px}.admission-deny{color:#a2362f}.admission-allow{color:#1d6b3f}.admission-undetermined{color:#8a6d1a}@media(max-width:600px){.selected-admission .actions>*{width:100%}}</style>
