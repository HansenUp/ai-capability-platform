<script setup lang="ts">
import type {ToolQualityEvidence,AttachmentQualityEvidence} from '../source-quality';
defineProps<{tools?:ToolQualityEvidence;attachments?:AttachmentQualityEvidence}>();
</script>
<template>
<section v-if="tools" aria-label="只读工具质量来源"><h5>只读工具质量来源</h5><p>已核验 {{tools.call_count}} 次合成只读调用；参数、结果和顺序以摘要绑定，不复制工具正文。回归须重新执行，当前来源不授予发布资格。</p><ol><li v-for="call in tools.calls" :key="call.ordinal">{{call.tool}} · 第 {{call.ordinal}} 次调用<details><summary>查看此调用证据摘要</summary><dl><dt>参数摘要</dt><dd>{{call.input_digest}}</dd><dt>结果摘要</dt><dd>{{call.output_digest}}</dd></dl></details></li></ol><p>政策 {{tools.policy}}</p><details><summary>查看工具schema与政策摘要</summary><p>{{tools.policy_digest}}</p><dl v-for="tool in tools.binding.tools" :key="tool.name"><dt>{{tool.name}} schema</dt><dd>{{tool.schema_digest}}</dd><dt>工具规格</dt><dd>{{tool.spec_digest}}</dd></dl></details></section>
<section v-if="attachments" aria-label="合成TXT附件质量来源"><h5>合成TXT附件质量来源</h5><p>冻结并回放实际TXT正文；每次重新核验原上传登记、来源与当前授权。仅本地合成TXT，无历史拼接，不代表通用文件扫描或DLP。</p><ul><li v-for="item in attachments.items" :key="item.name">{{item.name}} · {{item.bytes}} bytes<details><summary>查看附件内容摘要</summary><p>{{item.sha256}}</p></details></li></ul><details><summary>查看附件登记证据摘要</summary><dl><dt>原来源Run</dt><dd>{{attachments.source_run_id}}</dd><dt>原输入摘要</dt><dd>{{attachments.composed_sha256}}</dd><dt>登记证据摘要</dt><dd>{{attachments.evidence_digest}}</dd></dl></details></section>
</template>
<style scoped>dd,p{overflow-wrap:anywhere}dd{margin-left:0}dt{font-weight:600;margin-top:.4rem}</style>
