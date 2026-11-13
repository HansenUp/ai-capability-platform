<script setup lang="ts">
import {computed} from 'vue';
import {useRoute} from 'vue-router';
import {designDomains} from '../design-navigation';
const route=useRoute();
const domain=computed(()=>designDomains.find(d=>d.id===route.query.domain));
const module=computed(()=>domain.value?.modules.find(m=>m.id===route.query.module) ?? domain.value?.modules[0]);
</script>
<template><h1>{{ module?.label }}</h1><p class="muted">原型要求已纳入实施清单，当前模块尚无完整产品页面。</p><section class="panel"><h2>待实现与验收范围</h2><ol><li v-for="s in module?.screens" :key="s">{{s}}</li></ol><p>此页为建设范围说明，不代表上述能力已经实现。后续按 docs/design 的验收清单推进。</p></section></template>
