<script setup lang="ts">
/** 纯展示：准入拒绝留痕的结果区（无状态、无请求、无写操作）。 */
import type {DenialTrailRow,DenialViewState} from '../quality-denials';
defineProps<{target:string;view:DenialViewState;rows:DenialTrailRow[];allowed:boolean}>();
</script>
<template>
  <p v-if="!allowed" class="muted">当前角色需 ADMIN 及以上才能读取。</p>
  <p v-if="view.kind==='failed'" role="alert">{{view.message}}</p>
  <p v-else-if="view.message" :class="{muted:view.kind==='need_token'}">{{view.message}}</p>
  <p v-if="view.kind==='empty'">范围：{{target}}；读取失败时不会显示为本状态。</p>
  <template v-if="view.kind==='items'">
   <div class="release-table-wrap" role="region" tabindex="0" aria-label="准入拒绝留痕表，可横向滚动">
    <table><thead><tr><th>时间</th><th>对象</th><th>原因码</th><th>阶段</th><th>用途</th><th>零副作用</th></tr></thead>
     <tbody><tr v-for="row in rows" :key="row.key"><td>{{row.time}}</td><td>{{row.object}}</td><td>{{row.reason}}</td><td>{{row.stage}}</td><td>{{row.purpose}}</td><td>{{row.zeroSideEffects}}</td></tr></tbody></table>
   </div>
   <p>按时间倒序。未知字段保持未标注，不推断原因或补零。</p>
  </template>
</template>
