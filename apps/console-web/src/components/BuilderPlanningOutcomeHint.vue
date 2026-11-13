<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import {savedOperator} from '../console-client';
import {planningOutcomeAction,planningOutcomeHelp,type PlanningOutcomeAction,type PlanningOutcomeScope,type PlanningOutcomeState} from '../builder-planning-outcome-help';
const props=defineProps<{turn:unknown;scope:PlanningOutcomeScope;state:PlanningOutcomeState}>();
const emit=defineEmits<{'read-original':[value:PlanningOutcomeAction];'prepare-new-input':[value:PlanningOutcomeAction]}>();
const consent=ref(false),identityValid=ref(false);
const scopeKey=computed(()=>JSON.stringify(props.scope));
function currentIdentity(){const op=savedOperator(),expected=props.scope.operator;identityValid.value=op.tenant===expected.tenant&&op.user===expected.user&&op.role===expected.role;if(!identityValid.value)consent.value=false;return identityValid.value;}
const view=computed(()=>{if(!identityValid.value)return null;try{return planningOutcomeHelp(props.turn,props.scope,props.state);}catch{return null;}});
watch(()=>[scopeKey.value,props.turn,props.state],()=>{consent.value=false;currentIdentity();},{immediate:true,deep:true});
function act(kind:PlanningOutcomeAction['action']){if(!currentIdentity()||!view.value||kind==='prepare-new-input'&&!consent.value)return;const payload=planningOutcomeAction(view.value,kind);if(!payload)return;if(kind==='read-original')emit('read-original',payload);else emit('prepare-new-input',payload);consent.value=false;}
onMounted(()=>{window.addEventListener('storage',currentIdentity);window.addEventListener('focus',currentIdentity);});
onBeforeUnmount(()=>{window.removeEventListener('storage',currentIdentity);window.removeEventListener('focus',currentIdentity);});
</script>
<template>
 <section v-if="view" aria-label="原规划结果与显式下一步">
  <h4>{{view.title}}</h4><p role="status">{{view.message}}</p>
  <button :disabled="!view.canRead" @click="act('read-original')">只读核对这个原规划请求</button>
  <p v-if="view.lockReason">{{view.lockReason}}</p>
  <template v-if="view.canPrepare">
   <label><input v-model="consent" type="checkbox" />保留原记录，仅准备一条新需求，不发送请求</label>
   <button :disabled="!consent" @click="act('prepare-new-input')">转到新需求输入</button>
  </template>
  <p>任何新规划、草稿保存、调试或发布仍需你另行明确操作；此处不会执行这些动作。</p>
 </section>
</template>
