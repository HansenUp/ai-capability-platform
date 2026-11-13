<script setup lang="ts">
import { computed, onBeforeUnmount, provide, ref } from "vue";
import { useRoute } from "vue-router";
import { createDemoContext, demoContextKey } from "./demo-context";
import { designDomains } from "./design-navigation";
import WorkspaceLink from "./components/WorkspaceLink.vue";
import DemoToolbar from "./components/DemoToolbar.vue";
const route = useRoute();
const mainContent = ref<HTMLElement|null>(null);
function focusMain(){mainContent.value?.focus();mainContent.value?.scrollIntoView({block:"start"});}
const moduleSearch = ref("");
const moduleMatches = computed(() => moduleSearch.value.trim() ? designDomains.flatMap(d => d.modules.map(m => ({...m,domain:d.id,domainLabel:d.label}))).filter(m => `${m.label} ${m.domainLabel}`.toLowerCase().includes(moduleSearch.value.trim().toLowerCase())).slice(0,12) : []);
function domainPath(to: string, id: string) { return to.includes("domain=") ? to : to + (to.includes("?") ? "&" : "?") + "domain=" + id; }
const domain = computed(() => designDomains.find(d => d.id === (route.query.domain ?? route.meta.domain)) ?? designDomains[0]);
const demo = import.meta.env.DEV && import.meta.env.VITE_ISOLATED_DEMO === "1" ? createDemoContext() : null;
if (demo) { provide(demoContextKey, demo); void demo.load(); }
onBeforeUnmount(() => demo?.dispose());
</script>
<template>
 <div class="design-shell">
  <a class="console-skip-link" href="#console-main" @click.prevent="focusMain">跳到主内容</a>
  <header class="design-header"><router-link class="design-brand" to="/manage/agents">AI 能力平台 <small>V1.2</small></router-link><div class="global-module-search"><input v-model="moduleSearch" aria-label="搜索原型模块" placeholder="搜索模块…" type="search" /><div v-if="moduleSearch.trim()" class="module-search-results"><router-link v-for="m in moduleMatches" :key="m.domain+m.id" :to="domainPath(m.to,m.domain)" @click="moduleSearch=''">{{m.label}} <small>{{m.domainLabel}}</small></router-link><p v-if="!moduleMatches.length">无匹配模块</p></div></div><span class="workspace-name">企业工作空间</span><span class="badge">{{ demo ? '本地合成环境' : 'Console' }}</span></header>
  <nav class="domain-tabs" aria-label="产品域导航"><router-link v-for="d in designDomains" :key="d.id" :to="domainPath(d.modules[0].to,d.id)" :class="{ 'is-active': domain.id === d.id }">{{ d.label }}</router-link></nav>
  <div class="design-layout">
   <aside class="design-sidebar"><p class="sidebar-caption">{{ domain.label }}</p><nav aria-label="域内导航"><WorkspaceLink v-for="m in domain.modules" :key="m.id" :to="domainPath(m.to,domain.id)" :profile="domain.id === 'console' || domain.id === 'node' || domain.id === 'identity' || domain.id === 'observe' ? 'governance' : undefined"><span>{{ m.label }}</span><small v-if="!m.available">待建设</small></WorkspaceLink></nav>
    <details class="support-links"><summary>本地体验与辅助工具</summary><WorkspaceLink to="/manage/overview">平台功能工作台</WorkspaceLink><WorkspaceLink profile="scenarios" to="/manage/scenarios">业务场景工作台</WorkspaceLink><WorkspaceLink profile="analytics" to="/manage/query-workspace">经营查询工作台</WorkspaceLink><WorkspaceLink profile="governance" to="/manage/evaluations">数据集与评测中心</WorkspaceLink><WorkspaceLink to="/manage/advanced-agent">高级配置工具</WorkspaceLink><WorkspaceLink to="/a2a-host">A2A 隔离宿主</WorkspaceLink><WorkspaceLink to="/im-inbox">钉钉单聊入口</WorkspaceLink><WorkspaceLink to="/observe-inbox">观测收件箱</WorkspaceLink></details>
    <p class="sidebar-foot">以 V1.2 原型为设计基线<br>本地开发 · 暂不接入真实业务</p>
   </aside>
   <main id="console-main" ref="mainContent" class="design-main" tabindex="-1"><div class="breadcrumb">企业工作空间 <span>/</span> {{ domain.label }}</div><div v-if="demo" class="demo-settings"><DemoToolbar /></div><router-view :key="demo ? `${route.fullPath}:${demo.epoch.value}` : route.fullPath" /></main>
  </div>
 </div>
</template>
