<script setup lang="ts">
import {computed,reactive,ref,watch} from "vue";
import {previewPortalQuery,proposePortalQuery,type PortalCandidate} from "../../../portal-web/src/query-candidate";
const props=defineProps<{portal?:boolean;example?:string}>(),emit=defineEmits<{candidate:[value:PortalCandidate|null]}>();
const form=reactive({kind:"count",since:"2026-10-01T00:00:00Z",until:"2026-10-02T00:00:00Z",status:"all",metric:"order_count",group_by:"status",bucket_timezone:"UTC",baseline_since:"2026-10-01T00:00:00Z",baseline_until:"2026-10-02T00:00:00Z",current_since:"2026-10-02T00:00:00Z",current_until:"2026-10-03T00:00:00Z",version:"v1",columns:["item"],filter:"a1",limit:10});
const text=ref(""),version=ref("v1"),error=ref("");
const comparing=computed(()=>form.kind==="compare"||form.kind==="amount_compare");
const dimensions=computed(()=>form.metric==="completed_amount"||form.metric==="completed_average"?[{id:"currency",name:"币种"},{id:"day_currency",name:"日和币种"}]:form.metric==="status_share"?[{id:"status",name:"状态"},{id:"day_status",name:"日和状态"}]:[{id:"status",name:"状态"},{id:"currency",name:"币种"},{id:"status_currency",name:"状态和币种"},{id:"day",name:"日"},{id:"day_status",name:"日和状态"}]);
function clear(){error.value="";emit("candidate",null);}
watch(()=>props.example,value=>{if(value!==undefined)text.value=value;});
watch([text,version],clear,{flush:"sync"});watch(form,clear,{deep:true,flush:"sync"});
watch(()=>form.kind,()=>{if(form.kind==="amount_compare"||form.kind==="groups"&&["completed_amount","completed_average"].includes(form.metric))form.status="completed";else if(form.kind==="groups"&&form.metric==="status_share")form.status="all";},{flush:"sync"});
watch(()=>form.metric,()=>{if(form.metric==="completed_amount"||form.metric==="completed_average"){form.status="completed";form.group_by="currency";}else if(form.metric==="status_share"){form.status="all";form.group_by="status";}else form.group_by="status";},{flush:"sync"});
function build(language=false){clear();try{emit("candidate",language?proposePortalQuery(text.value,version.value):previewPortalQuery(form));}catch(e){error.value=e instanceof Error?e.message:"无法生成候选";}}
const presets=[{name:"订单数量",kind:"count"},{name:"已完成金额",kind:"groups",metric:"completed_amount"},{name:"平均金额",kind:"groups",metric:"completed_average"},{name:"状态占比",kind:"groups",metric:"status_share"},{name:"按日数量",kind:"groups",metric:"order_count",group_by:"day"},{name:"按日状态数量",kind:"groups",metric:"order_count",group_by:"day_status"},{name:"按日状态占比",kind:"groups",metric:"status_share",group_by:"day_status"},{name:"数量双窗对比",kind:"compare"},{name:"金额双窗对比",kind:"amount_compare"},{name:"金额缺失示例",kind:"amount_compare",sample:"missing"},{name:"零基准示例",kind:"amount_compare",sample:"zero"},{name:"商品明细",kind:"detail"}];
function preset(value:typeof presets[number]){
 form.kind=value.kind;if(value.metric)form.metric=value.metric;if(value.group_by)form.group_by=value.group_by;
 if(value.kind==="amount_compare"){
  const [baseline,current]=value.sample==="missing"?[1,2]:value.sample==="zero"?[12,13]:[20,21];
  form.baseline_since=`2026-10-${String(baseline).padStart(2,"0")}T00:00:00Z`;form.baseline_until=`2026-10-${String(baseline+1).padStart(2,"0")}T00:00:00Z`;
  form.current_since=`2026-10-${String(current).padStart(2,"0")}T00:00:00Z`;form.current_until=`2026-10-${String(current+1).padStart(2,"0")}T00:00:00Z`;
 }
 clear();
}
</script>
<template>
 <section aria-label="业务查询表单"><h3>选择查询内容</h3><nav class="workbench-nav" aria-label="常用业务查询"><button v-for="item in presets" :key="item.name" type="button" @click="preset(item)">{{item.name}}</button></nav>
 <form class="business-form" @submit.prevent="build()">
  <label>查询类型<select aria-label="查询类型" v-model="form.kind"><option value="count">订单数量</option><option value="groups">受限分组</option><option value="compare">数量双窗口对比</option><option value="amount_compare">金额双窗口对比</option><option value="detail">商品明细</option></select></label>
  <template v-if="form.kind==='detail'"><label>明细视图版本<input v-model="form.version" maxlength="64" /></label><label>商品等值条件<input v-model="form.filter" maxlength="128" /></label><label>最多返回行数<input v-model.number="form.limit" type="number" min="1" max="100" /></label><fieldset><legend>返回字段</legend><label><input type="checkbox" v-model="form.columns" value="item" />商品</label><label><input type="checkbox" v-model="form.columns" value="secret" />敏感字段（固定遮盖）</label></fieldset></template>
  <template v-else>
   <template v-if="comparing"><label>基准创建起点（含时区）<input v-model="form.baseline_since" /></label><label>基准创建终点（不含，含时区）<input v-model="form.baseline_until" /></label><label>当前创建起点（含时区）<input v-model="form.current_since" /></label><label>当前创建终点（不含，含时区）<input v-model="form.current_until" /></label></template>
   <template v-else><label>创建起点（含时区）<input v-model="form.since" /></label><label>创建终点（不含，含时区）<input v-model="form.until" /></label></template>
   <label>当前状态<select aria-label="当前状态" v-model="form.status" :disabled="form.kind==='amount_compare'||form.kind==='groups'&&form.metric!=='order_count'"><option value="all">全部</option><option value="pending">待完成</option><option value="completed">已完成</option><option value="cancelled">已取消</option></select></label>
   <template v-if="form.kind==='groups'"><label>指标<select aria-label="指标" v-model="form.metric"><option value="order_count">数量</option><option value="completed_amount">已完成金额</option><option value="completed_average">已完成平均金额</option><option value="status_share">状态占比</option></select></label><label>分组<select aria-label="分组" v-model="form.group_by"><option v-for="item in dimensions" :key="item.id" :value="item.id">{{item.name}}</option></select></label><label v-if="form.group_by.startsWith('day')">分桶时区<select aria-label="分桶时区" v-model="form.bucket_timezone"><option>UTC</option><option>UTC+08:00</option></select></label></template>
  </template>
  <div class="form-actions"><button>{{props.portal?'预览门户查询':'预览业务查询'}}</button></div>
 </form><p v-if="comparing">两窗须等长且不重叠，基准在前；不自动推断同比或环比。金额仅已完成订单、分币种比较，缺失或空币种窗口为未知。</p></section>
 <details open><summary>使用明确问法查询</summary><form @submit.prevent="build(true)"><label>查询描述<textarea v-model="text" maxlength="512" /></label><label>商品视图版本<input v-model="version" maxlength="64" /></label><button>{{props.portal?'生成门户查询候选':'生成业务查询候选'}}</button></form><p>只接受已支持的明确句式，额外条件不会被忽略。</p></details>
 <p v-if="error" role="alert">{{error}}</p>
</template>
