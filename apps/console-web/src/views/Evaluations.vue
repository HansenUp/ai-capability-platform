<script setup lang="ts">
import {computed,ref,watch} from "vue";
import {useRoute} from "vue-router";
import QualityWorkbench from "../components/QualityWorkbench.vue";
import SyntheticDatasetRegistry from "../components/SyntheticDatasetRegistry.vue";
import {parseScenarioPack} from "../scenario-pack";
import {catalogRevision,previewSelection} from "../synthetic-selection";
import ticket from "../scenarios/ticket-readonly.json?raw";
import sales from "../scenarios/sales-readonly.json?raw";
import orders from "../scenarios/order-metrics.json?raw";
const route=useRoute();
const catalogs=[ticket,sales,orders].map(parseScenarioPack),scenario=ref(catalogs[0]!.scenario_id),selected=ref<string[]>([]);
const catalog=computed(()=>catalogs.find(row=>row.scenario_id===scenario.value)!);
const proposal=ref<ReturnType<typeof previewSelection>|null>(null),error=ref("");
const names:Record<string,string>={"ticket-summary-readonly":"工单总结","sales-summary-readonly":"销售助理","order-metrics-readonly":"经营分析"};
const caseNames:Record<string,string>={success:"正常结果",failure:"来源失败",empty:"空结果",incomplete:"金额不完整"};
watch(scenario,()=>{selected.value=[];proposal.value=null;error.value="";});watch(selected,()=>{proposal.value=null;error.value="";});
function preview(){try{proposal.value=previewSelection(JSON.stringify({schema_version:1,scenario_id:scenario.value,catalog_revision:catalogRevision,case_ids:selected.value}),catalogs);error.value="";}catch(e){error.value=e instanceof Error?e.message:"请选择有效用例";}}
</script>
<template>
 <div class="workbench-head"><h2>数据集与评测中心</h2><p>从本人正式 Run 显式固化用例，冻结私有数据集并核验候选质量报告；下方保留隔离合成诊断。所有操作均不自动发布 Agent。</p><div class="workflow-steps"><span>1 选择用例</span><span>2 保存并冻结</span><span>3 执行评测</span><span>4 历史与差异</span></div></div>
 <QualityWorkbench :hints="route.query" />
 <h3>隔离合成诊断（不具备发布资格）</h3>
 <section aria-label="评测用例选择"><label>评测业务场景<select aria-label="评测业务场景" v-model="scenario"><option v-for="item in catalogs" :key="item.scenario_id" :value="item.scenario_id">{{names[item.scenario_id]}}</option></select></label>
  <fieldset><legend>选择本次评测用例</legend><label v-for="item in catalog.cases" :key="item.id"><input type="checkbox" v-model="selected" :value="item.id" />{{caseNames[item.id]??item.id}}<small>{{item.expected_text}}</small></label></fieldset>
  <button @click="preview">预览所选评测用例</button><p v-if="error" role="alert">{{error}}</p><p v-if="proposal" role="status">已选择{{proposal.case_ids.length}}条用例，可在下方登记保存。更改选择将清空此预览。</p>
 </section>
 <p>本机已分配数据集管理员可使用 Agent <code>f11-dataset-demo</code>；须在下方加载并显式应用数据集测试身份。普通用户或未分配管理员不能管理数据集。</p>
 <SyntheticDatasetRegistry :proposal="proposal" />
 <router-link to="/manage/agents">返回 Agent 配置、评测闸门与发布</router-link>
</template>
