<script setup lang="ts">
import {ref} from "vue";
import BusinessQueryForm from "../components/BusinessQueryForm.vue";
import Chat from "./Chat.vue";
import type {PortalCandidate} from "../../../portal-web/src/query-candidate";
const plan=ref<PortalCandidate|null>(null),selected=ref<PortalCandidate|null>(null);
const title=(candidate:PortalCandidate)=>candidate.agent==='f10-order-amount-compare'?'已完成订单金额双窗对比':candidate.agent==='f10-order-compare'?'订单数量双窗对比':candidate.agent==='f10-order-groups'?'订单指标与分组':candidate.agent==='f4-data-query'?'商品明细查询':'订单数量查询';
</script>
<template>
 <div class="workbench-head"><h2>经营查询工作台</h2><p>使用表单选择业务指标和明确时间范围，核对后由本人登记并执行。当前为合成只读数据。</p><div class="workflow-steps"><span>1 填写查询</span><span>2 确认口径</span><span>3 本人执行</span><span>4 核对结果</span></div></div>
 <BusinessQueryForm @candidate="plan=$event" />
 <section v-if="plan" aria-label="业务查询预览"><h3>{{title(plan)}} · 待确认</h3><ul><li v-for="line in plan.explanation" :key="line">{{line}}</li></ul><details><summary>查看请求参数</summary><pre>{{JSON.stringify(plan.request,null,2)}}</pre></details><button @click="selected=JSON.parse(JSON.stringify(plan))">确认范围并进入业务执行</button></section>
 <section v-if="selected" aria-label="业务查询执行"><h3>{{title(selected)}}</h3><p>本次已确认的范围不会被上方编辑覆盖；原任务未收口时不得重复创建。</p><Chat :key="selected.text" :business-task="{agent:selected.agent,text:selected.text,title:title(selected)}" /></section>
 <p>商品明细使用独立受限视图环境；经营统计使用经营查询环境。请从<router-link to="/manage/overview">平台功能工作台</router-link>进入对应环境。</p>
</template>
