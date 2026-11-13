<!-- F3 · Skill 沙箱试跑（/manage/skills 页内，上传后 → 提交审核前）。
     有 scripts/*.py：真实子进程隔离执行（独立临时目录、最小环境、禁网、超时强杀），stdin→stdout 观测；
     无 scripts：如实 instructional（executable=false），不伪造输出。
     与 S9 状态机分离：不产生评测结论、不改版本状态；每次试跑留 append-only 审计。 -->
<script setup lang="ts">
import {computed,ref} from 'vue';
import type {Operator} from '../console-client';
import {fetchSandboxRuns,runSkillSandbox,type F3Read,type SandboxRunOutcome,type SkillSandboxRecord} from '../capability-f3';

const props=defineProps<{op:Operator}>();
const target=ref({name:'',version:''});
const sample=ref('');
const entrypoint=ref('');
const outcome=ref<F3Read<SandboxRunOutcome>|null>(null);
const audits=ref<F3Read<SkillSandboxRecord[]>|null>(null);
const busy=ref(false);
const issue=ref('');
const auditRows=computed(()=>audits.value?.kind==='ok'?audits.value.value:[]);
const message=(read:F3Read<unknown>|null)=>read&&read.kind!=='ok'?read.message:'';
/** 包内声明样例的展示文本（仅投影，不做判定）。 */
const sampleCasesText=computed(()=>{
 const read=outcome.value;
 if(!read||read.kind!=='ok')return '';
 return read.value.sample_cases.map(c=>{
  const input=typeof c.input==='string'?c.input:(c.input===undefined||c.input===null?'':JSON.stringify(c.input));
  const id=typeof c.id==='string'?c.id:'';
  return id?(input?id+'：'+input:id):input;
 }).filter(Boolean).join('；');
});

async function run(){
 if(busy.value)return;
 const name=target.value.name.trim(),version=target.value.version.trim();
 if(!name||!version){issue.value='请填写 Skill 名称与版本。';return;}
 busy.value=true;issue.value='';outcome.value=null;
 try{
  outcome.value=await runSkillSandbox(name,version,sample.value,entrypoint.value,props.op);
  audits.value=await fetchSandboxRuns(name,version,props.op);
 }finally{busy.value=false;}
}
async function loadAudits(){
 const name=target.value.name.trim(),version=target.value.version.trim();
 if(!name||!version){issue.value='请填写 Skill 名称与版本。';return;}
 busy.value=true;try{audits.value=await fetchSandboxRuns(name,version,props.op);}finally{busy.value=false;}
}
</script>
<template>
  <section class="panel" aria-label="Skill 沙箱试跑">
    <p class="page-kicker">能力工厂 · 沙箱</p><h3>沙箱试跑（上传后、提交审核前）</h3>
    <p class="muted">包内 <code>scripts/*.py</code> 在隔离子进程中真实执行（独立临时目录、最小环境、<b>禁网</b>、超时强杀）：stdin 收样例、stdout 为输出。包内无可执行脚本时如实标注"不可执行"，不伪造输出。<b>与评测状态机分离</b>：试跑不产生评测结论、不改变版本状态，只留 append-only 审计。</p>
    <div class="form-grid">
      <label>Skill 名称<input v-model="target.name" :disabled="busy" maxlength="64" placeholder="如 demo-skill" /></label>
      <label>版本<input v-model="target.version" :disabled="busy" maxlength="32" placeholder="1.0.0" /></label>
      <label>入口脚本（可空：单脚本自动选，多脚本必填）<input v-model="entrypoint" :disabled="busy" maxlength="256" placeholder="scripts/main.py" /></label>
      <label>样例输入（stdin，可选）<input v-model="sample" :disabled="busy" maxlength="8000" /></label>
    </div>
    <button class="primary" :disabled="busy" @click="run">沙箱试跑</button>
    <button :disabled="busy" @click="loadAudits">读取试跑审计</button>
    <p v-if="issue" role="alert">{{issue}}</p>

    <p v-if="message(outcome)" role="alert">{{message(outcome)}}</p>
    <div v-else-if="outcome&&outcome.kind==='ok'" class="panel" style="margin-top:10px">
      <h4>{{outcome.value.executable?'真实执行完成':'不可执行（如实标注）'}} · {{outcome.value.mode}} · {{outcome.value.duration_ms}} ms</h4>
      <p class="muted">审计 {{outcome.value.audit_id.slice(0,10)}} · 退出码 {{outcome.value.exit_code??'—'}}<span v-if="outcome.value.timed_out"> · <b>超时强杀</b></span> · 沙箱级别 {{outcome.value.sandbox_level}} · 禁网 {{outcome.value.network_isolated?'是':'否'}} · 触碰 S9 状态 {{outcome.value.s9_state_touched?'是':'否（分离）'}}</p>
      <pre v-if="outcome.value.executable">{{JSON.stringify(outcome.value.output,null,2)}}</pre>
      <p v-else class="muted">{{String(outcome.value.output.reason??'包内无可执行脚本')}}</p>
      <details v-if="outcome.value.skill_md_excerpt"><summary>SKILL.md 摘要</summary><pre>{{outcome.value.skill_md_excerpt}}</pre></details>
      <p v-if="sampleCasesText" class="muted">包内声明样例：{{sampleCasesText}}</p>
    </div>

    <div v-if="audits" style="margin-top:12px">
      <h4>沙箱审计（{{auditRows.length}}）</h4>
      <p v-if="message(audits)" role="alert">{{message(audits)}}</p>
      <p v-else-if="!auditRows.length" class="muted">尚无试跑记录。</p>
      <div v-else class="table-scroll" tabindex="0"><table><thead><tr><th>审计</th><th>模式</th><th>入口</th><th>退出码</th><th>耗时</th><th>错误码</th><th>操作者</th></tr></thead><tbody>
        <tr v-for="a in auditRows" :key="a.id">
          <td>{{a.id.slice(0,10)}}</td>
          <td>{{a.mode}}</td>
          <td>{{a.entrypoint??'—'}}</td>
          <td>{{a.exit_code??'—'}}<span v-if="a.timed_out" class="badge warning" style="margin-left:4px">超时</span></td>
          <td>{{a.duration_ms}} ms</td>
          <td>{{a.error_code??'—'}}</td>
          <td>{{a.operator||'—'}}</td>
        </tr>
      </tbody></table></div>
    </div>
  </section>
</template>
