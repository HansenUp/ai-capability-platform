<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {savedOperator,type Operator} from '../console-client';
import {builderFailedRun,type FailedRunNewInput} from '../builder-failed-run';
import type {DraftEvent} from '../draft-debug';
const props=defineProps<{operator:Operator;sessionId:string;agentId:string;version:string;attempt:unknown;events?:DraftEvent[];ledgerReady:boolean;uncertain:boolean;blocked?:boolean}>();
const emit=defineEmits<{'request-new-input':[value:FailedRunNewInput]}>();
const consent=ref(false),identityValid=ref(true),attemptScope=ref('');
const scope=computed(()=>[props.operator.tenant,props.operator.user,props.operator.role,props.sessionId,props.agentId,props.version].join('\u0000'));
function identityCurrent(){const op=savedOperator();identityValid.value=op.tenant===props.operator.tenant&&op.user===props.operator.user&&op.role===props.operator.role;if(!identityValid.value)consent.value=false;return identityValid.value;}
const view=computed(()=>{if(!identityValid.value||attemptScope.value!==scope.value)return null;try{return builderFailedRun(props.attempt,{operator:props.operator,sessionId:props.sessionId,agentId:props.agentId,version:props.version},props.events??[],props.ledgerReady,props.uncertain);}catch{return null;}});
watch(()=>props.attempt,()=>{attemptScope.value=scope.value;identityCurrent();},{immediate:true});
watch(()=>[scope.value,view.value?.attemptId,view.value?.runId,view.value?.snapshotDigest],()=>{consent.value=false;identityCurrent();},{immediate:true});
function prepare(){const original=view.value;if(!original||props.blocked||!original.canPrepareNewInput||!consent.value||!identityCurrent())return;emit('request-new-input',{sessionId:original.sessionId,agentId:original.agentId,version:original.version,attemptId:original.attemptId,runId:original.runId,snapshotDigest:original.snapshotDigest});consent.value=false;}
function identityEvent(){identityCurrent();}
onMounted(()=>{window.addEventListener('storage',identityEvent);window.addEventListener('focus',identityEvent);});onBeforeUnmount(()=>{window.removeEventListener('storage',identityEvent);window.removeEventListener('focus',identityEvent);});
</script>
<template>
 <section v-if="view" class="failed-run-hint" aria-label="原Run失败与新输入恢复"><h4>本次Run失败，尚无可用的最终回答</h4><p role="status">{{view.message}}</p><p v-if="view.hasRecordedOutput">原事件中已有输出片段，但本次Run没有成功完成；片段不作为成功回答或质量通过证据。</p><p>原执行回执和已保存配置继续保留。不会重跑原登记、补造引用，也不会自动进入评测或发布。</p><p v-if="!view.acknowledged">请先核对原Run记录，并在原回执处明确确认收口；这不代表认可回答正确。</p><p v-else-if="!view.canPrepareNewInput">请先只读核对原登记和本人调试账本；结果尚未核实时不能开始新调试。</p><details><summary>核对原Run引用</summary><dl><dt>原Run</dt><dd>{{view.runId}}</dd><dt>原登记</dt><dd>{{view.attemptId}}</dd></dl></details><label><input v-model="consent" type="checkbox" :disabled="blocked||!view.canPrepareNewInput" />保留原失败回执，明确准备新的调试输入</label><button :disabled="blocked||!view.canPrepareNewInput||!consent" @click="prepare">填写新的调试输入（尚不执行）</button></section>
</template>
<style scoped>
.failed-run-hint{border-left:4px solid #bb662c;background:#fff8f0;padding:12px;margin-block:14px;min-width:0}.failed-run-hint h4{margin-top:0}.failed-run-hint p,.failed-run-hint dd{overflow-wrap:anywhere}.failed-run-hint dd{margin-left:0}.failed-run-hint label{display:flex;gap:8px;align-items:flex-start;margin-block:16px}.failed-run-hint button{max-width:100%;white-space:normal}.failed-run-hint summary{cursor:pointer}.failed-run-hint :focus-visible{outline:2px solid #2864dc;outline-offset:3px}
</style>
