<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import BudgetEditor from './BudgetEditor.vue';
import {budgetObjectCompatible} from '../budget-editor';
import {constraintInteger,constraintSchema,constraintError,existingConstraintError} from '../execution-constraints';
const props=defineProps<{modelValue:Record<string,unknown>;disabled?:boolean}>();
const emit=defineEmits<{ 'update:modelValue':[value:Record<string,unknown>];validity:[valid:boolean] }>();
const error=ref('');
const invalid=ref<Record<string,string>>({});
const rawValues=ref<Record<string,string>>({});
watch(error,value=>emit('validity',!value),{immediate:true});
function checkExisting(){error.value=Object.values(invalid.value)[0]??existingConstraintError(props.modelValue);}
watch(()=>props.modelValue,checkExisting,{immediate:true});
function record(key:string,message:string){invalid.value=constraintError(invalid.value,key,message).errors;checkExisting();}

const parts:Record<string,string>={system:'系统提示词',skills:'Skill正文',tools:'工具完整Schema',retrieval:'挂载与检索',history:'历史消息',memory:'记忆',framing:'消息封装'};
const meter=computed(()=> (props.modelValue.context_metering??{}) as Record<string,unknown>);
const limits=computed(()=> (meter.value.limits??{}) as Record<string,unknown>);
const budgetStructureCompatible=computed(()=>budgetObjectCompatible(props.modelValue.context_metering)&&budgetObjectCompatible(meter.value.limits));
const executionStructureCompatible=computed(()=>budgetObjectCompatible(props.modelValue.execution_limits));
const execution=computed(()=> (props.modelValue.execution_limits??{}) as Record<string,unknown>);
function change(section:string,key:string,value:string,max:number){const field=section+'.'+key;rawValues.value[field]=value;try{const config={...props.modelValue};const obj={...(config[section] as Record<string,unknown>??{})};const n=constraintInteger(value,max);if(section==='partition'){const m={...meter.value};const l={...limits.value};if(n===undefined)delete l[key];else l[key]=n;m.limits=l;config.context_metering=m;}else{if(n===undefined)delete obj[key];else obj[key]=n;if(Object.keys(obj).length)config[section]=obj;else delete config[section];}record(field,'');delete rawValues.value[field];emit('update:modelValue',config);}catch(e){record(field,(e as Error).message);}}
function schema(value:string){rawValues.value.schema=value;try{const config={...props.modelValue};if(!value.trim())delete config.output_schema;else{config.output_schema=constraintSchema(value);}record('schema','');delete rawValues.value.schema;emit('update:modelValue',config);}catch(e){record('schema',(e as Error).message);}}
function complete(value:boolean){emit('update:modelValue',{...props.modelValue,context_metering:{...meter.value,require_complete:value}});}
</script>
<template><section class="panel execution-constraints" aria-label="执行强约束"><h3>执行约束</h3>
<label>Agent并发上限<input aria-label="Agent并发上限" type="number" min="1" max="1000" :disabled="disabled||!executionStructureCompatible" :value="rawValues['execution_limits.max_concurrent_runs']??execution.max_concurrent_runs??''" @input="change('execution_limits','max_concurrent_runs',($event.target as HTMLInputElement).value,1000)"></label>
<p>同租户同Agent跨版本共用额度，留空仍受其他活跃版本上限约束；运行、排队及等待输入或授权均占用，终态释放。超限拒绝，不自动排队。留空沿用既有行为。</p>
<h4>上下文分区预算</h4><p>配置模型调用前的输入上限；每轮实际输入由 Runtime 估算后校验。这里的滑杆与数字均为配置上限，不是实时上下文占用；未知不计为零。</p><p v-if="!budgetStructureCompatible" role="alert">现有上下文预算结构无效，保留高级 JSON 原文；修正对象结构前禁止滑杆和数值修改。</p>
<BudgetEditor label="总输入预算" :value="meter.max_input_tokens" :raw="rawValues['context_metering.max_input_tokens']" :disabled="disabled||!budgetStructureCompatible" :slider-disabled="!!error" @change="change('context_metering','max_input_tokens',$event,2000000)" />
<p class="budget-section-caption">七个分区独立设置上限；分区上限不是预留份额，不要求合计等于总上限。总上限仍独立生效。</p>
<BudgetEditor v-for="(label,key) in parts" :key="key" :label="label+'预算'" :value="limits[key]" :raw="rawValues['partition.'+key]" :disabled="disabled||!budgetStructureCompatible" :slider-disabled="!!error" @change="change('partition',key,$event,2000000)" />
<label><input type="checkbox" :disabled="disabled||!budgetStructureCompatible" :checked="meter.require_complete===true" @change="complete(($event.target as HTMLInputElement).checked)">要求完整可观测输入</label>
<p>任一预算启用时，媒体或原生隐藏输入不可完整计量将拒绝调用。预算不支持LLM压缩及模型调用Hook；分区独立取整。</p>
<h4>严格输出Schema</h4><textarea aria-label="严格输出Schema" rows="8" :disabled="disabled" :value="rawValues.schema??(modelValue.output_schema!==undefined?JSON.stringify(modelValue.output_schema,null,2):'')" placeholder='{"type":"object","properties":{"result":{"type":"string"}},"required":["result"],"additionalProperties":false}' @input="schema(($event.target as HTMLTextAreaElement).value)"></textarea>
<p>填写后最终输出必须是符合Schema的JSON；无效输出失败。留空移除约束。每个节点须显式type；object须additionalProperties:false，array须items。服务端校验安全子集，不支持引用及正则；最大32KiB、深度12、节点256。</p>
<p v-if="error" role="alert">{{error}}</p><p>修改须显式保存草稿；当前面板不会自行发布或执行模型。</p></section></template>

<style scoped>.execution-constraints>label{display:grid;grid-template-columns:minmax(160px,1fr) minmax(120px,2fr);align-items:center;gap:12px;margin:12px 0}.execution-constraints textarea{width:100%;box-sizing:border-box;font-family:monospace}@media(max-width:640px){.execution-constraints>label{grid-template-columns:1fr}.execution-constraints{min-width:0}.execution-constraints input{max-width:100%;box-sizing:border-box}}.budget-section-caption{font-size:12px;color:var(--color-neutral-600,#68736e)}</style>
