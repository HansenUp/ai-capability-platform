<!-- F3 · MCP Schema 同步与评审（/manage/capabilities 工具Tab 内）。
     流程：选连接器 → 手动同步（真实拉取 server 工具 Schema）→ pending 不可变快照 + 参数级 diff →
     确认（更新能力定义生效）/ 拒绝（保持旧版）。判定全部在网关（探活/合规/diff/乐观并发 409）；
     本组件只做展示投影与形状校验，转发未接（404/405/501）时如实显示"未接"，不编造 diff。 -->
<script setup lang="ts">
import {computed,ref} from 'vue';
import type {Operator} from '../console-client';
import {diffSummary,fetchSchemaSyncs,reviewSchemaSync,startSchemaSync,type F3Read,type SchemaSyncRecord} from '../capability-f3';

const props=defineProps<{op:Operator}>();
const name=ref('');
const history=ref<F3Read<SchemaSyncRecord[]>|null>(null);
const synced=ref<F3Read<SchemaSyncRecord>|null>(null);
const reviewed=ref<F3Read<{sync:SchemaSyncRecord;updated_capability_ids:string[]}>|null>(null);
const note=ref('');
const busy=ref(false);
const issue=ref('');

const rows=computed(()=>history.value?.kind==='ok'?history.value.value:[]);
const pending=computed(()=>rows.value.filter(r=>r.status==='pending'));
const message=(read:F3Read<unknown>|null)=>read&&read.kind!=='ok'?read.message:'';

async function sync(){
 if(busy.value)return;
 if(!name.value.trim()){issue.value='请先填写连接器名称。';return;}
 busy.value=true;issue.value='';synced.value=null;reviewed.value=null;
 try{
  const target=name.value.trim();
  synced.value=await startSchemaSync(target,props.op);
  history.value=await fetchSchemaSyncs(target,props.op);
 }finally{busy.value=false;}
}
async function load(){
 if(busy.value)return;
 if(!name.value.trim()){issue.value='请先填写连接器名称。';return;}
 busy.value=true;issue.value='';
 try{history.value=await fetchSchemaSyncs(name.value.trim(),props.op);}finally{busy.value=false;}
}
async function review(decision:'confirm'|'reject',target:SchemaSyncRecord){
 if(busy.value)return;
 const verb=decision==='confirm'?'确认（将更新匹配能力的入参定义）':'拒绝（保持旧版）';
 if(!confirm(`${verb}：${target.connector} 快照 ${target.id.slice(0,8)}？`))return;
 busy.value=true;issue.value='';
 try{
  reviewed.value=await reviewSchemaSync(target.connector,decision,target.id,note.value,props.op);
  history.value=await fetchSchemaSyncs(target.connector,props.op);
 }finally{busy.value=false;}
}
</script>
<template>
  <section class="panel" aria-label="MCP Schema 同步与评审">
    <p class="page-kicker">能力工厂 · Schema</p><h3>Schema 同步与评审（漂移防护）</h3>
    <p class="muted">同步 = 网关对 active 版本真实拉取 server 工具 Schema，产生<b>不可变</b>快照与参数级 diff（新增 / 变更 / 删除）。评审确认才更新能力定义；拒绝则保持旧版。存在 pending 快照即为漂移待评审期，期间执行面按旧基线拒绝（不静默用新 Schema）。</p>
    <div class="form-grid">
      <label>连接器名称<input v-model="name" :disabled="busy" maxlength="128" placeholder="如 ticket-bridge" /></label>
      <label>评审备注（可选）<input v-model="note" :disabled="busy" maxlength="512" /></label>
    </div>
    <button class="primary" :disabled="busy" @click="sync">同步 Schema</button>
    <button :disabled="busy" @click="load">读取快照历史</button>
    <p v-if="issue" role="alert">{{issue}}</p>
    <p v-if="message(synced)" role="alert">{{message(synced)}}</p>

    <div v-if="synced&&synced.kind==='ok'" class="panel" style="margin-top:10px">
      <h4>新快照 · {{diffSummary(synced.value.diff)}}</h4>
      <p class="muted">快照 {{synced.value.id.slice(0,10)}} · 连接器 v{{synced.value.connector_version}} · 摘要 {{synced.value.tools_digest.slice(0,12)}} · 状态 <b>{{synced.value.status}}</b><span v-if="synced.value.diff.baseline_empty"> · 首次同步（无历史基线）</span></p>
      <ul v-if="synced.value.diff.added.length"><li><b>新增工具</b>
        <ul><li v-for="t in synced.value.diff.added" :key="'a'+t.name">{{t.name}}（{{Object.keys((t.schema.properties as Record<string,unknown>)??{}).length}} 个参数）</li></ul></li></ul>
      <ul v-if="synced.value.diff.changed.length"><li><b>变更工具（参数级）</b>
        <ul><li v-for="t in synced.value.diff.changed" :key="'c'+t.name"><b>{{t.name}}</b>
          <ul><li v-for="(c,i) in t.changes" :key="i">{{c.param}} · {{c.kind}}<span class="muted"> （{{JSON.stringify(c.old)}} → {{JSON.stringify(c.new)}}）</span></li></ul></li></ul></li></ul>
      <ul v-if="synced.value.diff.removed.length"><li><b>删除工具</b>
        <ul><li v-for="t in synced.value.diff.removed" :key="'r'+t.name">{{t.name}}</li></ul></li></ul>
      <p v-if="!synced.value.diff.added.length&&!synced.value.diff.changed.length&&!synced.value.diff.removed.length" class="muted">与基线无差异（工具与参数逐项一致）。</p>
      <button class="primary" :disabled="busy" @click="review('confirm',synced.value)">确认并生效</button>
      <button :disabled="busy" @click="review('reject',synced.value)">拒绝（保持旧版）</button>
    </div>

    <p v-if="reviewed&&reviewed.kind!=='ok'" role="alert">{{reviewed.message}}</p>
    <p v-else-if="reviewed" role="status">评审完成：{{reviewed.value.sync.status}}<span v-if="reviewed.value.sync.reviewed_by"> · 评审人 {{reviewed.value.sync.reviewed_by}}</span><span v-if="reviewed.value.updated_capability_ids.length"> · 已更新能力 {{reviewed.value.updated_capability_ids.join('、')}}</span><span v-else> · 未更新任何能力定义</span></p>

    <div v-if="history" style="margin-top:12px">
      <h4>快照历史（{{rows.length}}）<span v-if="pending.length" class="badge warning" style="margin-left:8px">漂移待评审 {{pending.length}}</span></h4>
      <p v-if="message(history)" role="alert">{{message(history)}}</p>
      <p v-else-if="!rows.length" class="muted">该连接器尚无同步快照。</p>
      <div v-else class="table-scroll" tabindex="0"><table><thead><tr><th>快照</th><th>状态</th><th>差异</th><th>评审</th><th>操作</th></tr></thead><tbody>
        <tr v-for="r in rows" :key="r.id">
          <td>{{r.id.slice(0,10)}}<small class="block muted">v{{r.connector_version}} · {{r.tools_digest.slice(0,10)}}</small></td>
          <td><span class="badge" :class="r.status==='confirmed'?'published':r.status==='rejected'?'retired':'warning'">{{r.status}}</span></td>
          <td>{{diffSummary(r.diff)}}</td>
          <td>{{r.reviewed_by??'—'}}<small v-if="r.review_note" class="block muted">{{r.review_note}}</small></td>
          <td class="row-actions"><template v-if="r.status==='pending'"><button :disabled="busy" @click="review('confirm',r)">确认</button><button :disabled="busy" @click="review('reject',r)">拒绝</button></template><span v-else class="muted">已评审</span></td>
        </tr>
      </tbody></table></div>
    </div>
  </section>
</template>
