<script setup lang="ts">
/**
 * 准入拒绝留痕（只读）。冻结判据 C-SEL-12 补偿项 R2：拒绝必须页面可见。
 *
 * 只读取 Console 只读转发端点的 Runtime 权威留痕；不提供任何写操作、不缓存、
 * 不把读取失败显示成"暂无记录"。
 */
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import QualityAdmissionDenialsView from './QualityAdmissionDenialsView.vue';
import {ConsoleRequestError,savedOperator,type Operator} from '../console-client';
import {denialRows,denialViewState,parseDenialTrail,type DenialTrailRow} from '../quality-denials';
const props=defineProps<{operator:Operator;agentId:string;version?:string;blocked?:boolean}>();
const tokenInput=ref(''),rows=ref<DenialTrailRow[]>([]),loaded=ref(false),busy=ref(false),error=ref('');
const allowed=computed(()=>['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.operator.role));
const view=computed(()=>denialViewState({busy:busy.value,loaded:loaded.value,error:error.value,rowCount:rows.value.length}));
const target=computed(()=>props.version?`${props.agentId}@${props.version}`:props.agentId);
let sequence=0,controller:AbortController|null=null;
function clear(){sequence++;controller?.abort();controller=null;tokenInput.value='';rows.value=[];loaded.value=false;busy.value=false;error.value='';}
function identityCurrent(){const op=savedOperator();if(op.user!==props.operator.user||op.tenant!==props.operator.tenant||op.role!==props.operator.role){clear();error.value='当前身份已变化，准入拒绝留痕与令牌已清空；请重新应用当前身份后读取。';return false;}return true;}
watch(()=>JSON.stringify([props.operator.tenant,props.operator.user,props.operator.role,props.agentId]),clear);
onBeforeUnmount(clear);
async function read(){
 if(busy.value||props.blocked)return;
 const agentId=props.agentId.trim();
 if(!allowed.value){error.value='当前角色不能读取准入拒绝留痕，需 ADMIN 及以上。';return;}
 if(!agentId){error.value='请先选定 Agent 版本，再读取准入拒绝留痕。';return;}
 if(!identityCurrent())return;
 const token=tokenInput.value.trim();tokenInput.value='';
 if(!token){error.value='需令牌读取：请填写当前用户令牌后再读取准入拒绝留痕。';return;}
 const id=++sequence;controller?.abort();const current=new AbortController();controller=current;busy.value=true;error.value='';rows.value=[];loaded.value=false;
 const timer=window.setTimeout(()=>current.abort(),20000);
 try{
  const query=`?agent_id=${encodeURIComponent(agentId)}&limit=20`;
  const response=await fetch('/console/quality/regressions/admission-denials'+query,{method:'GET',cache:'no-store',redirect:'error',signal:current.signal,headers:{'X-Console-User':props.operator.user,'X-Console-Role':props.operator.role,'X-Console-Tenant':props.operator.tenant,'X-AI-User-Token':token}});
  if(id!==sequence)return;
  if(!response.ok)throw new ConsoleRequestError(response.status,`HTTP ${response.status}：准入拒绝留痕读取失败（读取失败不代表没有拒绝记录）。`);
  const value=await response.json();
  if(id!==sequence)return;
  rows.value=denialRows(parseDenialTrail(value));loaded.value=true;
 }catch(e){
  if(id!==sequence)return;
  rows.value=[];loaded.value=false;
  error.value=e instanceof Error&&e.message?`${e.message}`:'准入拒绝留痕读取失败（读取失败不代表没有拒绝记录）。';
 }finally{
  window.clearTimeout(timer);
  if(id===sequence)busy.value=false;
 }
}
</script>
<template>
 <section class="admission-denials" aria-label="准入拒绝留痕（只读）" :aria-busy="busy">
  <h4>准入拒绝留痕</h4>
  <p>质量回归准入被拒绝时写入 Runtime 权威审计（含尚未创建回归行的启动前置拒绝）；本区块只读展示，不写、不缓存、不代审批。</p>
  <p>当前对象 {{target}} · 仅当前身份与该 Agent 范围的最新 20 条。</p>
  <label>当前用户令牌<input v-model="tokenInput" type="password" autocomplete="off" :disabled="busy||blocked" /></label>
  <p class="muted">令牌发送即清空，不写入本地存储。</p>
  <button :disabled="busy||blocked||!allowed||!tokenInput.trim()" @click="read">只读读取准入拒绝留痕</button>
  <QualityAdmissionDenialsView :target="target" :view="view" :rows="rows" :allowed="allowed" />
 </section>
</template>
<style scoped>
.admission-denials{border-top:1px solid #cbd5e1;margin-top:20px;padding-top:18px}
.admission-denials p{overflow-wrap:anywhere}
label{display:block;margin:14px 0}
input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box;margin-top:6px}
button{max-width:100%;overflow-wrap:anywhere;margin:6px 0}
@media(max-width:600px){.admission-denials{min-width:0;padding:12px 0 0}.admission-denials table{min-width:0}button{min-height:44px}}
</style>
