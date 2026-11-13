<script setup lang="ts">
import {reactive,ref,watch} from "vue";
import Chat from "./Chat.vue";
import {previewOrderAmountCompare,proposeOrderAmountCompare,amountCompareCapability} from "../order-amount-compare-query";
const form=reactive({baseline_since:"2026-10-01T00:00:00Z",baseline_until:"2026-10-02T00:00:00Z",current_since:"2026-10-02T00:00:00Z",current_until:"2026-10-03T00:00:00Z",status:"completed" as const});
const language=ref(""),error=ref(""),selected=ref<string|null>(null),plan=ref<ReturnType<typeof previewOrderAmountCompare>|null>(null);
const clear=()=>{plan.value=null;error.value="";};watch(form,clear,{deep:true,flush:"sync"});watch(language,clear,{flush:"sync"});
function build(natural=false){clear();try{plan.value=natural?proposeOrderAmountCompare(language.value):previewOrderAmountCompare(form);}catch(e){error.value=e instanceof Error?e.message:"无法生成金额对比候选。";}}
</script>
<template>
 <p><router-link to="/manage/queries">受限查询统一入口与能力说明</router-link></p>
 <h2>双窗口已完成订单金额对比</h2>
 <p>合成隔离查询；等长、不重叠的创建窗口，读取时已完成状态。CNY/USD分别比较，空币种窗口或金额缺失时未知，基准零金额的比例未知。页面可见不代表已授权。</p>
 <form @submit.prevent="build()">
  <label>基准创建起点（含时区）<input v-model="form.baseline_since" /></label><label>基准创建终点（不含，含时区）<input v-model="form.baseline_until" /></label>
  <label>当前创建起点（含时区）<input v-model="form.current_since" /></label><label>当前创建终点（不含，含时区）<input v-model="form.current_until" /></label>
  <button>预览金额双窗对比</button>
 </form>
 <p>句式：{{amountCompareCapability.example}}</p><label>金额对比描述<textarea v-model="language" maxlength="512" /></label><button @click="build(true)">生成金额对比候选</button>
 <p v-if="error" role="alert">{{error}}</p>
 <section v-if="plan" aria-label="金额对比候选"><pre>{{JSON.stringify(plan.request,null,2)}}</pre><ol><li v-for="line in plan.explanation" :key="line">{{line}}</li></ol><button @click="selected='!tool analytics.order_amount_compare '+JSON.stringify(plan.request)">确认范围并进入金额对比工作台</button></section>
 <section v-if="selected!==null" aria-label="金额对比执行"><p>本人登记、显式执行一次；结果未知只读恢复，终结回执本人ACK。编辑候选不覆盖已登记请求。</p><Chat :key="selected" :isolated-amount-compare-text="selected" /></section>
</template>
