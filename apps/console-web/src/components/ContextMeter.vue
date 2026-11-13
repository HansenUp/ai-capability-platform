<script setup lang="ts">
import {computed} from 'vue';
import {contextVisualView,contextStatusLabels} from '../context-visual';
const props=defineProps<{value:unknown;budget?:unknown;incomplete?:boolean}>();
const view=computed(()=>contextVisualView(props.value,props.budget));
</script>
<template>
<section class="panel context-meter" aria-label="实际模型输入上下文">
 <h4>上下文占用</h4>
 <p v-if="incomplete" role="status">事件读取不完整，以下计量仅对应已读请求，不能推断最新轮次。</p>
 <template v-if="view">
  <p v-if="view.budgetState==='invalid'" role="status">请求预算记录不兼容，未使用其中上限；未见可信限额不代表无限。</p>
  <div class="context-summary"><p>准备送入模型的完整逻辑请求：<strong>{{contextStatusLabels[view.meter.total.status]}} · {{view.meter.total.tokens??'未知'}} Token</strong></p><p>总输入上限：<strong>{{view.configured?.max_input_tokens??'未见配置'}}</strong></p></div>
  <p class="muted">依据当前实际提示词、工具Schema和消息内容；估算不等同模型端实测。原生隐藏上下文或媒体无法完整计量时保持未知。</p>
  <p v-if="view.meter.scope==='synthetic-mock-adapter-input'">当前是合成Mock适配器输入，不是付费模型用量。</p>
  <p v-if="view.meter.scope==='platform-visible-input-only'">仅平台可见输入；原生内部上下文未完整观测。</p>
  <figure class="context-chart" aria-label="已读取请求分区对照">
   <figcaption>分区输入对照 · 共同比较标尺 {{view.largest??'未知'}} Token</figcaption>
   <p class="muted">每条独立比较本次已知分区大小，不代表总量百分比或预算分配。未知分区不绘制数值条。</p>
   <ol>
    <li v-for="part in view.rows" :key="part.key">
     <div class="partition-heading"><strong>{{part.label}}</strong><span>{{part.tokens??'未知'}} Token · {{contextStatusLabels[part.status]}}</span></div>
     <div v-if="part.barPercent!==null" class="partition-track" aria-hidden="true"><div class="partition-fill" :class="{exceeded:part.overLimit}" :style="{width:part.barPercent+'%'}"></div></div>
     <p v-else class="partition-unknown">未知 · 不补零</p>
     <p class="partition-limit">独立上限 {{part.limit??'未见配置'}}<strong v-if="part.overLimit"> · 已读值超过该次上限</strong></p>
    </li>
   </ol>
  </figure>
  <details><summary>查看分区来源与精确数值</summary><div class="context-table" tabindex="0" role="region" aria-label="上下文分区来源表，可横向滚动"><table><caption>当前已读取请求的分区来源，不是完整Run累计用量</caption><thead><tr><th>分区</th><th>Token</th><th>来源状态</th><th>来源</th><th>分区上限</th></tr></thead><tbody><tr v-for="part in view.rows" :key="part.key"><th scope="row">{{part.label}}</th><td>{{part.tokens??'未知'}}</td><td>{{contextStatusLabels[part.status]}}</td><td class="context-source">{{part.source}}</td><td>{{part.limit??'未见配置'}}</td></tr></tbody></table></div></details>
  <p v-if="view.configured">本请求总输入上限：{{view.configured.max_input_tokens??'未配置'}}；要求完整可观测：{{view.configured.require_complete?'是':'否'}}。任一限额配置都会拒绝不可完整计量的输入；是否允许执行以调用前服务端检查为准，不能推断下一轮仍有额度。</p>
  <p class="muted">分区独立向上取整，分区之和可能与总量略有差异。各分区上限独立执行，不构成100%分配。</p>
  <p v-if="!view.meter.complete">完整输入不可观测；严格预算会阻止执行。{{view.meter.unknown_reasons.join('、')}}</p>
 </template>
 <p v-else>暂无可信上下文计量。旧事件、未读取或不兼容来源保持未知。</p>
</section>
</template>
<style scoped>
.context-meter{min-width:0;overflow-wrap:anywhere}.context-summary{display:flex;flex-wrap:wrap;gap:12px 32px;align-items:baseline}.context-summary p{margin:8px 0}.context-chart{margin:16px 0;padding:16px;border:1px solid var(--color-neutral-200,#dce3e0);border-radius:8px;min-width:0}.context-chart figcaption{font-weight:600}.context-chart ol{list-style:none;padding:0;margin:16px 0 0;display:grid;grid-template-columns:1fr 1fr;gap:16px 28px}.context-chart li{min-width:0}.partition-heading{display:flex;justify-content:space-between;gap:12px;font-size:13px;flex-wrap:wrap}.partition-heading span{font-variant-numeric:tabular-nums}.partition-track{height:10px;background:var(--color-neutral-100,#eef2f0);border-radius:5px;margin-top:8px;overflow:hidden}.partition-fill{height:100%;background:var(--color-accent,#315e57);border-radius:5px}.partition-fill.exceeded{background:var(--color-warning,#9b5f20)}.partition-limit,.partition-unknown{font-size:12px;margin:6px 0 0;color:var(--color-neutral-700,#57625f)}.partition-limit strong{color:var(--color-warning,#9b5f20)}.context-table{max-width:100%;overflow-x:auto;margin-top:12px}.context-table table{width:100%;min-width:560px;border-collapse:collapse}.context-table td,.context-table th{text-align:left;vertical-align:top;padding:10px;white-space:normal}.context-source{max-width:240px;overflow-wrap:anywhere}.context-table caption{text-align:left;font-size:12px;margin-bottom:8px}.context-table:focus-visible{outline:2px solid var(--color-accent,#315e57);outline-offset:2px}
@media(max-width:640px){.context-chart{padding:12px}.context-chart ol{grid-template-columns:1fr}.partition-heading{flex-direction:column;gap:4px}.context-summary{display:block}}
</style>
