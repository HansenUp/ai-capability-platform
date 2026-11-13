<script setup lang="ts">
import {computed} from 'vue';
import {budgetControlState} from '../budget-editor';
const props=defineProps<{label:string;value?:unknown;raw?:string;disabled?:boolean;sliderDisabled?:boolean}>();
const emit=defineEmits<{'change':[value:string]}>();
const state=computed(()=>budgetControlState(props.value,props.raw));
</script>
<template><div class="budget-editor">
 <label class="budget-label">{{label}}<span class="budget-number"><input :aria-label="label" type="text" inputmode="numeric" :disabled="disabled" :value="state.text" @input="emit('change',($event.target as HTMLInputElement).value)"><span>Token</span></span></label>
 <div class="budget-slider"><input type="range" min="1" max="2000000" step="1" :aria-label="label+'滑杆'" :aria-valuetext="state.text+' Token 配置上限'" :disabled="disabled||sliderDisabled||!state.rangeEnabled" :value="state.rangeValue" @input="emit('change',($event.target as HTMLInputElement).value)"><span v-if="state.state==='unconfigured'">未配置 · 本项不限额</span><span v-else-if="state.state==='invalid'">原值待修正</span><span v-else>{{state.text}} Token 上限</span></div>
 <p v-if="state.state==='unconfigured'" class="budget-help">填写正整数后可用滑杆调整；清空数值明确移除此项上限。</p>
 <p v-else-if="state.state==='invalid'" class="budget-help">保留原值，不换算为零；请修正数值或在高级 JSON 中修正结构。</p>
</div></template>
<style scoped>
.budget-editor{min-width:0;padding:12px 0;border-bottom:1px solid var(--color-neutral-100,#edf0ef)}
.budget-label{display:flex;justify-content:space-between;align-items:center;gap:16px;font-weight:600}
.budget-number{display:flex;align-items:center;gap:8px;min-width:0;font-size:12px;font-weight:400}.budget-number input{width:140px;max-width:100%;box-sizing:border-box}
.budget-slider{display:flex;align-items:center;gap:16px;margin-top:10px;min-width:0;font-size:12px;color:var(--color-neutral-700,#57625f)}.budget-slider input{flex:1;min-width:0;width:100%;accent-color:var(--color-accent,#315e57)}.budget-slider span{min-width:140px;text-align:right;overflow-wrap:anywhere}.budget-help{font-size:12px;color:var(--color-neutral-600,#68736e);margin:8px 0 0}
@media(max-width:640px){.budget-label{align-items:flex-start;flex-direction:column;gap:8px}.budget-number{width:100%}.budget-number input{flex:1;width:100%}.budget-slider{align-items:flex-start;flex-direction:column;gap:6px}.budget-slider span{min-width:0;text-align:left}}
</style>
