<script setup lang="ts">
import {computed} from 'vue';
interface Snapshot {agent_id:string;version:string;status:string;model_alias:string;harness:string|null;system_prompt:string;config:Record<string,unknown>;canary:{percent:number;allowlist:string[]}}
const props=defineProps<{snapshot:Snapshot|null;title:string}>();
const status=computed(()=>({draft:'草稿 · 尚未生效',published:'已发布快照',retired:'已退役快照'}[props.snapshot?.status??'']??'状态未知'));
const tools=computed(()=>Array.isArray(props.snapshot?.config.tools)?props.snapshot!.config.tools.length:null);
const mounts=computed(()=>Array.isArray(props.snapshot?.config.resource_mounts)?props.snapshot!.config.resource_mounts.length:null);
</script>
<template>
 <article class="snapshot-card" :aria-label="title">
  <header><h4>{{title}}</h4><span v-if="snapshot" class="badge" :class="snapshot.status">{{status}}</span></header>
  <template v-if="snapshot"><p class="version-id">{{snapshot.agent_id}} <strong>v{{snapshot.version}}</strong></p><dl><dt>模型别名</dt><dd>{{snapshot.model_alias}}</dd><dt>Harness</dt><dd>{{snapshot.harness||'节点默认'}}</dd><dt>声明工具</dt><dd>{{tools===null?'未显式配置':tools+' 项'}}</dd><dt>挂载资源</dt><dd>{{mounts===null?'未显式配置':mounts+' 项'}}</dd><dt>灰度比例</dt><dd>{{snapshot.canary.percent}}%</dd></dl><p v-if="snapshot.status==='draft'" class="snapshot-note">保存草稿不会改变当前发布快照。</p><p v-else class="snapshot-note">已发布配置不可直接覆盖；修改需新建草稿版本。</p><details><summary>查看此版本提示词与完整配置</summary><p>仅显示当前授权读取的快照；不执行或修改。</p><pre>{{snapshot.system_prompt||'未设置提示词'}}</pre><pre>{{JSON.stringify(snapshot.config,null,2)}}</pre></details></template>
  <p v-else class="snapshot-empty">尚未选择{{title}}。请先从上方已授权版本中选择；没有版本不代表存在默认快照。</p>
 </article>
</template>
<style scoped>
.snapshot-card{min-width:0;border:1px solid var(--border,#dce0de);border-radius:7px;padding:18px;background:#fff}.snapshot-card header{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.snapshot-card h4{margin:0;font-size:14px}.version-id{font-size:13px;overflow-wrap:anywhere}.version-id strong{margin-left:6px}.snapshot-card dl{display:grid;grid-template-columns:90px minmax(0,1fr);gap:9px;font-size:12px}.snapshot-card dt{color:#68786b}.snapshot-card dd{margin:0;overflow-wrap:anywhere}.snapshot-note,.snapshot-empty{font-size:12px;color:#65766a}.snapshot-card pre{max-height:250px;overflow:auto;overflow-wrap:anywhere;white-space:pre-wrap;font-size:11px}.snapshot-card summary{cursor:pointer;color:var(--accent,#315e58);font-size:12px}
</style>
