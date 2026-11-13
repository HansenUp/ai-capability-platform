<script setup lang="ts">
import type {LocalGenerationEvidence} from '../governed-draft';
defineProps<{value?:LocalGenerationEvidence}>();
</script>
<template><section v-if="value" aria-label="独立本地生成证据"><h5>独立本地生成证据</h5><p>固定模型、完整人设与输入摘要、离线实际新推理；真实Token {{value.input_tokens}} / {{value.output_tokens}}。费用未知。</p><dl><dt>模型摘要</dt><dd>{{value.model_digest}}</dd><dt>完整提示摘要</dt><dd>{{value.prompt_sha256}}</dd><dt>答案摘要</dt><dd>{{value.answer_sha256}}</dd></dl><p>回归仅核验与冻结参考答案一致，不证明参考答案或生成答案事实正确；没有检索时不产生来源引用。</p></section></template>
