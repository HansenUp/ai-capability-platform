<script setup lang="ts">
import {inject,ref} from "vue";
import Workbench from "../../../console-web/src/views/Chat.vue";
import BusinessQueryForm from "../../../console-web/src/components/BusinessQueryForm.vue";
import {getToken} from "../auth";
import {portalTokenKey} from "../runtime-session";
import {portalCapabilities,type PortalCandidate} from "../query-candidate";
const tokenProvider=inject(portalTokenKey,getToken),text=ref("");
const preview=ref<PortalCandidate|null>(null),selected=ref<PortalCandidate|null>(null);
function confirm(){if(preview.value)selected.value=JSON.parse(JSON.stringify(preview.value));}
</script>
<template>
  <router-link to="/">返回可用 Agent</router-link> · <router-link to="/tasks">我的任务</router-link>
  <h2>Portal 受限查询</h2>
  <p>本机合成查询：先预览范围，再应用本人门户身份、登记、显式执行一次和本人ACK。页面可见不代表获得 read_data 权限。正式业务数据与模型未接入。</p>
  <section aria-label="查询口径与权限"><h3>查询口径与权限</h3>
    <p>创建窗口左闭右开、显式时区、最多31经过天；状态为读取时当前状态，非历史快照。按订单ID去重，全源冲突、无效事实或超过100行时结果未知，不用样本推算总量。</p>
    <p>金额仅已完成订单、分币种列示，不等于实收或收入；金额不完整时总额与均值未知。占比分母为同窗口或当日全部有效订单，空分母未知，不补0%。按日只接受UTC或UTC+08:00，不跨日合并。</p>
    <p>双窗口对比要求等长且不重叠、同一完整授权来源；基准为0时比例未知。所有工具由服务端重新核验精确权限；管理员、其他用户或其他租户不隐式放行。</p>
  </section>
  <ul><li v-for="cap in portalCapabilities" :key="cap.id">{{cap.name}}：{{cap.scope}} <button type="button" @click="text=cap.example">填入{{cap.name}}示例</button></li></ul>
  <BusinessQueryForm portal :example="text" @candidate="preview=$event" />
  <section v-if="preview" aria-label="门户查询候选"><h3>待确认的查询范围</h3><p>固定 Agent：{{preview.agent}}</p><pre>{{JSON.stringify(preview.request,null,2)}}</pre><ul><li v-for="line in preview.explanation" :key="line">{{line}}</li></ul><button type="button" @click="confirm">确认范围并打开门户查询工作台</button></section>
  <section v-if="selected" aria-label="门户查询执行">
    <p>本次已确认的原始候选（上方编辑不会覆盖）：</p><pre>{{selected.text}}</pre>
    <p>重载后请重新预览并应用身份，从服务端账本只读恢复；未知结果不自动重发，不绕过未决回执。身份切换清空旧结果，终结后由本人ACK。</p>
    <Workbench :key="selected.text" :portal-agent="selected.agent" :portal-token-provider="tokenProvider"
      :isolated-query-text="selected.agent==='f4-data-query'?selected.text:undefined"
      :isolated-count-text="selected.agent==='f10-order-count'?selected.text:undefined"
      :isolated-groups-text="selected.agent==='f10-order-groups'?selected.text:undefined"
      :isolated-compare-text="selected.agent==='f10-order-compare'?selected.text:undefined"
      :isolated-amount-compare-text="selected.agent==='f10-order-amount-compare'?selected.text:undefined" />
  </section>
</template>
