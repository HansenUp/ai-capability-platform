<script setup lang="ts">
import {computed} from 'vue';
import {executionEvidence} from '../execution-evidence';
const props=defineProps<{events:{seq:number;type:string;payload:Record<string,unknown>}[]}>();
const view=computed(()=>executionEvidence(props.events));
const states:Record<string,string>={passed:'本轮最终输出验证通过',failed:'本轮输出已拦截',tool_turn:'工具编排轮，尚未验证最终输出',cancelled:'已取消，未验证通过',unknown:'验证来源未知'};
const parts:Record<string,string>={total:'总输入',system:'系统提示词',skills:'Skill正文',tools:'工具Schema',retrieval:'挂载与检索',history:'历史消息',memory:'记忆',framing:'消息封装'};
</script>
<template><section aria-label="执行约束结果"><h4>执行约束结果</h4>
<p v-if="view.configuredConcurrency!==null">创建快照的Agent并发上限：{{view.configuredConcurrency}}。同租户跨版本计数，其他活跃版本可能更严格；本页不推算当前剩余槽位。</p><p v-else>创建时并发配置：无可见记录，不能推断未受其他版本约束。</p>
<ul v-if="view.schemas.length"><li v-for="row in view.schemas" :key="row.seq">#{{row.seq}} · {{states[row.status]}} · Schema摘要 {{row.hash}}</li></ul><p v-else>严格输出验证：尚无可核验结果；普通助手文本不能作为Schema通过证据。</p>
<ul v-if="view.budgets.length"><li v-for="row in view.budgets" :key="row.seq">#{{row.seq}} · {{parts[row.partition]??'未知分区'}}预算拒绝：估算 {{row.used??'未知'}} / 上限 {{row.limit??'未知'}} Token；本轮模型未调用。</li></ul>
<p class="muted">单轮验证与Run终态分别记录；缺失事件保持未知。严格输出先完整验证再交付，不能实时逐Token展示。</p></section></template>
