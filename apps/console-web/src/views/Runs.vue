<script setup lang="ts">
import RagSources from "../components/RagSources.vue";
import {ragEvidence} from "../rag-agent-flow";
import {runQualityHandoff} from "../run-quality-handoff";
import { computed, inject, onBeforeUnmount, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import RunOutcome from "../components/RunOutcome.vue";
import ContextMeter from "../components/ContextMeter.vue";
import { eventStage, runHint } from "../run-outcome";
import { demoContextKey } from "../demo-context";
import {inspectorView,eventIdempotency,elapsedLabel,runStateNodes,stateTopology,type Inspector} from "../run-inspector";
import { canCloseRestoreWait, canCloseScheduleWait, matchesScheduleScope, type ScheduleWait } from "../run-readback";
import { doneTrace, mergeEvents, traceLink, type RunEvent } from "../run-debug";
import {listRuns,pageStatistics,rowTokens,type ListedRun} from "../run-list-statistics";
type Run=ListedRun;
const route = useRoute();
const linkedRun = computed(() => runHint(route?.query.run));
const mode = ref("token");
const token = ref("");
const subject = ref("human:ops");
const tenant = ref("default");
const agent = ref("");
const stateFilter=ref(""),ownerFilter=ref("");
const diagnostic=ref<Inspector|null>(null),restorePending=ref<number|null>(null),restoreUnknown=ref(false);
const restoreWait=ref<{run_id:string}|null>(null);
const restoreWaitVisible=ref(false),scheduleWaitVisible=ref(false);
const scheduleWait=ref<ScheduleWait|null>(null),scheduleReadback=ref<Schedule|null>(null);
const listState=ref<'unread'|'loading'|'ready'|'failed'>('unread'),scheduleState=ref<'unread'|'ready'>('unread');
const error=ref('');
const scheduleForm=reactive({agent_id:"",agent_version:"1",text:"",due_at:"",auto:false});
interface Schedule {schedule_id:string;agent_id:string;agent_version:string;due_at:string;status:string;revision:number;fingerprint:string;acknowledged:boolean;run_id:string|null;automatic_execution:boolean;auto_requested:boolean;requires_owner_reauthorize:boolean;scheduler_running:boolean;auto_failure:string|null}
const schedules=ref<Schedule[]>([]),schedulePending=ref<Schedule|null>(null),scheduleRegistration=ref<{id:string;body:unknown}|null>(null),scheduleUnknown=ref(false);
const runId = ref("");
const rows = ref<Run[]>([]);
const statistics=computed(()=>pageStatistics(rows.value));
const cursor = ref<string | null>(null);
const selected = ref<Run | null>(null);
const events = ref<RunEvent[]>([]);
const trace = ref("");
const message = ref("");
const busy = ref(false);
const applied = ref(false);
const credentials = reactive<Record<string, string>>({});
const development = import.meta.env.DEV;
const demo = inject(demoContextKey, null);
function applyDemo() {
  if (!demo || busy.value) return;
  mode.value = "token"; token.value = demo.token(); apply();
  if (applied.value) { runId.value = demo.run.value; agent.value = demo.agent.value; }
}
const traceUrl = computed(() => traceLink(import.meta.env.VITE_LANGFUSE_HOST ?? "http://localhost:3000", import.meta.env.VITE_LANGFUSE_PROJECT_ID ?? "", trace.value));
const toolNames = computed(() => new Map(events.value.filter(event => event.type === "tool.requested").map(event => [event.payload.call_id, event.payload.tool])));
let controller: AbortController | null = null;
let loadedAgent = "";
let generation = 0;
function assertCurrent(current: number) {
  if (current !== generation) throw new DOMException("读取上下文已改变", "AbortError");
}
const qualityReadScope=ref(false);let qualityReadEpoch=0;
function invalidateQualityHandoff(){qualityReadScope.value=false;qualityReadEpoch++;}
const ragSources=computed(()=>ragEvidence(events.value,qualityReadScope.value&&applied.value&&!busy.value));
const qualityHandoff=computed(()=>runQualityHandoff(selected.value,events.value,qualityReadScope.value&&applied.value&&!busy.value&&!restoreUnknown.value&&!scheduleUnknown.value,runId.value.trim()));
watch(()=>route?.fullPath,invalidateQualityHandoff,{flush:"sync"});
watch([mode,token,subject,tenant,runId,agent,stateFilter,ownerFilter],invalidateQualityHandoff,{flush:"sync"});
function clearReadData(){invalidateQualityHandoff();restoreWaitVisible.value=false;scheduleWaitVisible.value=false;diagnostic.value=null;restorePending.value=null;schedules.value=[];schedulePending.value=null;scheduleReadback.value=null;scheduleState.value='unread';rows.value=[];cursor.value=null;selected.value=null;events.value=[];trace.value='';listState.value='unread';}
function clear(){clearReadData();scheduleRegistration.value=null;error.value='';}
watch([mode,token,subject,tenant],()=>{
  if(!applied.value)return;
  generation+=1;controller?.abort();controller=null;busy.value=false;
  applied.value=false;
  for(const key of Object.keys(credentials))delete credentials[key];
  clear();
  runId.value='';Object.assign(scheduleForm,{agent_id:'',agent_version:'1',text:'',due_at:'',auto:false});
  message.value='读取身份输入已变化，旧授权与轨迹已清空；请重新应用身份。未确认写操作仍须核对原对象，不会自动重发。';
},{flush:'sync'});
watch(runId,()=>{
  if(selected.value?.run_id===runId.value.trim())return;
  selected.value=null;events.value=[];trace.value='';diagnostic.value=null;restorePending.value=null;
},{flush:'sync'});
watch([agent,stateFilter,ownerFilter],()=>{diagnostic.value=null;rows.value=[];cursor.value=null;listState.value='unread';});
function closeRestoreWait(){if(restoreWaitVisible.value&&restoreWait.value&&canCloseRestoreWait(restoreWait.value,diagnostic.value)){restoreUnknown.value=false;restoreWait.value=null;message.value='已核对原Run终态并结束恢复等待；不代表回退或重放历史操作。';}}
function closeScheduleWait(){if(scheduleWaitVisible.value&&scheduleWait.value&&scheduleReadback.value&&canCloseScheduleWait(scheduleWait.value,scheduleReadback.value)){scheduleUnknown.value=false;scheduleWait.value=null;scheduleRegistration.value=null;scheduleReadback.value=null;message.value='已核对原定时登记的权威状态并结束等待；未重发执行。';}}
function apply() {
  if (busy.value) return;
  generation += 1;
  clear(); runId.value = ""; Object.assign(scheduleForm,{agent_id:"",agent_version:"1",text:"",due_at:"",auto:false});
  for (const key of Object.keys(credentials)) delete credentials[key];
  applied.value = false;
  if (mode.value === "token" && token.value.trim()) credentials.Authorization = `Bearer ${token.value.trim()}`;
  else if (mode.value === "dev" && development && subject.value.trim() && tenant.value.trim()) {
    credentials["X-AI-Subject"] = subject.value.trim(); credentials["X-AI-Tenant"] = tenant.value.trim();
  } else { message.value = "请提供用户访问令牌或本机开发身份"; return; }
  token.value = "";
  applied.value = true;
  message.value = "身份已应用，旧轨迹已清空。令牌只在当前页面内存中，离开页面即释放。";
}
async function request(path: string, current: number): Promise<Response> {
  assertCurrent(current);
  const response = await fetch(path, { headers: { ...credentials }, signal: controller?.signal, redirect: "error", cache: "no-store" });
  assertCurrent(current);
  if (!response.ok) {
    invalidateQualityHandoff();
    if ([401, 403, 404].includes(response.status)) clearReadData();
    throw new Error(`Runtime HTTP ${response.status}；未取得读取授权或资源不存在时不会保留旧轨迹`);
  }
  return response;
}
async function perform(action: (current: number) => Promise<void>) {
  if (busy.value || !applied.value) return;
  busy.value = true; message.value = ""; error.value="";
  const current = generation;
  const activeController = new AbortController();
  controller = activeController;
  const timeout = setTimeout(() => activeController.abort(), 15000);
  try { await action(current); } catch (failure) { if (current === generation) { error.value = failure instanceof DOMException&&failure.name==='AbortError'?'读取超时或连接已中断；未取得完整结果，写入请只读核对原对象。':String(failure); if(listState.value==='loading')listState.value='failed'; } }
  finally { clearTimeout(timeout); if (current === generation) { controller = null; busy.value = false; } }
}
async function list(more = false) {
  await perform(async current => {
    if (more && JSON.stringify([agent.value.trim(),stateFilter.value,ownerFilter.value.trim()]) !== loadedAgent) throw new Error("筛选已变化，请先刷新列表");
    const nextCursor=more?cursor.value:null;rows.value=[];cursor.value=null;diagnostic.value=null;listState.value='loading';
    const query = new URLSearchParams({ limit: "20" });
    loadedAgent = JSON.stringify([agent.value.trim(),stateFilter.value,ownerFilter.value.trim()]);
    if (agent.value.trim()) query.set("agent_id", agent.value.trim());
    if (stateFilter.value) query.set("state",stateFilter.value);
    if (ownerFilter.value.trim()) query.set("subject",ownerFilter.value.trim());
    if (nextCursor) query.set("cursor", nextCursor);
    const filterKey=loadedAgent;
    const result: { items: Run[]; next_cursor: string | null } = await (await request(`/v1/runs?${query}`, current)).json();
    assertCurrent(current);
    if(filterKey!==JSON.stringify([agent.value.trim(),stateFilter.value,ownerFilter.value.trim()]))throw new Error("筛选已变化，本次旧响应未显示");
    rows.value = listRuns(result.items);
    cursor.value = result.next_cursor; listState.value='ready';
  });
}
async function inspect(id: string, incremental = false) {
  await perform(async current => {
    if (!id.trim()) throw new Error("请输入 Run ID");
    runId.value=id;invalidateQualityHandoff();const qualityEpoch=qualityReadEpoch;
    diagnostic.value=null;restorePending.value=null;
    const same = incremental && selected.value?.run_id === id;
    if (!same) { selected.value = null; events.value = []; trace.value = ""; diagnostic.value=null;restorePending.value=null; }
    const path = `/v1/runs/${encodeURIComponent(id)}`;
    const run: Run = await (await request(path, current)).json();
    assertCurrent(current);
    if (run.run_id !== id || runId.value.trim()!==id) throw new Error("Run 响应范围不匹配或定位已变化，请重新读取当前Run");
    const since = same ? (events.value.at(-1)?.seq ?? 0) : 0;
    const incoming: RunEvent[] = await (await request(`${path}/events?since_seq=${since}`, current)).json();
    assertCurrent(current);
    if(runId.value.trim()!==id)throw new Error('Run定位已变化，旧轨迹未显示');
    events.value = mergeEvents(same ? events.value : [], incoming, id);
    selected.value = run;qualityReadScope.value=qualityEpoch===qualityReadEpoch;
    trace.value = "";
    if (["completed", "failed", "canceled"].includes(run.state)) {
      const response = await request(`${path}/stream?since_seq=${run.last_seq}`, current);
      const reader = response.body?.getReader();
      if (reader) {
        const decoder = new TextDecoder(); let buffer = "";
        try {
          while (true) {
            const chunk = await reader.read(); assertCurrent(current); if (chunk.done) break;
            buffer += decoder.decode(chunk.value, { stream: true });
            if (buffer.length > 65536) throw new Error("Trace 尾帧超过读取上限");
            const frames = buffer.replace(/\r\n/g, "\n").split("\n\n"); buffer = frames.pop() ?? "";
            for (const frame of frames) { const value = doneTrace(frame); if (value) trace.value = value; }
            if (trace.value) break;
          }
        } finally { await reader.cancel(); }
      }
    }
  });
}
async function readDiagnostic(){const id=selected.value?.run_id;if(!id)return;diagnostic.value=null;restorePending.value=null;await perform(async current=>{const response=await request(`/v1/runs/${encodeURIComponent(id)}/inspector`,current);const value=inspectorView(await response.json(),id);assertCurrent(current);if(runId.value.trim()!==id||selected.value?.run_id!==id)throw new Error('Run定位已变化，旧诊断未显示');diagnostic.value=value;if(restoreWait.value?.run_id===id)restoreWaitVisible.value=true;});}
async function write(path:string,body:unknown,current:number){assertCurrent(current);const response=await fetch(path,{method:'POST',headers:{...credentials,'Content-Type':'application/json'},body:JSON.stringify(body),signal:controller?.signal,redirect:'error',cache:'no-store'});assertCurrent(current);if(!response.ok){if([401,403,404].includes(response.status)){clearReadData();scheduleRegistration.value=null;Object.assign(scheduleForm,{agent_id:'',agent_version:'1',text:'',due_at:'',auto:false});runId.value='';for(const key of Object.keys(credentials))delete credentials[key];applied.value=false;}throw new Error(`Runtime HTTP ${response.status}；变更结果须只读核对，不自动重发`);}return response;}
async function restoreCheckpoint(){if(restoreUnknown.value||scheduleUnknown.value||!selected.value||!diagnostic.value||restorePending.value===null)return;const id=selected.value.run_id,seq=restorePending.value;restorePending.value=null;restoreUnknown.value=true;restoreWait.value={run_id:id};restoreWaitVisible.value=true;await perform(async current=>{const response=await write(`/v1/runs/${encodeURIComponent(id)}/restore-checkpoint`,{checkpoint_seq:seq,expected_last_seq:diagnostic.value!.last_seq},current);const reader=response.body?.getReader();if(reader){try{while(!(await reader.read()).done){assertCurrent(current);}}finally{await reader.cancel();}}message.value='恢复请求已受理；请只读重新读取Run状态，未回退事件或重复历史工具。';});}
async function readSchedules(){await perform(async current=>{const value=await(await request('/v1/local-run-schedules',current)).json();assertCurrent(current);if(!value||!Array.isArray(value.items)||value.items.length>20||typeof value.automatic_execution!=="boolean")throw new Error('定时登记范围无效');schedules.value=value.items;schedulePending.value=null;scheduleState.value='ready';scheduleReadback.value=null;if(scheduleWait.value){const wait=scheduleWait.value;const receipt=await(await request('/v1/local-run-schedules/'+encodeURIComponent(wait.id),current)).json();assertCurrent(current);if(!matchesScheduleScope(wait,receipt))throw new Error('原定时回执范围不匹配，保持未知写锁');scheduleReadback.value=receipt;scheduleWaitVisible.value=true;message.value=canCloseScheduleWait(wait,receipt)?'已读到原登记的权威状态，请核对后显式结束等待。':'原登记尚不能证明此次变更已确认，继续保持写锁。';}});}
function previewSchedule(){if(restoreUnknown.value||scheduleUnknown.value)return;try{const due=new Date(scheduleForm.due_at);if(!scheduleForm.agent_id.trim()||!scheduleForm.agent_version.trim()||!scheduleForm.text.trim()||(!Number.isFinite(due.valueOf())||!/(?:Z|[+-]\d{2}:\d{2})$/.test(scheduleForm.due_at.trim())))throw new Error('请填写Agent、明确版本、消息和带时区时刻');const id=crypto.randomUUID();scheduleRegistration.value={id,body:{schedule_id:id,agent_id:scheduleForm.agent_id.trim(),agent_version:scheduleForm.agent_version.trim(),text:scheduleForm.text,due_at:scheduleForm.due_at.trim(),auto:scheduleForm.auto}};message.value=scheduleForm.auto?'请核对有限自动授权：仅当前Runtime内存持有有效令牌，到期只执行一次，仍须本人ACK。':'请核对定时登记；到期后仍须本人显式执行，不会后台调用模型。';}catch(e){message.value=String(e);}}
async function registerSchedule(){if(!scheduleRegistration.value||scheduleUnknown.value||restoreUnknown.value)return;const pending=scheduleRegistration.value;scheduleUnknown.value=true;const body=pending.body as {agent_id:string;agent_version:string;due_at:string};scheduleWait.value={id:pending.id,action:'register',...body};scheduleWaitVisible.value=true;scheduleReadback.value=null;await perform(async current=>{const value=await(await write('/v1/local-run-schedules',pending.body,current)).json();assertCurrent(current);if(!canCloseScheduleWait(scheduleWait.value!,value))throw new Error('登记回执范围或确认状态不匹配，保持未知写锁');schedules.value=[value,...schedules.value.filter(v=>v.schedule_id!==value.schedule_id)].slice(0,20);scheduleRegistration.value=null;scheduleUnknown.value=false;scheduleWait.value=null;message.value='定时登记已保存，尚未创建Run；自动授权状态以服务端回执为准。';});}
async function scheduleAction(row:Schedule,action:'execute'|'observe'|'acknowledge'|'cancel'|'reauthorize'){if(restoreUnknown.value||scheduleUnknown.value)return;schedulePending.value=null;scheduleUnknown.value=true;scheduleWait.value={id:row.schedule_id,action,agent_id:row.agent_id,agent_version:row.agent_version,due_at:row.due_at,fingerprint:row.fingerprint};scheduleWaitVisible.value=true;scheduleReadback.value=null;await perform(async current=>{const value=await(await write(`/v1/local-run-schedules/${encodeURIComponent(row.schedule_id)}/${action}`,{revision:row.revision,fingerprint:row.fingerprint},current)).json();assertCurrent(current);if(!canCloseScheduleWait(scheduleWait.value!,value))throw new Error('定时回执范围或确认状态不匹配，保持未知写锁');schedules.value=schedules.value.map(r=>r.schedule_id===value.schedule_id?value:r);scheduleUnknown.value=false;scheduleWait.value=null;message.value='已读取服务端定时回执；执行与本人ACK分开，不自动重复。';});}
onBeforeUnmount(() => { generation += 1; controller?.abort(); for (const key of Object.keys(credentials)) delete credentials[key]; token.value = ""; clear(); });
</script>
<template>
  <div class="page-heading"><div><h1>Run 运行记录</h1><p class="muted">按真实状态定位任务，查看事件、上下文和可恢复检查点。</p></div></div><nav class="run-page-nav" aria-label="运行记录区块"><a href="#run-list">运行列表</a><a href="#run-detail">运行详情与事件</a><a href="#run-schedules">异步与定时</a></nav>
  <button v-if="demo" :disabled="busy || !demo.role.value" @click="applyDemo">应用演示身份并定位同Run</button>
  <p>直接读取 Runtime，沿用发起人／审批人／管理员权限和租户边界；不使用 Console 服务账号，不审批、不取消 Run；检查点恢复及到期执行均须本人显式确认。开发态 Runtime 不检查管理员角色，不能代替生产鉴权验收。</p>
  <h2 class="run-section-title">Run 只读调试轨迹</h2><fieldset :disabled="busy"><legend>Runtime 读取身份（不持久化）</legend>
    <label>鉴权方式 <select v-model="mode"><option value="token">用户 Bearer 令牌</option><option v-if="development" value="dev">本机开发请求头</option></select></label>
    <label v-if="mode === 'token'">访问令牌 <input v-model="token" type="password" autocomplete="off" /></label>
    <template v-else><label>主体 <input v-model="subject" maxlength="128" /></label><label>租户 <input v-model="tenant" maxlength="64" /></label></template>
    <button @click="apply">应用读取身份并清空旧数据</button>
  </fieldset>
  <p v-if="error" role="alert">{{error}}</p><p v-if="message" role="status">{{ message }}</p><p v-if="!applied" class="empty-state">尚未应用读取身份。应用身份不会自动创建或读取任务。</p><section v-if="restoreUnknown" class="recovery-hint" aria-label="检查点恢复结果待核对"><h3>恢复结果尚未确认</h3><p>存在未确认的恢复操作；切换身份不会解除写锁。<span v-if="restoreWaitVisible">请只读核对原 Run {{restoreWait?.run_id}}。</span><span v-else>重新获准读取原对象前，不展示旧身份的对象标识。</span>读取仍在运行中的诊断不代表原恢复请求未生效，不能再次提交。</p><button v-if="restoreWaitVisible&&restoreWait&&canCloseRestoreWait(restoreWait,diagnostic)" :disabled="busy" @click="closeRestoreWait">确认原Run终态并结束恢复等待</button></section>
  <fieldset id="run-list" :disabled="busy || !applied" :aria-busy="listState==='loading'"><legend>Run 列表与定位</legend>
    <label>Agent 筛选 <input v-model="agent" maxlength="64" /></label><label>状态筛选 <select v-model="stateFilter" aria-label="状态筛选"><option value="">全部状态</option><option v-for="state in ['submitted','working','auth-required','input-required','completed','failed','canceled']" :key="state">{{state}}</option></select></label><label>发起人筛选 <input aria-label="发起人筛选" v-model="ownerFilter" maxlength="128" placeholder="human:alice；管理员可筛选他人" /></label><button @click="list()">刷新 Run 列表</button>
    <button :disabled="!cursor" @click="list(true)">加载下一页</button>
    <button v-if="linkedRun" @click="runId = linkedRun">定位链接中的 Run（尚未读取）</button>
    <label>Run ID <input v-model="runId" /></label><button @click="inspect(runId.trim())">读取指定 Run</button>
    <p v-if="listState==='unread'" class="muted">尚未读取当前筛选下的运行记录。</p><p v-else-if="listState==='loading'" role="status">正在读取运行记录…</p><p v-else-if="listState==='failed'" class="empty-state">运行记录读取失败，未取得本次筛选结果。请核对身份或连接后显式刷新。</p><p v-else-if="!rows.length" class="empty-state">当前已授权筛选下暂无运行记录。</p><section v-if="listState==='ready'" aria-label="当前页运行统计"><h3>当前筛选 · 当前页窗口统计</h3><p>当前页 {{statistics.count}} 项：完成 {{statistics.completed}} · 失败 {{statistics.failed}} · 取消 {{statistics.canceled}} · 等待 {{statistics.waiting}} · 进行中 {{statistics.active}}。耗时已知 {{statistics.elapsedKnown}} 项。不代表全部记录或全量成功率；下一页替换当前窗口，不累计。</p></section><div class="table-scroll"><table><thead><tr><th>Run</th><th>Agent / 版本</th><th>状态</th><th>主体</th><th>模式 / 创建至终态含等待耗时 / Token / 成本</th></tr></thead><tbody><tr v-for="row in rows" :key="row.run_id"><td><button @click="inspect(row.run_id)">{{ row.run_id }}</button></td><td>{{ row.agent_id }}@{{ row.agent_version }}</td><td>{{ row.state }}</td><td>{{ row.subject }}</td><td>{{row.mode??'未知'}} · {{elapsedLabel(row.elapsed_ms)}} · {{rowTokens(row,diagnostic)??'未知（需同序号完整诊断）'}} · 未知</td></tr></tbody></table></div>
  </fieldset>
  <section id="run-detail" v-if="selected" class="run-detail panel" aria-label="运行详情"><h3>{{ selected.run_id }} · {{ selected.state }}</h3>
    <section aria-label="当前Run后续操作"><h4>继续处理当前Run</h4><p v-if="selected.state==='auth-required'">此Run等待审批。进入审批中心重新核对身份、对象及影响预演后处理，不会自动批准或重发工具。</p><router-link v-if="selected.state==='auth-required'" :to="{path:'/manage/approvals',query:{run:selected.run_id}}">处理此Run审批</router-link><p v-else-if="selected.state==='input-required'">此Run等待补充输入。返回同Run工作台读取待办卡片后继续，不需要新建任务。</p><p v-else-if="selected.state==='failed'||selected.state==='canceled'">此Run已终止；可读取诊断和失败事件核对原因，不能从历史检查点回退或重放写操作。</p><p v-else-if="selected.state==='working'||selected.state==='submitted'">此Run尚未终止。可显式刷新状态或读取诊断；只有服务端授予恢复资格时才提供检查点恢复。</p><router-link :to="{path:'/manage/debug',query:{run:selected.run_id}}">在同Run调试台继续核对</router-link></section>
    <RagSources :value="ragSources" /><RunOutcome :state="selected.state" :events="events" />
    <section aria-label="正式Run评测交接"><router-link v-if="qualityHandoff" :to="qualityHandoff">将此正式Run固化为评测用例</router-link><p v-else>须完成当前Run并完整读取其事件，且先核对未决操作，才提供评测固化入口。</p><p class="muted">链接只携带来源标识；下一页重新应用身份、读取来源并由服务端重验本人公开纯文本政策，不自动固化。</p></section>
    <button :disabled="busy" @click="readDiagnostic">读取检查点与运行诊断</button>
    <ContextMeter v-if="diagnostic" :value="diagnostic.context_metering" :budget="diagnostic.context_budget" :incomplete="!diagnostic.event_scan_complete" /><section v-if="diagnostic" aria-label="Run检查点与状态路径"><h4>Run 状态机图示</h4><p>灰色为合法转移，蓝色为已读取事件确认走过的状态与边；终态没有出边。当前快照状态不用于补猜缺失路径。</p><p v-if="!diagnostic.event_scan_complete" role="note">事件读取不完整：高亮仅代表已读取部分，未高亮不代表从未经过。</p><div class="topology-scroll" tabindex="0" aria-label="可横向查看完整状态图"><svg viewBox="0 0 900 415" role="img" aria-label="七状态Run合法转移拓扑" class="run-topology"><title>Run 七状态合法转移与实际已走路径</title><desc>submitted、working、auth-required、input-required、completed、failed、canceled；蓝色表示实际事件已走路径，下方提供完整文字转移列表。</desc><defs><marker id="run-state-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke" /></marker></defs><g v-for="edge in stateTopology(diagnostic.state_path)" :key="edge.key"><path :d="edge.d" fill="none" :stroke="edge.walked?'#2563eb':'#a3abb8'" :stroke-width="edge.walked?3:1.2" marker-end="url(#run-state-arrow)" :data-walked="edge.walked" :aria-label="edge.key+(edge.walked?' 已走过':' 合法转移')" /></g><g v-for="node in runStateNodes" :key="node.id" :transform="`translate(${node.x},${node.y})`"><rect x="-72" y="-22" width="144" height="44" rx="12" :fill="diagnostic.state_path.includes(node.id)?'#dbeafe':'#fff'" :stroke="diagnostic.state_path.includes(node.id)?'#2563eb':'#64748b'" :stroke-width="diagnostic.state===node.id?3:1.5" /><text text-anchor="middle" dominant-baseline="middle" font-size="14" fill="#172033">{{node.id}}</text></g></svg></div><details><summary>完整合法转移文字列表（可访问）</summary><ul><li v-for="edge in stateTopology(diagnostic.state_path)" :key="edge.key">{{edge.from}} → {{edge.to}} · {{edge.walked?'已读取事件确认走过':'未在已读取事件中出现'}}</li></ul><p>completed / failed / canceled 为终态，无合法后续转移。</p></details><h4>已走过的状态路径</h4><div class="state-path"><span v-for="(state,index) in diagnostic.state_path" :key="index">{{index?'→ ':''}}{{state}}</span></div><p>模式 {{diagnostic.mode}} · 创建至终态含等待耗时 {{elapsedLabel(diagnostic.elapsed_ms)}} · Token {{diagnostic.tokens??'未知'}} · 成本未知</p><p v-if="!diagnostic.event_scan_complete">事件诊断读取不完整，不推算缺失统计。</p><h4>事件重放检查点</h4><p>仅当前working的最后事件允许发起人恢复；历史序号不可回退。恢复沿用原Run事件、初始输入指纹、租约和工具幂等。</p><div class="table-scroll" tabindex="0" aria-label="横向查看检查点列表"><table><thead><tr><th>序号</th><th>事件</th><th>时间</th><th>恢复</th></tr></thead><tbody><tr v-for="point in diagnostic.checkpoints" :key="point.seq"><td>{{point.seq}}</td><td>{{point.type}}</td><td>{{point.ts}}</td><td><button :disabled="busy||!point.restorable||restoreUnknown||scheduleUnknown" @click="restorePending=point.seq">从此检查点恢复</button><span v-if="!point.restorable">仅历史查看：服务端未授予此序号恢复资格（需当前发起人、working、最后可用序号同时满足）</span></td></tr></tbody></table></div><section v-if="restorePending!==null" role="alert"><p>确认从当前最后序号 #{{restorePending}} 续读/恢复同Run？不会回退或重执行历史工具。</p><button :disabled="busy" @click="restoreCheckpoint">确认恢复当前检查点一次</button><button @click="restorePending=null">取消恢复</button></section><h4>故障接续证据</h4><p>当前租约纪元 {{diagnostic.lease_epoch}} · {{diagnostic.fault_drill.takeover_evidence?'存在接管纪元记录':'尚无接管纪元证据'}}。本次读取没有杀节点，不能据此证明60秒故障演练通过。</p><p>真实杀节点/双Worker演练使用新建隔离Redis/Worker资源。</p><RouterLink to="/manage/recovery">进入本机故障恢复演练</RouterLink></section>
    <h4>事件日志表</h4><div class="table-scroll"><table><thead><tr><th>seq</th><th>type</th><th>幂等/回执键</th><th>时间</th><th>payload</th></tr></thead><tbody><tr v-for="event in events" :key="event.seq"><td>{{event.seq}}</td><td>{{event.type}}</td><td>{{eventIdempotency(event)}}</td><td>{{event.ts}}</td><td><details><summary>查看负载 #{{event.seq}}</summary><pre>{{JSON.stringify(event.payload,null,2)}}</pre></details></td></tr></tbody></table></div>
    <router-link :to="{ path: '/chat', query: { run: selected.run_id } }">返回此 Run 工作台（需重新应用身份）</router-link>
    <button :disabled="busy" @click="inspect(selected.run_id, true)">增量刷新轨迹</button>
    <button :disabled="busy" @click="inspect(selected.run_id)">重新完整读取</button>
    <p>序号 {{ events.at(-1)?.seq ?? 0 }} / 快照 last_seq {{ selected.last_seq }}。手动刷新；受限审批视图允许序号缺口，不推断为日志丢失。读取权限变化后请重新完整读取，补齐此前不可见的事件。</p>
    <p v-if="trace">最近一次执行 Trace：{{ trace }} <a v-if="traceUrl" :href="traceUrl" target="_blank" rel="noopener noreferrer">在本机 Langfuse 查看 Trace</a><span v-else>（配置 VITE_LANGFUSE_PROJECT_ID 与本机 VITE_LANGFUSE_HOST 后可跳转）</span></p>
    <p v-else>尚无可读取的 Trace 尾帧；运行中不猜测 Trace ID。一个 Run 续跑可能对应多条 Trace。</p>
    <p>轨迹可能含敏感数据，仅当前页面展示，不写浏览器存储；展开查看原始负载。</p>
    <ol><li v-for="event in events" :key="event.seq"><b>#{{ event.seq }} {{ event.type }}</b> · {{ event.ts }}
      <p v-if="event.type.startsWith('tool.')">调用 {{ event.payload.call_id }} · {{ event.payload.tool ?? toolNames.get(event.payload.call_id) }} · 判定 {{ event.payload.decision }} · 原因 {{ event.payload.reason }} · 状态 {{ event.payload.status }}</p>
      <p>阶段：{{ eventStage(event.type) }}</p>
      <details><summary>事件负载</summary><pre>{{ JSON.stringify(event.payload, null, 2) }}</pre></details>
    </li></ol>
  </section>
  <section id="run-schedules" aria-label="本机定时Run登记"><section v-if="scheduleUnknown" class="recovery-hint" aria-label="定时变更结果待核对"><h4>定时变更尚未确认</h4><p>存在未确认的定时变更，切换身份不会解除写锁。<span v-if="scheduleWaitVisible">原登记 {{scheduleWait?.id}}；</span>列表缺项或仍处于待执行状态，不代表原请求未生效。</p><button v-if="scheduleWaitVisible&&scheduleWait&&scheduleReadback&&canCloseScheduleWait(scheduleWait,scheduleReadback)" :disabled="busy" @click="closeScheduleWait">确认原定时回执并结束等待</button></section><h3>异步与定时 Run</h3><p>普通任务通过工作台异步创建。下方仅支持本机mock/echo版本的定时登记；自动授权默认关闭；勾选后仅当前Runtime内存暂存用户JWT，到期重新验签且只执行一次。重启后不是无人值守后台定时，需要本人重新授权；未勾选则到期本人显式执行一次，未知结果先只读观察，再本人ACK。</p><p>普通异步任务可从左侧调试台或使用工作台创建。</p><fieldset :disabled="busy||!applied||mode!=='token'||scheduleUnknown||restoreUnknown"><label>定时Agent ID<input v-model="scheduleForm.agent_id" maxlength="64" /></label><label>定时明确版本<input v-model="scheduleForm.agent_version" maxlength="32" /></label><label>定时消息<textarea v-model="scheduleForm.text" maxlength="8192" /></label><label>触发时刻（含时区）<input v-model="scheduleForm.due_at" placeholder="2026-11-05T18:00:00+08:00" /></label><label><input v-model="scheduleForm.auto" type="checkbox" />授权本机到期自动执行（令牌仅内存）</label><button @click="previewSchedule">预览定时登记</button></fieldset><button :disabled="busy||!applied" @click="readSchedules">只读恢复本人定时记录</button><section v-if="scheduleRegistration" role="alert"><p>登记ID {{scheduleRegistration.id}}。仅保存计划，尚未创建Run。</p><button :disabled="busy||scheduleUnknown||restoreUnknown" @click="registerSchedule">确认保存本次定时登记</button><button :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleRegistration=null">取消登记</button></section><p v-if="scheduleState==='unread'" class="muted">尚未读取本人的定时登记。</p><p v-else-if="!schedules.length" class="empty-state">已读取本人定时登记，当前没有可见记录。</p><article v-for="row in schedules" :key="row.schedule_id"><h4>{{row.agent_id}}@{{row.agent_version}} · {{row.status}}</h4><p>{{row.schedule_id}} · 到期 {{row.due_at}}</p><p v-if="row.auto_requested">自动授权：{{row.automatic_execution?'内存授权有效，等待到期':row.requires_owner_reauthorize?'requires_owner_reauthorize：需本人重新授权或到期手动执行':'已消费，不自动重试'}} · 调度器{{row.scheduler_running?'运行中':'未启动'}} {{row.auto_failure}}</p><button v-if="row.status==='PREPARED'&&row.requires_owner_reauthorize" :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleAction(row,'reauthorize')">本人重新授权未来自动执行</button><button v-if="row.status==='PREPARED'" :disabled="busy||scheduleUnknown||restoreUnknown" @click="schedulePending=row">预览到期执行一次</button><button v-if="row.status==='PREPARED'" :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleAction(row,'cancel')">取消未执行定时登记</button><button v-if="['EXECUTING','UNKNOWN'].includes(row.status)" :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleAction(row,'observe')">只读观察原定时执行</button><button v-if="['COMMITTED','OBSERVED'].includes(row.status)&&!row.acknowledged" :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleAction(row,'acknowledge')">本人确认定时终结回执</button><button v-if="row.run_id" @click="runId=row.run_id">定位定时Run</button><p v-if="row.acknowledged">本人回执已收口</p></article><section v-if="schedulePending" role="alert"><p>确认现在执行 {{schedulePending.schedule_id}}？服务端会核验到期时间、发布快照、身份和未决写锁；不会后台重试。</p><button :disabled="busy||scheduleUnknown||restoreUnknown" @click="scheduleAction(schedulePending,'execute')">确认到期执行一次</button><button @click="schedulePending=null">取消执行</button></section></section>
</template>
<style scoped>.run-section-title{font-size:16px;margin:20px 0 8px}.run-page-nav{display:flex;gap:14px;flex-wrap:wrap;margin:16px 0;border-bottom:1px solid var(--border);padding-bottom:10px}.topology-scroll{overflow:auto;max-width:100%}.run-detail{min-width:0}.run-detail h3{overflow-wrap:anywhere}.table-scroll{max-width:100%;overflow:auto}.table-scroll table{min-width:760px}section[id],fieldset[id]{scroll-margin-top:20px}.run-topology { width:100%;min-width:520px;max-width:1000px; }fieldset { margin:16px 0; } label, button { margin:6px; } table { width:100%; } pre { white-space:pre-wrap; overflow-wrap:anywhere; } li { padding:8px; border-bottom:1px solid var(--border); }@media(max-width:600px){fieldset{padding:12px}fieldset label{display:flex;margin:8px 0}fieldset input,fieldset select{width:100%}button{max-width:100%;white-space:normal}.run-page-nav{gap:12px}.run-detail{padding:12px}.run-topology{min-width:520px}input[type=checkbox]{width:auto}}</style>
