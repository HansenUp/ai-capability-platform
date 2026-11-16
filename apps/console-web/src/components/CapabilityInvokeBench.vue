<!-- F3 · 调用测试台（/manage/capabilities 工具Tab 内）。
     选已发布能力 → 由 input_schema 生成参数表单（不猜类型、不造默认值）→ 真实通道调用 →
     原始结果 / 脱敏预览切换 + 耗时 + 审计引用。写级必须显式声明 dry_run（能力未声明 supports_dry_run 则不可发起）。
     测试台不是 Run：不创建 Run/RunEvent/ToolOperation；试跑标记由服务端强制附加。 -->
<script setup lang="ts">
import {computed,reactive,ref,watch} from 'vue';
import type {Operator} from '../console-client';
import {fetchInvokeTests,invokeGate,runInvokeTest,schemaFormFields,type F3Read,type InvokeTestOutcome,type InvokeTestRecord} from '../capability-f3';
import {fetchAgentVisibleTools,type AgentVisibleTool,type CatalogRead} from '../gateway-catalog';
import {useDemoTokens} from '../demo-token';

const props=defineProps<{op:Operator;token:string}>();
const caps=ref<CatalogRead<AgentVisibleTool[]>|null>(null);
// 试跑台与目录页一样是**按 Agent 的第一级发现投影**（网关 GET /capabilities 需 subject+agent）。
const discover=reactive({subject:'',agent:''});
const selectedId=ref('');
const argsText=ref('{}');
const dryRun=ref(false);
const userToken=ref('');
useDemoTokens(userToken); // 本地隔离演示：预填演示主体令牌（仍须显式点“发起试跑”）
const outcome=ref<F3Read<InvokeTestOutcome>|null>(null);
const audits=ref<F3Read<InvokeTestRecord[]>|null>(null);
const showRaw=ref(false);
const busy=ref(false);
const issue=ref('');

const rows=computed(()=>caps.value?.kind==='ok'?caps.value.value:[]);
const selected=computed(()=>rows.value.find(c=>c.capability_id===selectedId.value)??null);
const fields=computed(()=>selected.value?schemaFormFields(selected.value.input_schema):[]);
const gate=computed(()=>selected.value?invokeGate(selected.value,dryRun.value):null);
const auditRows=computed(()=>audits.value?.kind==='ok'?audits.value.value:[]);
const message=(read:F3Read<unknown>|CatalogRead<unknown>|null)=>read&&read.kind!=='ok'?read.message:'';

async function loadCaps(){
 const subject=discover.subject.trim(),agent=discover.agent.trim();
 if(!subject||!agent){caps.value=null;issue.value='请先填发现主体（如 human:alice）与目标 Agent；能力条目按该 Agent 的 core 绑定投影。';return;}
 busy.value=true;issue.value='';try{caps.value=await fetchAgentVisibleTools(props.op,props.token,{subject,agent});}finally{busy.value=false;}
}
async function loadAudits(){
 if(!selectedId.value){issue.value='请先选择能力。';return;}
 busy.value=true;try{audits.value=await fetchInvokeTests(selectedId.value,props.op);}finally{busy.value=false;}
}
async function run(){
 if(busy.value||!selected.value)return;
 if(gate.value&&!gate.value.allowed){issue.value=gate.value.reason;return;}
 let args:Record<string,unknown>;
 try{args=JSON.parse(argsText.value||'{}') as Record<string,unknown>;}
 catch{issue.value='参数须为合法 JSON 对象。';return;}
 busy.value=true;issue.value='';outcome.value=null;
 try{
  outcome.value=await runInvokeTest(selectedId.value,args,dryRun.value,props.op,userToken.value);
  audits.value=await fetchInvokeTests(selectedId.value,props.op);
 }finally{busy.value=false;}
}
watch(selectedId,()=>{outcome.value=null;audits.value=null;issue.value='';argsText.value='{}';dryRun.value=false;});
</script>
<template>
  <section class="panel" aria-label="调用测试台">
    <p class="page-kicker">能力工厂 · 试跑</p><h3>调用测试台（真实通道 · 不产生业务写）</h3>
    <p class="muted">选工具 → 按 Schema 生成参数 → 真实调用（网关经真实 HTTP 到已登记 server，PDP 与合规校验全生效）→ 原始/脱敏结果 + 耗时 + 审计。试跑标记由服务端强制附加，前端无法关闭；<b>不是 Run</b>：不创建 Run / RunEvent / ToolOperation。写级工具仅做影响预演（dry_run），必须显式声明。</p>
    <div class="form-grid">
      <label>终端用户令牌（网关以用户身份判定 PDP，仅内存）<input v-model="userToken" type="password" autocomplete="off" maxlength="4096" /></label>
    </div>
    <div class="form-grid">
      <label>发现主体<input v-model="discover.subject" maxlength="128" placeholder="subject，如 human:alice" /></label>
      <label>目标 Agent<input v-model="discover.agent" maxlength="64" placeholder="agent_id" /></label>
    </div>
    <button :disabled="busy" @click="loadCaps">读取该 Agent 可见能力</button>
    <p v-if="message(caps)" role="alert">{{message(caps)}}</p>
    <label v-if="rows.length" class="block">选择能力
      <select v-model="selectedId" :disabled="busy">
        <option value="">— 请选择 —</option>
        <option v-for="c in rows" :key="c.capability_id" :value="c.capability_id">{{c.name}}（{{c.risk_level}}）· {{c.capability_id}}</option>
      </select>
    </label>
    <p v-else-if="caps&&caps.kind==='ok'" class="muted">该 Agent 当前没有可见的 core 能力条目；可能尚未绑定或未发布（不推断全库为空）。</p>

    <div v-if="selected" style="margin-top:10px">
      <p class="muted">{{selected.description}}</p>
      <p class="muted">风险 {{selected.risk_level}} · 分级 {{selected.data_class}} · dry-run {{selected.supports_dry_run?'声明支持':'未声明'}} · 幂等键 {{selected.requires_idempotency_key?'必需':'不要求'}} · 连接器 {{selected.system||'按 system 匹配'}}</p>
      <div v-if="fields.length" class="form-grid">
        <label v-for="f in fields" :key="f.name">{{f.label}}<span v-if="f.required" style="color:#d83931"> *</span>
          <span class="muted" style="font-size:12px">（{{f.type}}）{{f.description?'：'+f.description:''}}</span>
        </label>
      </div>
      <p v-else class="muted">该能力未声明可枚举参数（非 object 或空 properties）：请直接以 JSON 填写参数。</p>
      <label class="block">参数 JSON<textarea v-model="argsText" :disabled="busy" rows="4" maxlength="8000" /></label>
      <label v-if="selected.risk_level!=='read'" class="block"><input v-model="dryRun" type="checkbox" :disabled="busy" /> 声明 dry_run（影响预演；不声明则不可发起）</label>
      <button class="primary" :disabled="busy||!selected" @click="run">发起试跑</button>
      <button :disabled="busy||!selected" @click="loadAudits">读取试跑审计</button>
      <p v-if="issue" role="alert">{{issue}}</p>
      <p v-if="gate&&!gate.allowed" class="muted" role="status">{{gate.reason}}</p>
    </div>

    <p v-if="message(outcome)" role="alert">{{message(outcome)}}</p>
    <div v-else-if="outcome&&outcome.kind==='ok'" class="panel" style="margin-top:10px">
      <h4>试跑结果 · {{outcome.value.ok?'成功':'业务失败'}}（HTTP {{outcome.value.status_code }} · {{outcome.value.duration_ms}} ms）</h4>
      <p class="muted">test invocation 标记：<b>已附加（服务端强制）</b> · 审计 {{outcome.value.audit_id.slice(0,10)}} · 能力 {{outcome.value.capability_id}}</p>
      <p><button :disabled="busy" @click="showRaw=!showRaw">{{showRaw?'查看脱敏预览':'查看原始结果'}}</button></p>
      <pre>{{JSON.stringify(showRaw?outcome.value.output:outcome.value.preview,null,2)}}</pre>
      <p v-if="!showRaw" class="muted">脱敏预览：敏感键掩码、长文本截断、列表取样；原文不入审计。</p>
    </div>

    <div v-if="audits" style="margin-top:12px">
      <h4>试跑审计（{{auditRows.length}}）</h4>
      <p v-if="message(audits)" role="alert">{{message(audits)}}</p>
      <p v-else-if="!auditRows.length" class="muted">尚无试跑记录。</p>
      <div v-else class="table-scroll" tabindex="0"><table><thead><tr><th>审计</th><th>结果</th><th>耗时</th><th>dry_run</th><th>错误码</th><th>操作者</th></tr></thead><tbody>
        <tr v-for="a in auditRows" :key="a.id">
          <td>{{a.id.slice(0,10)}}<small class="block muted">{{a.tool}}</small></td>
          <td><span class="badge" :class="a.ok?'published':'warning'">{{a.ok?'ok':'fail'}} · {{a.status_code}}</span></td>
          <td>{{a.duration_ms}} ms</td>
          <td>{{a.dry_run_declared?'是':'否'}}</td>
          <td>{{a.error_code??'—'}}</td>
          <td>{{a.operator||a.actor||'—'}}</td>
        </tr>
      </tbody></table></div>
    </div>
  </section>
</template>
