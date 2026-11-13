<script setup lang="ts">
import {computed} from 'vue';
import type {QualityCompatibility} from '../quality-chain';
import {compatibilityHelp} from '../quality-compatibility-help';
const props=defineProps<{value:QualityCompatibility;agentId:string;version:string;blocked:boolean}>();
const help=computed(()=>compatibilityHelp(props.value,props.agentId,props.version,props.blocked));
</script>
<template>
 <section v-if="help" aria-label="兼容性处理建议">
  <h5>{{help.title}}</h5>
  <ol><li v-for="step in help.steps" :key="step">{{step}}</li></ol>
  <router-link v-if="help.configHref" :to="help.configHref">核对同一 Agent 的工具配置</router-link>
  <router-link v-if="help.debugHref" :to="help.debugHref">调试当前候选并重新固化</router-link>
  <p v-if="blocked">当前操作尚在进行或结果待核对，请先读取原请求回执，再离开此页。</p>
  <p>这里只说明下一步，不会保存配置、重新执行或授予发布资格。</p>
 </section>
</template>
