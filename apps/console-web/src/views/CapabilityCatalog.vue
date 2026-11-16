<!-- 统一能力目录（C1，父裁决2026-11-12）：仅此一条新路由 /manage/capabilities。
     三 Tab（工具 / Skill / 知识库）聚合三类能力权威源；列表用 Agents.vue 表格模式、详情用 Skills.vue 行展开模式；
     MCP 注册做页内卡片；绑定授权（ADMIN）；Skill 录入入口在 /manage/skills，知识库建设入口跳 /manage/knowledge。
     V1.2 差异：原型 gateway.catalog.01-05 的卡片双视图/引用影响面/描述质量评分未实现，见 b1-c1c2-implementation.md。 -->
<script setup lang="ts">
import {computed,reactive,ref,watch} from 'vue';
import CapabilityCatalogTools from '../components/CapabilityCatalogTools.vue';
import CapabilityCatalogSkills from '../components/CapabilityCatalogSkills.vue';
import CapabilityCatalogKnowledge from '../components/CapabilityCatalogKnowledge.vue';
import {useRoute} from 'vue-router';
import {useDemoTokens} from '../demo-token';

const route=useRoute();
const TABS=[{id:'tools',label:'工具（MCP）'},{id:'skills',label:'Skill'},{id:'knowledge',label:'知识库'}] as const;
type TabId=typeof TABS[number]['id'];
const saved=(()=>{try{return JSON.parse(localStorage.getItem('console.operator')??'null');}catch{return null;}})();
const op=reactive<{user:string;role:string;tenant:string}>(saved??{user:'ops',role:'TENANT_ADMIN',tenant:'default'});
const token=ref(''),ragToken=ref('');
useDemoTokens(token,ragToken); // 本地隔离演示：按所选演示主体预填令牌，仍需点各自的读取/登记动作
const tab=ref<TabId>(route.query.tab==='skills'||route.query.tab==='knowledge'?(route.query.tab as TabId):'tools');
watch(op,()=>{try{localStorage.setItem('console.operator',JSON.stringify(op));}catch{}},{flush:'sync'});
const adminHint=computed(()=>['TENANT_ADMIN','PLATFORM_ADMIN'].includes(op.role));
</script>
<template>
  <div class="page-heading"><div><h1>能力目录</h1><p class="muted">统一管理工具（MCP）、Skill 与知识库能力：录入注册、目录浏览、审核状态与 Agent 绑定授权。目录数据全部来自后端权威存储。</p></div></div>
  <details class="identity-settings" open><summary>当前操作者（开发态身份头）：{{op.tenant}} / {{op.user}} / {{op.role}}</summary>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      用户 <input v-model.lazy="op.user" style="width:100px" />
      角色 <select v-model="op.role"><option>USER</option><option>ADMIN</option><option>TENANT_ADMIN</option><option>PLATFORM_ADMIN</option></select>
      租户 <input v-model.lazy="op.tenant" style="width:100px" />
      网关动作用户令牌 <input v-model="token" type="password" autocomplete="off" placeholder="X-AI-User-Token，仅内存" style="width:260px" />
      RAG令牌（知识Tab） <input v-model="ragToken" type="password" autocomplete="off" placeholder="知识库用户访问令牌，仅内存" style="width:220px" />
    </div>
    <p class="muted">令牌只保存在当前页面内存，不写浏览器存储。注册/登记/绑定等管理动作另由服务端校验管理令牌与角色{{ adminHint ? '' : '；当前角色非管理员，绑定/探活等管理动作将被禁用' }}。</p>
  </details>
  <nav class="filter-bar" aria-label="能力类型切换">
    <button v-for="t in TABS" :key="t.id" :class="{'is-selected':tab===t.id}" :aria-current="tab===t.id?'true':undefined" @click="tab=t.id">{{ t.label }}</button>
  </nav>
  <CapabilityCatalogTools v-if="tab==='tools'" :op="op" :token="token" />
  <CapabilityCatalogSkills v-else-if="tab==='skills'" :op="op" :token="token" />
  <CapabilityCatalogKnowledge v-else :op="op" :rag-token="ragToken" />
</template>
