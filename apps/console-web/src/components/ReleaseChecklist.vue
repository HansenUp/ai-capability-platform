<script setup lang="ts">
import type {ReleaseCheck} from '../release-checklist';
defineProps<{items:ReleaseCheck[];digest?:string}>();
</script>
<template><div class="release-checklist"><p>检查结果分层记录；没有全项绿色汇总，任何本地子集结果都不直接授予发布资格。</p><p v-if="digest" class="snapshot-digest">本次结构快照 {{digest}}</p><div class="checklist-scroll" tabindex="0" role="region" aria-label="发布检查清单，可横向滚动"><table><thead><tr><th>检查项</th><th>当前证据</th><th>范围与下一步</th></tr></thead><tbody><tr v-for="item in items" :key="item.id" :data-check="item.id"><th scope="row">{{item.label}}</th><td><span class="check-state" :data-state="item.state">{{item.status}}</span></td><td>{{item.detail}}</td></tr></tbody></table></div></div></template>
<style scoped>
.release-checklist{min-width:0}.snapshot-digest{overflow-wrap:anywhere;font-size:12px}.checklist-scroll{max-width:100%;overflow-x:auto}.checklist-scroll:focus-visible{outline:2px solid var(--color-accent,#315e57);outline-offset:3px}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}th,td{padding:12px;border-bottom:1px solid var(--color-neutral-200,#e3e7e5);vertical-align:top;overflow-wrap:anywhere}th{min-width:120px}td:nth-child(2){min-width:140px}.check-state{display:inline-block;padding:4px 8px;background:var(--color-neutral-100,#f1f4f3);border-radius:6px}.check-state[data-state=blocked]{color:#8a2323;background:#fff0f0}.check-state[data-state=subset]{color:#24594d;background:#edf5f2}@media(max-width:640px){table{font-size:12px}th,td{padding:8px}td:last-child{min-width:200px}}
</style>
