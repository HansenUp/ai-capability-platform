<!-- 统一能力目录 · SkillTab：只读聚合 S9 商店既有 Console 转发（GET /skills?status=，真实权威源），
     行展开显示扫描/评测摘要；录入（multipart 上传）与审核/审批/吊销动作在 /manage/skills 既有页完成（父裁决：不另建状态机）。 -->
<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import type {Operator} from '../console-client';
import {consoleRequest} from '../console-client';

interface Finding { rule?: string; rule_id?: string; severity?: string; path?: string; file?: string; line?: number; message?: string }
interface SkillRow { name: string; version: string; status: string; manifest_sha256?: string | null; scan_report?: { passed?: boolean; rules_version?: string; findings?: Finding[] } | null;
 /** Console 转发 GET /skills 的实际行形状：扫描摘要压平为 scan（只给 findings_count，不返回逐条发现）。 */
 scan?: { passed?: boolean; rules_version?: string; findings_count?: number } | null;
 eval?: { run_ref?: string | null; pass_rate?: number | null; items?: unknown[] } | null; submitted_by?: string | null; reviewed_by?: string | null }

const props=defineProps<{op:Operator;token:string}>();
const status=ref(''),list=ref<SkillRow[]|null>(null),busy=ref(false),error=ref(''),open=ref<string|null>(null);
const STATUSES=['','submitted','scanned','scan_failed','evaluated','eval_failed','approved','listed','deprecated','revoked'];
function invalidate(){list.value=null;error.value='';open.value=null;}
watch(()=>[props.op.user,props.op.role,props.op.tenant],invalidate);
const listed=ref(false);
const key=(s:SkillRow)=>`${s.name}@${s.version}`;
const pct=(r?:number|null)=>r===null||r===undefined?'—':`${Math.round(r*1000)/10}%`;
const findings=(s:SkillRow)=>s.scan_report?.findings??[];
// Console 转发 GET /skills 的行把扫描摘要压平为 scan（只有 findings_count，无逐条发现）。
const scanPassed=(s:SkillRow)=>s.scan_report?s.scan_report.passed:s.scan?.passed;
const scanRules=(s:SkillRow)=>s.scan_report?.rules_version??s.scan?.rules_version;
const findingCount=(s:SkillRow)=>s.scan_report?.findings?.length??s.scan?.findings_count??0;
async function load(){
 if(busy.value)return;
 busy.value=true;error.value='';list.value=null;open.value=null;
 try{
  const query=status.value?`?status=${encodeURIComponent(status.value)}`:'';
  const value=await consoleRequest<unknown>(props.op,'/skills'+query,'GET');
  // 权威回复是 {items:[…]} 信封（Console 转发网关 GET /skills）；旧实现只接受裸数组，目录因此恒判空。
  const envelope=value as {items?:unknown}|null;
  const rows=Array.isArray(value)?value:(envelope&&Array.isArray(envelope.items)?envelope.items:[]);
  list.value=rows.map(row=>{
   const r=row as SkillRow;
   if(!r||typeof r.name!=='string'||typeof r.version!=='string'||typeof r.status!=='string')throw new Error('Skill目录行格式无效，未采用。');
   return r;
  });
  listed.value=true;
 }catch(e){if(list.value===null)error.value=e instanceof Error?String(e):'Skill目录读取失败；未推断为空目录，未自动重试。';}
 finally{busy.value=false;}
}
</script>
<template>
  <p class="muted">Skill 目录行来自网关 skill_versions 权威存储（经既有 Console 转发 GET /skills）。上传录入与评测/审批/吊销沿用 S9 审核页既有状态机，本页不另建审核流。</p>
  <div class="filter-bar">
    <select v-model="status" :disabled="busy" aria-label="状态筛选" @change="load"><option v-for="s in STATUSES" :key="s" :value="s">{{ s || '全部状态' }}</option></select>
    <button :disabled="busy" @click="load">读取 Skill 目录</button>
    <router-link class="button" to="/manage/skills">前往 Skill 审核与录入页</router-link>
  </div>
  <p v-if="error" role="alert">{{ error }}</p>
  <p v-if="busy" role="status">正在读取 Skill 目录…</p>
  <div v-if="list&&list.length" class="table-scroll" tabindex="0"><table><thead><tr><th>Skill</th><th>状态</th><th>扫描</th><th>评测</th><th>提交人</th><th>操作</th></tr></thead><tbody>
    <template v-for="s in list" :key="key(s)">
      <tr>
        <td>{{ s.name }}@{{ s.version }}<div v-if="s.manifest_sha256" style="font-size:11px;color:#8f959e">{{ s.manifest_sha256.slice(0,12) }}</div></td>
        <td><b :style="{ color: ['scan_failed','eval_failed','revoked'].includes(s.status) ? '#d83931' : s.status === 'listed' ? '#2ea121' : '#1f2329' }">{{ s.status }}</b></td>
        <td><template v-if="s.scan_report||s.scan">{{ scanPassed(s) ? '通过' : '未通过' }} · {{ findingCount(s) }} 项<span v-if="scanRules(s)" style="font-size:11px;color:#8f959e"> · {{ scanRules(s) }}</span></template><template v-else>—</template></td>
        <td><template v-if="s.eval">{{ pct(s.eval.pass_rate) }}<span v-if="s.eval.items"> · {{ s.eval.items.length }} 条</span></template><template v-else>—</template></td>
        <td>{{ s.submitted_by ?? '—' }}</td>
        <td><button :disabled="busy" @click="open = open === key(s) ? null : key(s)">{{ open === key(s) ? '收起' : '详情' }}</button></td>
      </tr>
      <tr v-if="open === key(s)"><td colspan="6" style="background:#f7f8fa">
        <div v-if="findings(s).length"><b>扫描发现</b><ul style="margin:4px 0"><li v-for="(f,i) in findings(s)" :key="i">[{{ f.severity ?? '?' }}] {{ f.rule ?? f.rule_id }} · {{ f.path ?? f.file ?? '' }}<span v-if="f.line">:{{ f.line }}</span> — {{ f.message }}</li></ul></div>
        <div v-if="s.eval"><b>评测</b> run_ref：{{ s.eval.run_ref ?? '—' }}，通过率 {{ pct(s.eval.pass_rate) }}</div>
        <p class="muted">审批/吊销/评测提交请前往 Skill 审核页（S9 状态机与禁自批在网关判定）。</p>
      </td></tr>
    </template>
  </tbody></table></div>
  <p v-else-if="list&&!list.length" class="muted">当前筛选下没有 Skill 版本；不能推断商店为空（列表按状态过滤且为有界读取）。</p>
  <p v-else class="muted">尚未读取。</p>
</template>
