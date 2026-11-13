<script setup lang="ts">
import {computed} from 'vue';
import {useRoute} from 'vue-router';
import AgentPreflight from '../components/AgentPreflight.vue';
import {savedOperator} from '../console-client';
import {draftResource,draftRoute} from '../draft-entry-flow';
const route=useRoute(),operator=savedOperator();
const target=computed(()=>draftResource({agent_id:route.query.agent,version:route.query.version}));
const items=computed(()=>target.value?[target.value]:[]);
const builderRoute=computed(()=>draftRoute('/manage/builder',target.value));
const debugRoute=computed(()=>draftRoute('/manage/draft-debug',target.value));
</script>
<template><div class="page-heading"><div><h1>草稿调试准备</h1><p class="muted">读取真实版本配置与策略，确认尚未满足的执行条件。</p></div><router-link class="button" to="/manage/agents">返回 Agent 列表</router-link></div><p v-if="!items.length" class="empty-state" role="status">尚未指定完整Agent与版本。请从列表选择已保存版本后进入；此处不会推测版本或自动执行。</p><p v-else class="muted">当前只读核对 {{items[0]?.agent_id}}@{{items[0]?.version}}；本地结构检查、实际执行与发布评测分别留证。</p><nav v-if="target" aria-label="草稿准备下一步"><router-link v-if="builderRoute" class="button" :to="builderRoute">返回此版本配置</router-link><router-link v-if="debugRoute" class="button" :to="debugRoute">进入草稿调试并核对身份</router-link><p class="muted">链接只定位版本；进入后仍须核对当前身份与保存快照，不自动保存、执行或发布。</p></nav><AgentPreflight :items="items" :operator="operator" /></template>
