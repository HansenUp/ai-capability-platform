<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {savedOperator,type Operator} from '../console-client';
import {builderQualityScopeView,type QualityScopeView,type QualityNewDebugRequest} from '../builder-quality-scope';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;report:unknown;applicability?:unknown;serverSourceBinding?:unknown;serverCanonicalValues?:unknown;blocked?:boolean}>();
const emit=defineEmits<{'request-new-debug':[value:QualityNewDebugRequest]} >();
const view=ref<QualityScopeView|null>(null),error=ref(''),ready=ref(false);let seq=0,adoptedScope='';
const scope=computed(()=>[props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version].join('\u0000'));
function identityCurrent(){const actual=savedOperator();return actual.tenant===props.operator.tenant&&actual.user===props.operator.user&&actual.role===props.operator.role;}
watch(()=>[scope.value,props.report,props.applicability,props.serverSourceBinding,props.serverCanonicalValues],async()=>{const id=++seq,key=scope.value;adoptedScope='';view.value=null;error.value='';ready.value=false;try{if(!identityCurrent())return;const next=await builderQualityScopeView(props.report,props.operator,{agentId:props.agentId,version:props.version},props.applicability,props.serverSourceBinding,props.serverCanonicalValues);if(id!==seq||!identityCurrent())return;view.value=next;adoptedScope=key;}catch{if(id===seq)error.value='当前报告不能与本会话身份及版本对应，请重新读取原报告。';}},{immediate:true,deep:true});
function newDebug(){if(adoptedScope!==scope.value||!view.value||!view.value.canPrepareNewDebug||props.blocked||!ready.value||!identityCurrent())return;emit('request-new-debug',{sessionId:props.sessionId,agentId:props.agentId,version:props.version,originalReportId:view.value.reportId,originalRegressionId:view.value.regressionId});ready.value=false;}
function identityChanged(){if(!identityCurrent()){seq++;view.value=null;error.value='';ready.value=false;}}
onMounted(()=>{window.addEventListener('storage',identityChanged);window.addEventListener('focus',identityChanged);});
onBeforeUnmount(()=>{seq++;view.value=null;window.removeEventListener('storage',identityChanged);window.removeEventListener('focus',identityChanged);});
</script>
<template>
 <section v-if="error||view?.blocked" class="quality-scope-hint" aria-label="本次质量报告适用范围与下一步">
  <p v-if="error" role="alert">{{error}}</p>
  <template v-if="view"><h4>本次报告尚不能用于放量</h4><ul aria-label="质量报告需要处理的事项"><li v-for="message in view.messages" :key="message">{{message}}</li></ul>
   <p>原回答、用例和报告继续保留。准备新调试不会重发原回归，也不会替换本次结果；后续执行、固化和发布都仍需分别确认。</p>
   <ol aria-label="质量未通过后的操作顺序"><li>核对原回答、失败或未知原因与原报告，保留本次结果。</li><li>如需调整，明确准备新调试输入；配置修改仍需另行保存。</li><li>新的调试、固化、冻结和回归分别确认，取得合格新报告后再检查发布。</li></ol><router-link v-for="runId in view.originalRunIds" :key="runId" :to="{path:'/manage/runs',query:{run:runId}}">查看原质量 Run {{runId}}</router-link><details><summary>核对原报告引用</summary><dl><dt>原报告</dt><dd>{{view.reportId}}</dd><dt>原回归</dt><dd>{{view.regressionId}}</dd></dl></details>
   <label class="choice"><input v-model="ready" type="checkbox" :disabled="blocked" />保留本次报告，明确准备一次新的调试</label>
   <button :disabled="blocked||!ready||!view.canPrepareNewDebug" @click="newDebug">准备新的调试（尚不执行）</button>
  </template>
 </section>
</template>
<style scoped>
.quality-scope-hint{padding:14px;margin-block:16px;border:1px solid #d5b46f;border-radius:8px;background:#fffaf0;min-width:0}.quality-scope-hint p,.quality-scope-hint li,.quality-scope-hint dd{overflow-wrap:anywhere}.quality-scope-hint h4{margin-top:0}.quality-scope-hint dl{margin-bottom:8px}.quality-scope-hint dd{margin-left:0}.choice{display:flex;align-items:flex-start;gap:8px;margin-block:16px}.quality-scope-hint a{display:block;max-width:100%;overflow-wrap:anywhere;margin-block:12px}.quality-scope-hint button{max-width:100%;white-space:normal}.quality-scope-hint summary{cursor:pointer}.quality-scope-hint :focus-visible{outline:2px solid #2864dc;outline-offset:3px}
</style>
