<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import {catalogRevision, previewSelection} from "../synthetic-selection";
import {parseScenarioPack} from "../scenario-pack";
import orderPackText from "../scenarios/order-metrics.json?raw";
import salesPackText from "../scenarios/sales-readonly.json?raw";
import ticketPackText from "../scenarios/ticket-readonly.json?raw";
import SyntheticDatasetRegistry from "../components/SyntheticDatasetRegistry.vue";
const props = withDefaults(defineProps<{ releaseOnly?: boolean; agent?: string; version?: string; embedded?: boolean; sessionId?: string; evaluationReference?: string }>(), { releaseOnly: false });
const emit=defineEmits<{(event:'busy-change',value:boolean):void;(event:'mutation-completed'):void}>();
import AgentConfig from "../components/AgentConfig.vue";
import VersionSnapshotSummary from "../components/VersionSnapshotSummary.vue";
import ReleaseChecklist from "../components/ReleaseChecklist.vue";
import QualityAdmissionDenials from "../components/QualityAdmissionDenials.vue";
import {releaseChecklist,structureResult,type StructureResult} from "../release-checklist";
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute} from "vue-router";
import {qualityReleaseHint,releaseEvidenceBlocked} from "../release-handoff";
const route=useRoute();
let qualityHintConsumed=false;
const returnedQualityHint=ref(false);
import {freezeDraftSaveIntent,reconcileDraftSave,type DraftSaveIntent} from "../draft-save-recovery";
import {definiteLifecycleRejection, mutationObserved, requiresReleaseEvidence} from "../lifecycle-receipt";
import { configObject, differences } from "../agent-config";
import { isDeclaredExecutionTool } from "../selected-admission";

interface AgentVersion {
  revision?:number;
  agent_id: string; version: string; status: string; system_prompt: string; model_alias: string;
  harness: string | null; config: Record<string, unknown>; eval_run_ref: string | null;
  canary: { percent: number; allowlist: string[] };
}
interface Gate { mode: string; min_items: number; min_pass_rate: number; datasets: string[] }
interface SampleDetail { sample_label: string; verdict: string; reasons: string[] }
interface Evaluation {
  sample_details?: SampleDetail[] | null;
  status: string; reason: string | null; passed_items: number | null; total_items: number | null;
  pass_rate: number | null; source: string; checked_at: string; eval_run_ref: string | null;
  stored_eval_run_ref: string | null; policy: Gate;
}
interface Action { method: string; path: string; body?: unknown; description: string }
const saved = (() => { try { return JSON.parse(localStorage.getItem("console.operator") ?? "null"); } catch { return null; } })();
const op = reactive<{ user: string; role: string; tenant: string }>(saved ?? { user: "ops", role: "TENANT_ADMIN", tenant: "default" });
const identity = reactive({ ...op });
const rows = ref<AgentVersion[]>([]);
const selected = ref<AgentVersion | null>(null);
const resourceToken=ref("");
interface EvaluationPrincipal {protocol:'builder-evaluation-principal-v1';agent_id:string;version:string;tenant_id:string;user_id:string;subject:string;verified:true;source:'runtime-workbench-identity';selection_is_authorization:false}
const evaluationPrincipalToken=ref(''),evaluationPrincipal=ref<EvaluationPrincipal|null>(null),evaluationPrincipalError=ref(''),evaluationPrincipalNotice=ref('');
let evaluationPrincipalController:AbortController|null=null,evaluationPrincipalSequence=0;
function clearEvaluationPrincipal(){evaluationPrincipalSequence++;evaluationPrincipalController?.abort();evaluationPrincipalToken.value='';evaluationPrincipal.value=null;evaluationPrincipalError.value='';evaluationPrincipalNotice.value='';}
function parseEvaluationPrincipal(value:unknown,target:{agent_id:string;version:string},operator:{tenant:string;user:string}):EvaluationPrincipal{
 if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('当前本人评测主体来源不可核验。');
 const v=value as Record<string,unknown>;
 if(Object.keys(v).sort().join(',')!=='agent_id,protocol,selection_is_authorization,source,subject,tenant_id,user_id,verified,version'||v.protocol!=='builder-evaluation-principal-v1'||v.agent_id!==target.agent_id||v.version!==target.version||v.tenant_id!==operator.tenant||v.user_id!==operator.user||typeof v.subject!=='string'||!/^human:[^\s,]{1,256}$/.test(v.subject)||v.verified!==true||v.source!=='runtime-workbench-identity'||v.selection_is_authorization!==false)throw new Error('当前本人评测主体身份、目标或来源不匹配。');
 return v as unknown as EvaluationPrincipal;
}
function addEvaluationSubject(text:string,subject:string){
 if(!/^human:[^\s,]{1,256}$/.test(subject))throw new Error('已核本人主体格式不可用。');
 return [...new Set([...text.split(/[\n,]/).map(v=>v.trim()).filter(Boolean),subject])].join('\n');
}
const gate = ref<Gate | null>(null);
const evaluation = ref<Evaluation | null>(null);
const evaluationBaseline = ref<Evaluation | null>(null);
const sampleFilter = ref("all");
const samplePage = ref(0);
const sampleReasons: Record<string, string> = {
  evidence_not_accepted: "证据未获接纳（不披露归属详情）", time_window_not_verified: "时间窗未核验",
  score_missing: "缺少可核验评分", score_not_passed: "评分未全部达到通过值", trace_missing: "缺少关联证据",
};
const sampleVerdicts: Record<string, string> = {passed: "通过", not_passed: "未通过", not_verifiable: "不可核验"};
const filteredSamples = computed(() => (evaluation.value?.sample_details ?? []).filter(row => sampleFilter.value === "all" || row.verdict === sampleFilter.value));
const visibleSamples = computed(() => filteredSamples.value.slice(samplePage.value * 20, (samplePage.value + 1) * 20));
watch(evaluation, () => { sampleFilter.value = "all"; samplePage.value = 0; });
watch(sampleFilter, () => { samplePage.value = 0; });
function keepEvaluationBaseline() {
  if (evaluation.value) evaluationBaseline.value = JSON.parse(JSON.stringify(evaluation.value));
}
const evaluationGuide = computed(() => {
  const r = evaluation.value;
  if (!r) return [];
  if (r.policy.mode === "flag") return ["开发标记不提供真实评测证明，不等同正式验收。"];
  if (r.status === "passed") return ["本次只读重算满足当前策略，尚未发布。确认版本、引用和灰度后显式提交，服务端仍会重新验证。"];
  if (r.status === "unavailable") return ["评测证据暂不可核验，不代表评分不合格或已经通过。核对引用、来源可用性和读取权限，再手动只读重算，不重复提交发布。"];
  const steps: string[] = [];
  if (r.total_items !== null && r.total_items < r.policy.min_items) steps.push(`样本不足：当前 ${r.total_items} 条，策略至少 ${r.policy.min_items} 条。补齐符合归属要求的评测样本，不降低门槛。`);
  if (r.pass_rate !== null && r.pass_rate < r.policy.min_pass_rate) steps.push("通过率未达当前策略：检查失败样本，修正配置并在新草稿版本评测，再核验对应引用。");
  if (!steps.length) steps.push("按服务端原因核对引用、数据集许可及 Agent/版本归属；无法确认时保持未通过，不推断缺失数据。");
  steps.push("发布或从 0% 放量仍由现有服务端闸门最终裁决；此处不改变发布规则。");
  return steps;
});
const busy = ref(false);
const readOnlyBusy = ref(false);
const evaluationError = ref("");
const structuralCheck = ref<StructureResult|null>(null);
const machineChecks=computed(()=>releaseChecklist(selected.value?.config??{},structuralCheck.value,evaluation.value,release.reference));
async function inspectStructure(){const row=selected.value;if(!row||busy.value)return;structuralCheck.value=null;await perform(async current=>{const result=await request<NonNullable<typeof structuralCheck.value>>("GET",pathOf(row)+"/debug-readiness");if(current===generation&&selected.value===row)structuralCheck.value=structureResult(result,row.agent_id,row.version);},true);}
const evaluationHeading = ref<HTMLElement | null>(null);
const message = ref("");
const messageError=ref(false);
const listLoaded=ref(false);
const pending = ref<Action | null>(null);
const unresolved = ref<Action | null>(null), observed = ref(false);
watch(()=>busy.value||pending.value!==null||unresolved.value!==null,value=>emit('busy-change',value),{immediate:true});
const confirmationPanel=ref<HTMLElement|null>(null);
let confirmationOrigin:HTMLElement|null=null;
watch(pending,async value=>{await nextTick();if(value){confirmationPanel.value?.focus();}else if(confirmationOrigin?.isConnected){confirmationOrigin.focus();}},{flush:"post"});
watch(selected,(current,previous)=>{if(current?.agent_id!==previous?.agent_id||current?.version!==previous?.version)resourceToken.value="";clearEvaluationPrincipal();structuralCheck.value=null;visibilitySynced.value=null;evaluation.value=null;evaluationBaseline.value=null;evaluationError.value="";},{flush:"sync"});
const comparisonAgent = ref("");
const beforeVersion = ref("");
const afterVersion = ref("");
const comparisonRows = computed(() => rows.value.filter(row => row.agent_id === comparisonAgent.value));
const comparisonBefore=computed(()=>comparisonRows.value.find(row=>row.version===beforeVersion.value)??null);
const comparisonAfter=computed(()=>comparisonRows.value.find(row=>row.version===afterVersion.value)??null);
const comparison = computed(() => {
  const before = comparisonRows.value.find(row => row.version === beforeVersion.value);
  const after = comparisonRows.value.find(row => row.version === afterVersion.value);
  const snapshot = (row: AgentVersion) => ({ system_prompt: row.system_prompt, model_alias: row.model_alias, harness: row.harness, config: row.config });
  return before && after ? differences(snapshot(before), snapshot(after)) : null;
});
const scenarioText=ref("");
const scenarioPreview=ref<ReturnType<typeof parseScenarioPack>|null>(null);
function validateScenario(){scenarioPreview.value=null;try{scenarioPreview.value=parseScenarioPack(scenarioText.value);message.value="场景包校验通过；请预览后显式填入草稿，尚未保存。";}catch(error){message.value=String(error);}}
function importScenario(){if(locked.value||!scenarioPreview.value)return;const pack=parseScenarioPack(scenarioText.value);Object.assign(draft,{...pack.agent,config:JSON.stringify(pack.agent.config,null,2)});scenarioPreview.value=null;message.value="已填入隔离场景配置；请填写独立Agent ID和版本，再显式保存。未发布或创建任务。";}
const syntheticCatalogs = [ticketPackText, salesPackText, orderPackText].map(parseScenarioPack);
const syntheticScenario = ref(syntheticCatalogs[0]!.scenario_id);
const syntheticCases = ref<string[]>([]);
const syntheticText = ref("");
const syntheticPreview = ref<ReturnType<typeof previewSelection> | null>(null);
const syntheticError = ref("");
const syntheticCatalog = computed(() => syntheticCatalogs.find(row => row.scenario_id === syntheticScenario.value)!);
function clearSyntheticPreview() { syntheticPreview.value = null; syntheticError.value = ""; }
watch(syntheticScenario, () => { syntheticCases.value = []; syntheticText.value = ""; clearSyntheticPreview(); });
watch(syntheticCases, () => { syntheticText.value = ""; clearSyntheticPreview(); });
watch(() => [op.user, op.role, op.tenant], () => { resourceToken.value="";clearEvaluationPrincipal();syntheticCases.value = []; syntheticText.value = ""; clearSyntheticPreview(); }, {flush: "sync"});
function fillSyntheticSelection() {
  clearSyntheticPreview();
  syntheticText.value = JSON.stringify({schema_version: 1, scenario_id: syntheticScenario.value, catalog_revision: catalogRevision, case_ids: syntheticCases.value}, null, 2);
}
function validateSyntheticSelection() {
  clearSyntheticPreview();
  if (!canManage.value) return;
  try { syntheticPreview.value = previewSelection(syntheticText.value, syntheticCatalogs); }
  catch (error) { syntheticError.value = error instanceof Error ? error.message : "清单不可解析"; }
}
const draft = reactive({ agent_id: "", version: "1", system_prompt: "", model_alias: "default-chat", harness: "mock", config: "{}" });
let editRevision:number|undefined,editRevisionKey='';
let draftSaveIntent:DraftSaveIntent|null=null,draftSubmittedBaseline='';
const draftKey=()=>JSON.stringify([op.user,op.role,op.tenant,draft.agent_id,draft.version]);
const draftBaseline=ref(JSON.stringify(draft));
watch(()=>JSON.stringify(draft),()=>{structuralCheck.value=null;},{flush:"sync"});
const draftDirty=computed(()=>JSON.stringify(draft)!==draftBaseline.value);
function discardDraft(){return !draftDirty.value||window.confirm('存在未保存草稿改动，确定放弃？');}
const visibilitySynced=ref<boolean|null>(null);
const visibility = reactive({ groups: "", roles: "", allowlist: "" });
function prepareVisibility() {
 const row = selected.value; if (!row || locked.value) return;
 const split = (v: string) => [...new Set(v.split(/[\n,]/).map(x => x.trim()).filter(Boolean))];
 confirmationOrigin=document.activeElement instanceof HTMLElement?document.activeElement:null;
 pending.value = { method: "PUT", path: `/agents/${encodeURIComponent(row.agent_id)}/visibility`, body: { groups: split(visibility.groups), roles: split(visibility.roles), allowlist: split(visibility.allowlist) }, description: `应用 ${row.agent_id} 的门户可见范围（对该 Agent 全部版本生效，不是版本灰度，也不会发布）。` };
}
const release = reactive({ reference: "", percent: 100, allowlist: "", developmentPass: false });
const canManage = computed(() => ["ADMIN", "TENANT_ADMIN", "PLATFORM_ADMIN"].includes(op.role));
const locked = computed(() => busy.value || pending.value !== null || unresolved.value !== null || !canManage.value);
const selectedGatewayTools = computed(() => {
  const tools = selected.value?.config?.tools;
  return Array.isArray(tools) && tools.length > 0 && tools.some(name => typeof name === "string" && isDeclaredExecutionTool(name));
});
const pathOf = (row: AgentVersion) => `/agents/${encodeURIComponent(row.agent_id)}/versions/${encodeURIComponent(row.version)}`;
const principals = () => [...new Set(release.allowlist.split(/[\n,]/).map(value => value.trim()).filter(Boolean))];
let generation = 0;
class LifecycleRequestError extends Error {
 constructor(public status:number){super(`HTTP ${status}：${definiteLifecycleRejection(status)?'请求已被拒绝，请核对当前权限或输入后再操作':'变更结果不能确认，请先只读核对服务端与审计'}。`);}
}
watch(()=>release.reference,()=>{evaluation.value=null;structuralCheck.value=null;evaluationError.value='';},{flush:'sync'});
const evidenceBlocked=computed(()=>evaluation.value!==null&&evaluation.value.status!=='passed'&&(gate.value?.mode!=='flag'||release.reference.trim().startsWith('quality:')));
const publishEvidenceBlocked=computed(()=>releaseEvidenceBlocked('publish',evidenceBlocked.value,gate.value?.mode??'',selected.value?.canary.percent??0,release.percent,release.reference.trim()));
function prepareEvaluationCandidate(){if(locked.value||!gate.value)return;release.reference='';release.percent=0;returnedQualityHint.value=false;evaluation.value=null;evaluationError.value='';message.value='已清空旧引用并将本页参数设为0%；请填写真实评测主体白名单，再检查并确认预发布。尚未执行任何写入。';}


function evaluationPrincipalIdentityCurrent(){
 let saved:unknown=null;try{saved=JSON.parse(localStorage.getItem('console.operator')??'null');}catch{/* unavailable identity remains unverified */}
 if(!saved||typeof saved!=='object'||Array.isArray(saved)||(saved as Record<string,unknown>).tenant!==op.tenant||(saved as Record<string,unknown>).user!==op.user||(saved as Record<string,unknown>).role!==op.role){resourceToken.value="";clearEvaluationPrincipal();evaluationPrincipalError.value='工作身份已变化或不可核验，本人候选与令牌已清空，请重新应用当前身份后读取。';return false;}return true;
}
async function readEvaluationPrincipal(){
 const row=selected.value;if(!row||locked.value||!evaluationPrincipalToken.value.trim()||!evaluationPrincipalIdentityCurrent())return;
 const credential=evaluationPrincipalToken.value.trim();clearEvaluationPrincipal();const id=evaluationPrincipalSequence,operator={...op},key=JSON.stringify([row.agent_id,row.version,row.revision,operator]);evaluationPrincipalController=new AbortController();const controller=evaluationPrincipalController;
 await perform(async current=>{const timer=window.setTimeout(()=>controller.abort(),20000);try{
  const response=await fetch('/console/builder/evaluation-principal?'+new URLSearchParams({agent_id:row.agent_id,version:row.version}),{method:'GET',signal:controller.signal,cache:'no-store',redirect:'error',headers:{'X-Console-User':operator.user,'X-Console-Role':operator.role,'X-Console-Tenant':operator.tenant,'X-AI-User-Token':credential}});
  if(!response.ok)throw new Error(`HTTP ${response.status}：未取得当前已核本人，未填入白名单，请重新只读核对。`);const raw=await response.json();
  if(current!==generation||id!==evaluationPrincipalSequence||selected.value!==row||key!==JSON.stringify([row.agent_id,row.version,row.revision,{...op}])||!evaluationPrincipalIdentityCurrent())return;
  evaluationPrincipal.value=parseEvaluationPrincipal(raw,row,operator);evaluationPrincipalNotice.value='已只读核验当前终端身份。尚未加入白名单，也未发布或授予执行权限。';
 }catch(error){if(current===generation&&id===evaluationPrincipalSequence){evaluationPrincipal.value=null;evaluationPrincipalError.value=error instanceof Error?error.message:'当前本人评测主体不可核验。';}throw error;}finally{window.clearTimeout(timer);}},true);
}
function applyEvaluationPrincipal(){
 const row=selected.value,value=evaluationPrincipal.value;if(!row||!value||locked.value||!evaluationPrincipalIdentityCurrent())return;
 const verified=parseEvaluationPrincipal(value,row,op);release.allowlist=addEvaluationSubject(release.allowlist,verified.subject);evaluationPrincipalNotice.value='已将已核本人填入本页评测白名单；没有发送发布变更。请继续核对范围并按原流程预览、明确确认。';
}
async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/console${path}`, {
    method, cache: "no-store", redirect:"error", headers: { "Content-Type": "application/json", "X-Console-User": op.user, "X-Console-Role": op.role, "X-Console-Tenant": op.tenant,
      ...(method!=="GET"&&resourceToken.value?{"X-AI-User-Token":resourceToken.value}:{}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  if (!response.ok) throw new LifecycleRequestError(response.status);
  try{return (text ? JSON.parse(text) : null) as T;}catch{throw new Error("服务端响应格式不可读，请先只读核对，不要重发变更。");}
}

async function perform(action: (current: number) => Promise<void>, readOnly = false) {
  if (busy.value) return;
  const current = generation;
  busy.value = true;
  readOnlyBusy.value = readOnly;
  message.value = "";messageError.value=false;
  try { await action(current); }
  catch (error) { if (current === generation){messageError.value=true;message.value = String(error);} }
  finally { if (current === generation) { busy.value = false; readOnlyBusy.value = false; } }
}

async function refresh(current: number) {
  let result:AgentVersion[];
  try{result = await request<AgentVersion[]>("GET", "/agents");if(!Array.isArray(result))throw new Error("版本列表响应不可读，未保留旧版本，请只读刷新。");}
  catch(error){if(current===generation){rows.value=[];selected.value=null;gate.value=null;evaluation.value=null;evaluationBaseline.value=null;comparisonAgent.value=beforeVersion.value=afterVersion.value="";listLoaded.value=false;}throw error;}
  if (current !== generation) return;
  result=props.embedded?result.filter(row=>row.agent_id===props.agent&&row.version===props.version):result;
  rows.value = result;listLoaded.value=true;
  if (selected.value) {
    selected.value = result.find(row => row.agent_id === selected.value?.agent_id && row.version === selected.value?.version) ?? null;
    gate.value=null;
    const row=selected.value;
    if(row){const policy=await request<Gate>("GET",`/agents/${encodeURIComponent(row.agent_id)}/eval-gate`);if(current===generation&&selected.value===row)gate.value=policy;}
  }
}
async function load() { await perform(refresh, true); }
async function reconcileMutation(){
 if(!unresolved.value||busy.value)return;
 const intent=unresolved.value;observed.value=false;
 await perform(async current=>{
  await refresh(current);
  const visibility=intent.path.endsWith('/visibility')?await request<Record<string,unknown>>('GET',intent.path):undefined;
  if(current!==generation||unresolved.value!==intent)return;
  observed.value=intent.path==='/agents'&&draftSaveIntent?reconcileDraftSave(draftSaveIntent,op,rows.value).status==='matched':mutationObserved(intent,rows.value,visibility);
  message.value=observed.value?'服务端当前状态符合此次变更意向；请核对下方记录后结束本次操作。此读取不证明历史只执行一次。':'当前可见状态不能证明变更已收口；继续保持写入锁，请核对审计和服务端状态。不会重发原请求。';
 },true);
}
async function closeObservedMutation(){
 if(!unresolved.value||!observed.value||busy.value)return;
 if(unresolved.value.path==='/agents'){
  const intent=unresolved.value,submitted=draftSaveIntent;
  if(!submitted)return;
  await perform(async current=>{
   observed.value=false;
   const result=reconcileDraftSave(submitted,op,await request<unknown>('GET','/agents'));
   if(current!==generation||unresolved.value!==intent||draftSaveIntent!==submitted)return;
   if(result.status!=='matched'){message.value=result.reason;return;}
   editRevision=result.revision;editRevisionKey=JSON.stringify([op.user,op.role,op.tenant,result.snapshot.agent_id,result.snapshot.version]);
   draftBaseline.value=draftSubmittedBaseline;draftSaveIntent=null;unresolved.value=null;
   message.value='已采用核对后的草稿版本基线；当前后续编辑仍保留，原请求不会重发。';
  },true);
  return;
 }
 unresolved.value=null;observed.value=false;message.value='已按当前服务端状态结束此次操作；原请求不会重发。';
}

function applyIdentity() {
  qualityHintConsumed=true;returnedQualityHint.value=false;
  resourceToken.value="";
  evaluationBaseline.value = null;
  structuralCheck.value=null;
  visibilitySynced.value=null;
  if ((busy.value && !readOnlyBusy.value) || pending.value || unresolved.value || !discardDraft()) return;
  busy.value = false;
  readOnlyBusy.value = false;
  scenarioPreview.value=null;scenarioText.value="";
  generation += 1;
  editRevision=undefined;editRevisionKey="";draftSaveIntent=null;draftSubmittedBaseline="";
  Object.assign(op, identity);
  rows.value = [];listLoaded.value=false;
  comparisonAgent.value = beforeVersion.value = afterVersion.value = "";
  selected.value = null;
  gate.value = null;
  evaluation.value = null;
  evaluationError.value = "";
  Object.assign(draft, { agent_id: "", version: "1", system_prompt: "", model_alias: "default-chat", harness: "mock", config: "{}" });
  draftBaseline.value=JSON.stringify(draft);
  Object.assign(release, { reference: "", percent: 100, allowlist: "", developmentPass: false });
  try { localStorage.setItem("console.operator", JSON.stringify(op)); } catch {}
  void load();
}

async function inspect(row: AgentVersion) {
  if(locked.value||(props.embedded&&(row.agent_id!==props.agent||row.version!==props.version)))return;
  evaluationBaseline.value = null;
  selected.value = row;
  comparisonAgent.value=row.agent_id;
  beforeVersion.value=rows.value.find(item=>item.agent_id===row.agent_id&&item.status==='published')?.version??'';
  afterVersion.value=row.version;
  structuralCheck.value=null;
  const scope = row.config.release_scope as Record<string, unknown> | undefined;
  for (const key of ["groups", "roles", "allowlist"] as const) visibility[key] = Array.isArray(scope?.[key]) ? (scope[key] as string[]).join("\n") : "";
  gate.value = null;
  evaluation.value = null;
  evaluationError.value = "";
  Object.assign(release, { reference: row.eval_run_ref ?? "", percent: row.canary.percent, allowlist: row.canary.allowlist.join("\n"), developmentPass: false });
  returnedQualityHint.value=false;
  if(!qualityHintConsumed){const hint=qualityReleaseHint(props.embedded?{agent:props.agent,version:props.version,quality_ref:props.evaluationReference}:route.query,row.agent_id,row.version);if(hint){qualityHintConsumed=true;release.reference=hint;returnedQualityHint.value=true;message.value='已填入此版本返回的质量引用，尚未核验；请显式只读重算后再放量。';}}
  await perform(async current => {
    const result = await request<Gate>("GET", `/agents/${encodeURIComponent(row.agent_id)}/eval-gate`);
    if (current === generation && selected.value===row) gate.value = result;
    if(props.releaseOnly){const scope=await request<{runtime_sync_enabled:boolean}>("GET",`/agents/${encodeURIComponent(row.agent_id)}/visibility`);if(current===generation&&selected.value===row)visibilitySynced.value=scope.runtime_sync_enabled;}
  }, true);
  await nextTick();
  evaluationHeading.value?.focus();
}

function editDraft(row: AgentVersion) {
  if(locked.value||!discardDraft())return;
  structuralCheck.value=null;
  evaluationBaseline.value = null;
  selected.value = null;
  gate.value = null;
  evaluation.value = null;
  evaluationError.value = "";
  Object.assign(draft, { agent_id: row.agent_id, version: row.status === "draft" ? row.version : "", system_prompt: row.system_prompt,
    model_alias: row.model_alias, harness: row.harness ?? "", config: JSON.stringify(row.config, null, 2) });
  editRevision=row.status==="draft"?row.revision:undefined;editRevisionKey=row.status==="draft"?draftKey():"";
  draftBaseline.value=JSON.stringify(draft);
  if(row.status!=="draft")draftBaseline.value="";
  message.value = row.status === "draft" ? "仅编辑草稿；保存不会发布。" : "已复制配置，请填写新版本；已发布快照不可修改。";
}

async function saveDraft() {
 if(locked.value)return;
 evaluationBaseline.value=null;structuralCheck.value=null;
 await perform(async current=>{
  const config=configObject(draft.config);
  const body={...draft,expected_revision:editRevisionKey===draftKey()?editRevision:0,harness:draft.harness||null,config};
  draftSaveIntent=freezeDraftSaveIntent(op,body);draftSubmittedBaseline=JSON.stringify(draft);
  unresolved.value={method:'POST',path:'/agents',body,description:`保存 ${draft.agent_id}@${draft.version} 草稿`};observed.value=false;
  try{const saved=await request<AgentVersion>('POST','/agents',body);editRevision=saved.revision;editRevisionKey=draftKey();}
  catch(error){if(error instanceof LifecycleRequestError&&(definiteLifecycleRejection(error.status)||error.status===409)){unresolved.value=null;draftSaveIntent=null;}throw error;}
  draftSaveIntent=null;unresolved.value=null;draftBaseline.value=JSON.stringify(draft);
  selected.value=null;gate.value=null;evaluation.value=null;evaluationError.value='';
  try{await refresh(current);if(current===generation)message.value='草稿已保存，未发布、未调用 Runtime 发布接口。';}
  catch{if(current===generation)message.value='草稿保存已获成功确认，但版本列表刷新失败；请只读刷新，不要重发保存。';}
 });
}

async function inspectEvaluation() {
  const row = selected.value;
  if (!row) return;
  evaluation.value = null;
  evaluationError.value = "";
  const reference = release.reference.trim();
  await perform(async current => {
    const query = reference ? `?${new URLSearchParams({ eval_run_ref: reference })}` : "";
    try {
      const result = await request<Evaluation>("GET", pathOf(row) + "/evaluation" + query);
      if (current === generation && selected.value === row && release.reference.trim()===reference) evaluation.value = result;
    } catch (error) {
      if (current === generation && selected.value === row && release.reference.trim()===reference)
        evaluationError.value = "读取失败，结果未知。核对引用与读取权限后手动重算；不会自动发布或重试。";
      throw error;
    }
  }, true);
}

function prepare(kind: "publish" | "canary" | "rollback") {
  const row = selected.value;
  if (!row || !gate.value || locked.value) return;
  try {
    if(props.embedded&&(!Number.isInteger(row.revision)||(row.revision??0)<1))throw new Error('当前版本基线不可核验，请只读刷新后再操作。');
    const revision=Number.isInteger(row.revision)&&(row.revision??0)>0?{expected_revision:row.revision}:{};
    const percent = Number(release.percent);
    const allowlist = principals();
    if ((kind === "publish" || kind === "canary") && selectedGatewayTools.value && !resourceToken.value.trim())
      throw new Error("selected工具发布需终审人授权：请先填入终审人授权令牌，再发布或放量。");
    if (!Number.isInteger(percent) || percent < 0 || percent > 100) throw new Error("灰度比例必须是 0–100 整数");
    if (kind !== "rollback" && percent === 0 && !allowlist.length) throw new Error("0% 预发布必须有评测白名单");
    const requiresEvaluation = requiresReleaseEvidence(kind,gate.value.mode,row.canary.percent,percent,release.reference.trim());
    if(requiresEvaluation&&evidenceBlocked.value)throw new Error("当前评测证据未通过，先修复并只读重新核验后再发布或放量。");
    if (requiresEvaluation && gate.value.mode === "formal" && !/^quality:[a-f0-9-]{36}$/.test(release.reference.trim()))
      throw new Error("请填写已完成质量回归的 quality: 报告引用；服务端会重新核验。");
    if (requiresEvaluation && gate.value.mode === "langfuse" && !release.reference.trim().startsWith("langfuse:"))
      throw new Error("请填写真实 Langfuse 数据集运行引用");
    if (requiresEvaluation && gate.value.mode === "flag" && !release.reference.trim().startsWith("quality:") && !release.developmentPass)
      throw new Error("开发 flag 模式须显式确认评测通过；不等同真实评测验收");
    if (kind === "canary" && requiresEvaluation && gate.value.mode === "langfuse" && release.reference.trim() !== (row.eval_run_ref ?? ""))
      throw new Error("放量使用该版本已保存的评测引用；如需新引用，请重新走发布并验证");
    let action: Action;
    if (kind === "rollback") {
      if (row.status === "draft" || row.canary.percent === 0) throw new Error("草稿或 0% 预发布不能直接回滚为全量版本");
      action = { method: "POST", path: pathOf(row) + "/rollback",
        description: `回滚到 ${row.agent_id}@${row.version}，设为 100%，同 Agent 其他已发布版本将退役。` };
    } else {
      const body = kind === "publish"
        ? { ...revision, eval_run_ref: release.reference.trim() || null, ...(gate.value.mode === "flag" ? { eval_passed: release.developmentPass } : {}),
            canary_percent: percent, canary_allowlist: allowlist }
        : { ...revision, percent, allowlist, ...(gate.value.mode==='formal'||release.reference.trim().startsWith('quality:')?{eval_run_ref:release.reference.trim()||null}:{}) };
      action = { method: kind === "publish" ? "POST" : "PUT", path: pathOf(row) + (kind === "publish" ? "/publish" : "/canary"), body,
        description: `${kind === "publish" ? "发布" : "调整灰度"} ${row.agent_id}@${row.version} 至 ${percent}%，白名单 ${allowlist.length} 个主体。${percent === 0 ? "仅白名单预发布，不代表通过评测。" : "后端评测闸门仍是最终判定。"}` };
    }
    confirmationOrigin=document.activeElement instanceof HTMLElement?document.activeElement:null;
    pending.value = action;
    message.value = "";
  } catch (error) { messageError.value=true;message.value = String(error); }
}

async function confirmAction() {
 const action=pending.value;
 if(!action||busy.value||unresolved.value)return;
 await perform(async current=>{
  unresolved.value=action;observed.value=false;pending.value=null;
  try{await request(action.method,action.path,action.body);}
  catch(error){if(error instanceof LifecycleRequestError&&definiteLifecycleRejection(error.status))unresolved.value=null;throw error;}
  unresolved.value=null;emit('mutation-completed');
  try{await refresh(current);if(current===generation)message.value='操作成功，已刷新服务端状态；此页面不是生产部署入口。';}
  catch{if(current===generation)message.value='变更已获成功确认，但版本列表刷新失败；请只读刷新，不要重发变更。';}
 });
}
function beforeUnload(event:BeforeUnloadEvent){if(draftDirty.value||unresolved.value){event.preventDefault();event.returnValue='';}}
onBeforeRouteLeave(()=>!busy.value&&(!(draftDirty.value||unresolved.value)||window.confirm(unresolved.value?'变更结果尚未收口，确定离开并稍后核对服务端与审计？':'存在未保存草稿改动，确定离开？')));
onBeforeRouteUpdate((to,from)=>{
 // A parent may adopt a freshly read fork before synchronizing its URL. Only
 // that exact staged session may cross an embedded read; writes stay locked.
 if(props.embedded&&props.sessionId&&to.path===from.path&&to.query.session===props.sessionId&&!pending.value&&!unresolved.value&&(!busy.value||readOnlyBusy.value))return true;
 if(busy.value||pending.value||unresolved.value){messageError.value=true;message.value='当前读取或变更尚未收口，请先完成核对或取消待确认操作，再切换发布目标。';return false;}
 return discardDraft();
});

async function readRouteTarget(){
 generation+=1;
 qualityHintConsumed=false;returnedQualityHint.value=false;
 selected.value=null;gate.value=null;rows.value=[];listLoaded.value=false;
 comparisonAgent.value=beforeVersion.value=afterVersion.value='';
 resourceToken.value='';
 Object.assign(release,{reference:'',percent:100,allowlist:'',developmentPass:false});
 await load();
 if(props.releaseOnly&&props.agent){
  const row=rows.value.find(r=>r.agent_id===props.agent&&r.version===props.version);
  if(row)await inspect(row);
  else if(!messageError.value)message.value=props.embedded?'当前会话版本尚未保存或不可见；请先保存草稿并只读刷新。':'指定版本不可见或不存在，请从列表选择。';
 }
}
watch(()=>route.fullPath,()=>{if(!props.embedded)void readRouteTarget();},{flush:'post'});
watch(()=>props.evaluationReference,()=>{
 if(!props.embedded||busy.value||pending.value||unresolved.value)return;
 const row=selected.value;if(!row)return;
 const hint=qualityReleaseHint({agent:props.agent,version:props.version,quality_ref:props.evaluationReference},row.agent_id,row.version);
 if(!hint)return;
 qualityHintConsumed=true;release.reference=hint;returnedQualityHint.value=true;
 evaluation.value=null;evaluationBaseline.value=null;evaluationError.value='';structuralCheck.value=null;
 message.value='已填入此版本返回的质量引用，尚未核验；请显式只读重算后再放量。';
});

onBeforeUnmount(() => { clearEvaluationPrincipal();window.removeEventListener("storage",evaluationPrincipalIdentityCurrent);window.removeEventListener("focus",evaluationPrincipalIdentityCurrent);resourceToken.value=""; generation += 1; window.removeEventListener("beforeunload",beforeUnload); });
onMounted(async () => { window.addEventListener("storage",evaluationPrincipalIdentityCurrent);window.addEventListener("focus",evaluationPrincipalIdentityCurrent);window.addEventListener("beforeunload",beforeUnload); await readRouteTarget(); });
</script>

<template>
  <h2>{{ props.releaseOnly ? "发布与灰度" : "Agent 草稿、评测与发布" }}</h2>
  <p v-if="props.releaseOnly&&!props.embedded"><router-link class="button" to="/manage/lifecycle">批量发布、下线与管理变更</router-link></p>
  <p>仅本机功能。保存草稿不发布；发布／放量由服务端评测闸门最终裁决，不代表生产部署或外部验收。</p>
  <details v-if="!props.embedded" :open="!props.releaseOnly" class="identity-settings"><summary>工作身份与开发环境设置 · {{ op.tenant }} / {{ op.user }}</summary>
  <fieldset :disabled="(busy && !readOnlyBusy) || pending !== null || unresolved !== null">
    <legend>开发态身份（不是生产鉴权） · 当前 {{ op.tenant }} / {{ op.user }} / {{ op.role }}</legend>
    <form @submit.prevent="applyIdentity">
      <label>用户 <input v-model="identity.user" required maxlength="128" /></label>
      <label>角色 <select v-model="identity.role"><option v-for="role in ['USER','ADMIN','TENANT_ADMIN','PLATFORM_ADMIN']" :key="role">{{ role }}</option></select></label>
      <label>租户 <input v-model="identity.tenant" required maxlength="64" /></label>
      <button>应用开发身份</button>
    </form>
  </fieldset>
  </details>
  <p role="status" :class="{'release-error':messageError}" aria-live="polite">{{ message }}</p>
  <section v-if="unresolved" class="confirmation-panel" aria-label="写结果只读核对">
   <h3>变更结果尚未确认</h3><p>{{unresolved.description}}。本页已锁住后续写入，原请求不会重发。</p>
   <button :disabled="busy" @click="reconcileMutation">只读核对此次变更</button>
   <button v-if="observed" :disabled="busy" @click="closeObservedMutation">已核对当前状态，结束本次操作</button>
   <router-link to="/manage/audit">核对审计记录</router-link>
  </section>
  <p v-if="!canManage">当前角色仅可查看；保存、发布与灰度操作需要已有管理权限。切换开发身份不代表生产授权。</p>
  <p v-if="message" class="scope-note">保存或发布未得到明确成功结果时，先使用“刷新版本”只读核对服务端状态，再决定下一步；刷新不会重发变更。评测不足时补齐评测证据，不降低门槛。</p>
  <button :disabled="busy || pending !== null" @click="load">刷新版本</button>
  <template v-if="!props.releaseOnly">
  <fieldset v-if="canManage" :disabled="locked" aria-label="合成用例清单预览">
    <legend>合成用例清单 · 仅本页预览</legend>
    <p>固定工单、销售、经营分析用例。不保存数据集、不执行评测、不改变发布闸门；没有绑定Agent或取得数据访问权限。重载或切换身份将清空。</p>
    <label>合成场景 <select v-model="syntheticScenario"><option v-for="row in syntheticCatalogs" :key="row.scenario_id" :value="row.scenario_id">{{ row.scenario_id }}</option></select></label>
    <label v-for="row in syntheticCatalog.cases" :key="row.id"><input v-model="syntheticCases" type="checkbox" :value="row.id" />固定用例 {{ row.id }}</label>
    <button :disabled="!syntheticCases.length" @click="fillSyntheticSelection">生成预览清单</button>
    <label class="block">合成用例清单 JSON <textarea v-model="syntheticText" @input="clearSyntheticPreview" maxlength="16384" /></label>
    <button @click="validateSyntheticSelection">校验并预览清单</button>
    <p v-if="syntheticError" role="alert">{{ syntheticError }}</p>
    <section v-if="syntheticPreview" aria-label="合成清单校验结果">
      <p>校验通过 · {{ syntheticPreview.scenario_id }} · {{ syntheticPreview.catalog_revision }} · {{ syntheticPreview.case_ids.length }}条固定用例</p>
      <ul><li v-for="id in syntheticPreview.case_ids" :key="id">{{ id }}</li></ul>
      <p>仅结构校验通过，未执行用例，无评测通过率或发布证明。</p>
    </section>
  </fieldset>
  <SyntheticDatasetRegistry v-if="canManage" :key="JSON.stringify([op.user,op.role,op.tenant])" :proposal="syntheticPreview" />
  <fieldset :disabled="locked" aria-label="只读场景包导入">
    <legend>只读隔离场景包 · 工单 / 销售 / 经营</legend>
    <p>只导入本地草稿配置，不保存、不发布、不创建Run。仅适用于临时库、mock模型与工具替身；合成评测不是正式发布证据。</p>
    <button @click="scenarioText=ticketPackText;scenarioPreview=null">载入内置工单场景包</button>
    <button @click="scenarioText=salesPackText;scenarioPreview=null">载入内置销售场景包</button>
    <button @click="scenarioText=orderPackText;scenarioPreview=null">载入内置经营场景包</button>
    <label class="block">场景包 JSON <textarea v-model="scenarioText" @input="scenarioPreview=null" maxlength="16384" /></label>
    <button @click="validateScenario">校验场景包</button>
    <section v-if="scenarioPreview" aria-label="场景包预览"><p>{{scenarioPreview.scenario_id}} · mock · {{scenarioPreview.agent.config.tools.join(" / ")}} · {{scenarioPreview.cases.length}}条合成样例</p><p>将替换当前草稿的提示词、模型别名、Harness和config；Agent ID与版本保留。现有保存权限和发布闸门仍生效。</p><button @click="importScenario">确认填入草稿配置</button></section>
  </fieldset>
  <fieldset :disabled="locked">
    <legend>保存草稿（不发布）{{draftDirty?" · 有未保存改动":""}}</legend>
    <form @submit.prevent="saveDraft">
      <label>Agent ID <input v-model="draft.agent_id" required maxlength="64" /></label>
      <label>版本 <input v-model="draft.version" required maxlength="32" /></label>
      <label>模型别名 <input v-model="draft.model_alias" required maxlength="64" /></label>
      <label>Harness <input v-model="draft.harness" maxlength="32" /></label>
      <label class="block">系统提示词 <textarea v-model="draft.system_prompt" /></label>
      <AgentConfig v-model="draft.config" />
      <button>仅保存草稿</button>
    </form>
  </fieldset>
  </template>
  <div class="release-table-wrap" role="region" tabindex="0" aria-label="发布版本表，可横向滚动"><table border="1" cellpadding="6">
    <thead><tr><th>Agent</th><th>版本</th><th>状态</th><th>灰度</th><th>操作</th></tr></thead>
    <tbody><tr v-for="row in rows" :key="JSON.stringify([row.agent_id,row.version])">
      <td>{{ row.agent_id }}</td><td>{{ row.version }}</td><td>{{ row.status }}</td><td>{{ row.canary.percent }}%</td>
      <td><router-link v-if="props.releaseOnly" :to="{path:'/manage/builder',query:{agent:row.agent_id,version:row.version}}">{{ row.status === 'draft' ? '编辑草稿' : '复制为新草稿' }}</router-link><button v-else :disabled="locked" @click="editDraft(row)">{{ row.status === 'draft' ? '编辑草稿' : '复制为新草稿' }}</button>
        <button :disabled="locked" @click="inspect(row)">评测与发布</button>
        <router-link v-if="row.status === 'published'" :to="{ path: '/chat', query: { agent: row.agent_id } }">在工作台使用</router-link></td>
    </tr></tbody>
  </table></div>
  <p v-if="busy&&readOnlyBusy&&!rows.length" class="release-empty" role="status">正在读取当前授权版本…</p>
  <p v-else-if="!rows.length" class="release-empty">{{messageError?'版本未能读取，未保留旧版本或评测结果。请核对权限与服务状态后只读刷新。':listLoaded?'当前身份下没有可管理版本。创建草稿或切换到已有授权身份后再选择。':'尚未取得版本列表。请显式刷新，不会自动创建或发布。'}}</p>
  <section aria-label="草稿与发布双区">
    <h3>版本配置对比（只读）</h3>
    <p>先选择实际版本，再并排核对草稿与发布快照。版本状态以服务端记录为准，当前未保存编辑不会冒充已保存版本。</p>
    <label>对比 Agent <select v-model="comparisonAgent" :disabled="busy || pending !== null" @change="beforeVersion = afterVersion = ''"><option value="">请选择</option><option v-for="id in [...new Set(rows.map(row => row.agent_id))]" :key="id">{{ id }}</option></select></label>
    <label>基准版本 <select v-model="beforeVersion" aria-label="基准版本"><option value="">请选择</option><option v-for="row in comparisonRows" :key="row.version">{{ row.version }}</option></select></label>
    <label>目标版本 <select v-model="afterVersion" aria-label="目标版本"><option value="">请选择</option><option v-for="row in comparisonRows" :key="row.version">{{ row.version }}</option></select></label>
    <div class="snapshot-pair"><VersionSnapshotSummary :snapshot="comparisonBefore" title="基准快照" /><VersionSnapshotSummary :snapshot="comparisonAfter" title="目标快照" /></div>
    <p v-if="!props.releaseOnly&&draftDirty" class="unsaved-note" role="status">当前编辑有未保存改动；双区展示的仍是服务端已保存版本，保存后才会更新。</p>
    <p>比较人设、模型、Harness 与完整配置；不比较状态、灰度或评测引用，不修改任何快照。数组保留顺序。</p>
    <p v-if="comparison && !comparison.length">配置一致</p>
    <div v-if="comparison?.length" class="release-table-wrap" role="region" tabindex="0" aria-label="版本差异表，可横向滚动"><table border="1"><thead><tr><th>字段（JSON Pointer）</th><th>基准</th><th>目标</th></tr></thead><tbody><tr v-for="item in comparison" :key="item.path"><td>{{ item.path }}</td><td><pre>{{ item.before }}</pre></td><td><pre>{{ item.after }}</pre></td></tr></tbody></table></div>
  </section>
  <section v-if="selected" aria-label="评测与发布工作区">
    <h3 ref="evaluationHeading" tabindex="-1">{{ selected.agent_id }}@{{ selected.version }} · {{ selected.status }}</h3>
    <nav aria-label="评测流程导航">
      <a href="#evaluation-input">1. 核对引用</a> · <a href="#evaluation-result">2. 查看结果与对照</a> · <a href="#release-actions">3. 显式发布确认</a>
    </nav>
    <p>先核对当前 Agent 与版本，再读取已有评测证据；此页面不会执行模型评测。只读通过不等于已发布。</p>
    <p v-if="gate && gate.mode!=='formal'">闸门 {{ gate.mode }} · 最少 {{ gate.min_items }} 条 · 通过率至少 {{ Math.round(gate.min_pass_rate * 100) }}% · 数据集 {{ gate.datasets.join(', ') || '未配置' }}</p>
    <p v-if="gate?.mode === 'formal'">当前使用持久化质量报告；请从评测中心取得 quality: 引用，发布时重验版本、证据和阈值。</p>
    <section v-if="props.releaseOnly" class="mainline-guide" aria-label="首次评测与正式放量">
      <h4>先评测候选，再正式放量</h4><p>首次版本可设为0%并明确填写评测主体白名单，仅供评测账号执行正式 Run；这不代表质量通过，也不向其他用户放量。</p>
      <button type="button" :disabled="locked||!gate" @click="prepareEvaluationCandidate">清空旧引用并准备0%候选</button>
      <p>完成下方显式预发布后，使用当前用户身份试跑正式版本；从完成的 Run 进入评测中心固化、冻结和回归，取得报告后返回本页重新核验并调整灰度。</p>
      <template v-if="!locked"><router-link v-if="selected.status==='published'" :to="{path:'/manage/debug',query:{agent:selected.agent_id,version:selected.version}}">试跑此正式候选版本</router-link><span v-else>正式候选尚未发布，先完成0%白名单预发布。</span> · <router-link :to="{path:'/manage/evaluations',query:{agent:selected.agent_id,version:selected.version}}">前往此版本的评测中心</router-link></template>
      <p v-if="returnedQualityHint" role="status">返回的质量引用仅为此版本的待核验提示；未自动发布、执行回归或放量。</p>
    </section>
    <p v-if="gate?.mode === 'flag'">当前为开发 flag 模式，不会伪称 Langfuse 真实评测通过。</p>
    <section v-if="props.releaseOnly" class="panel" aria-label="当前本人评测白名单候选"><h4>核对本人作为评测主体</h4><p>使用本次终端令牌只读核对当前授权主体。不会根据页面用户名拼接主体，不自动加入白名单，也不授权执行或发布。</p><label>本次本人核对用户令牌<input v-model="evaluationPrincipalToken" type="password" autocomplete="off" :disabled="locked" /></label><button type="button" :disabled="locked||!evaluationPrincipalToken.trim()" @click="readEvaluationPrincipal">只读核对当前本人评测主体</button><p v-if="evaluationPrincipalError" role="alert">{{evaluationPrincipalError}}</p><p v-if="evaluationPrincipalNotice" role="status">{{evaluationPrincipalNotice}}</p><template v-if="evaluationPrincipal"><p>已核本人：<code>{{evaluationPrincipal.subject}}</code> · 租户 {{evaluationPrincipal.tenant_id}} · 当前目标 {{evaluationPrincipal.agent_id}} / {{evaluationPrincipal.version}}</p><p>来源：Runtime当前终端身份核验；选择不授予权限。</p><button type="button" :disabled="locked" @click="applyEvaluationPrincipal">将已核本人加入本次评测白名单</button></template></section>
    <section v-if="selected.config.synthetic_rag||(Array.isArray(selected.config.resource_mounts)&&selected.config.resource_mounts.length)||selectedGatewayTools" class="panel" aria-label="资源发布授权">
      <h4 v-if="selectedGatewayTools">本版本使用 selected 网关工具</h4><h4 v-else>本版本已绑定知识 / 数据资源</h4>
      <p v-if="selected.config.synthetic_rag">本版本包含固定RAG索引，发布前重新验证当前终端用户对该索引的访问许可。</p>
      <p v-if="selectedGatewayTools">发布 selected 工具版本需终审人授权令牌，按当前终端令牌重新验签与逐版本授权，运行时继续重验。</p>
      <p v-else>发布时按当前终端用户重新验签与逐版本授权，运行时继续重验。批次发布不代替本人的资源许可。</p>
      <label>资源发布用户令牌<input v-model="resourceToken" type="password" autocomplete="off" @input="pending=null" /></label>
      <p v-if="selectedGatewayTools&&!resourceToken.trim()" role="alert">selected工具发布需终审人授权：请填入终审人授权令牌后再发布或放量。</p>
      <p>仅本页内存保存，切换身份或离开页面清空，不写入配置与审计。</p>
    </section>
    <section v-if="props.releaseOnly" aria-label="发布机器检查项"><h4>发布检查项</h4><button :disabled="busy" @click="inspectStructure">读取配置结构检查</button><ReleaseChecklist :items="machineChecks" :digest="structuralCheck?.config_digest" /><p>本地结构检查不是真实模型评测证明。私有草稿调试样例也不自动当作正式评测通过证据。</p></section>
    <fieldset v-if="props.releaseOnly" :disabled="locked" aria-label="门户发布范围">
      <legend>门户发布范围 · 显式应用</legend><p v-if="visibilitySynced===false">当前环境仅保存Console范围记录，Runtime入口同步尚未启用；不能据此认为已限制调用权限。</p><p v-else-if="visibilitySynced">已启用Runtime新请求范围同步；已有Run的读取与续跑保持原授权，工具与数据权限另行校验。</p><p>以下为草稿中的发布意向，不代表服务端当前已生效范围。确认后对该 Agent 的全部版本生效；空列表可能放宽门户可见性，请核对。</p>
      <label>可见组织 / 部门<textarea v-model="visibility.groups" /></label><label>可见角色<textarea v-model="visibility.roles" /></label><label>指定用户白名单<textarea v-model="visibility.allowlist" /></label><button @click="prepareVisibility">预览应用门户范围</button>
    </fieldset>
    <fieldset :disabled="locked || !gate">
      <legend>发布／灰度参数</legend>
      <label id="evaluation-input" class="block">真实评测引用 <input v-model="release.reference" :placeholder="gate?.mode==='formal'?'quality:回归ID':'langfuse:dataset/run'" @input="evaluation = null; evaluationError = ''" /></label>
      <button @click="inspectEvaluation">只读重算评测结果</button>
      <label v-if="props.releaseOnly">灰度放量滑杆 <input v-model.number="release.percent" type="range" min="0" max="100" step="1" /></label><label>灰度比例 <input v-model.number="release.percent" type="number" min="0" max="100" step="1" required /></label>
      <label class="block">灰度白名单（每行或逗号分隔）<textarea v-model="release.allowlist" rows="3" /></label>
      <label v-if="gate?.mode === 'flag'"><input v-model="release.developmentPass" type="checkbox" />显式确认开发态评测通过（非真实评测验收）</label>
      <button id="release-actions" :disabled="publishEvidenceBlocked" @click="prepare('publish')">检查并发布</button>
      <button v-if="selected.status === 'published'" :disabled="evidenceBlocked&&release.percent>0" @click="prepare('canary')">检查并调整灰度</button>
      <button v-if="selected.status !== 'draft' && selected.canary.percent > 0" @click="prepare('rollback')">检查回滚</button>
    </fieldset>
    <div id="evaluation-result">
      <p v-if="evaluationError" role="alert">{{ evaluationError }}</p>
      <p v-else-if="!evaluation">{{ busy && readOnlyBusy ? '正在读取评测证据…' : '尚未读取当前引用的评测证据；发布资格未知，请显式只读重算。' }}</p>
    </div>
    <section v-if="evaluation" aria-label="评测结果只读视图">
      <h4>当前策略重算 · {{ evaluation.status }}</h4>
      <button :disabled="busy" @click="keepEvaluationBaseline">保留当前结果作只读对照</button>
      <section v-if="evaluationBaseline" aria-label="评测结果并排对照">
        <h4>同版本读取结果对照</h4>
        <p>仅当前页面内存快照，切换版本或应用身份后清空。两次读取可能来自不同引用、样本或策略；不能据此判断质量提升，也不是历史发布证明。</p>
        <div class="release-table-wrap" role="region" tabindex="0" aria-label="评测对照表，可横向滚动"><table><thead><tr><th>项目</th><th>保留结果</th><th>本次结果</th></tr></thead><tbody>
          <tr><th>引用</th><td>{{ evaluationBaseline.eval_run_ref ?? '未设置' }}</td><td>{{ evaluation.eval_run_ref ?? '未设置' }}</td></tr>
          <tr><th>状态</th><td>{{ evaluationBaseline.status }}</td><td>{{ evaluation.status }}</td></tr>
          <tr><th>通过 / 总条目</th><td>{{ evaluationBaseline.passed_items ?? '未知' }} / {{ evaluationBaseline.total_items ?? '未知' }}</td><td>{{ evaluation.passed_items ?? '未知' }} / {{ evaluation.total_items ?? '未知' }}</td></tr>
          <tr><th>来源</th><td>{{ evaluationBaseline.source }}</td><td>{{ evaluation.source }}</td></tr>
          <tr><th>策略：最少条目 / 最低通过率</th><td>{{ evaluationBaseline.policy.min_items }} / {{ evaluationBaseline.policy.min_pass_rate }}</td><td>{{ evaluation.policy.min_items }} / {{ evaluation.policy.min_pass_rate }}</td></tr>
          <tr><th>读取时间</th><td>{{ evaluationBaseline.checked_at }}</td><td>{{ evaluation.checked_at }}</td></tr>
          <tr><th>原因</th><td>{{ evaluationBaseline.reason ?? '无拒绝原因' }}</td><td>{{ evaluation.reason ?? '无拒绝原因' }}</td></tr>
        </tbody></table></div>
        <button @click="evaluationBaseline = null">清除对照结果</button>
      </section>
      <section aria-label="评测样本只读明细">
        <h4>本次读取的样本诊断</h4>
        <p>序号只在本次读取有效，不是数据集或Trace标识，不能跨读取关联。按数据集条目合并，所有关联评分通过才通过；不可核验仍计入原闸门分母，不作为通过，不改变发布规则。</p>
        <p v-if="evaluation.sample_details == null">样本明细不可用；来源、归属或扫描完整性未获核验，不能据此推断没有样本。</p>
        <template v-else>
          <p>完整读取 {{ evaluation.sample_details.length }} 条，汇总通过 {{ evaluation.passed_items ?? '未知' }} / {{ evaluation.total_items ?? '未知' }}；筛选仅影响展示，不改变汇总。</p>
          <label>样本判定筛选 <select v-model="sampleFilter"><option value="all">全部</option><option value="passed">通过</option><option value="not_passed">未通过</option><option value="not_verifiable">不可核验</option></select></label>
          <p v-if="!filteredSamples.length">当前筛选无样本</p>
          <div v-else class="release-table-wrap" role="region" tabindex="0" aria-label="评测样本表，可横向滚动"><table><thead><tr><th>本次序号</th><th>判定</th><th>未通过／拒收原因</th></tr></thead><tbody><tr v-for="row in visibleSamples" :key="row.sample_label"><td>{{ row.sample_label }}</td><td>{{ sampleVerdicts[row.verdict] ?? '未知' }}</td><td>{{ row.reasons.map(reason => sampleReasons[reason] ?? '未识别诊断，保持未知').join('；') || '无' }}</td></tr></tbody></table></div>
          <p>第 {{ samplePage + 1 }} 页 · 筛选后 {{ filteredSamples.length }} 条 · 每页20条</p>
          <button :disabled="samplePage === 0" @click="samplePage--">样本上一页</button>
          <button :disabled="(samplePage + 1) * 20 >= filteredSamples.length" @click="samplePage++">样本下一页</button>
        </template>
        <p>不提供提示词、输出、评分评论、真实样本标识或Trace跳转；仅当前内存展示，无导出或自动重读。</p>
      </section>
      <section aria-label="评测处理指引">
        <h4>{{ evaluation.status === 'passed' ? '核验通过后的下一步' : '发布前需要处理' }}</h4>
        <ol><li v-for="step in evaluationGuide" :key="step">{{ step }}</li></ol>
        <p>证据对应 {{ selected?.agent_id }}@{{ selected?.version }} 与下方引用；修改引用或切换身份清空结果。指引不会启动评测、调用模型或自动重发发布。</p>
      </section>
      <p>引用 {{ evaluation.eval_run_ref ?? '未设置' }} · 已保存引用 {{ evaluation.stored_eval_run_ref ?? '未设置' }}</p>
      <p>通过条目 {{ evaluation.passed_items ?? '未知' }} / 总条目 {{ evaluation.total_items ?? '未知' }} · 通过率 {{ evaluation.pass_rate === null ? '未知' : `${(evaluation.pass_rate * 100).toFixed(1)}%` }}</p>
      <p>重算策略：{{ evaluation.policy.mode }} · 最少 {{ evaluation.policy.min_items }} 条 · 通过率至少 {{ (evaluation.policy.min_pass_rate * 100).toFixed(1) }}% · 来源 {{ evaluation.source }}</p>
      <p>读取时间 {{ evaluation.checked_at }} · {{ evaluation.reason ?? (evaluation.status === 'passed' ? '当前策略重算通过' : '未提供原因，不能据此判断通过') }}</p>
      <p>只读结果不是历史发布证明、不会发布／放量；实际变更仍须确认并由服务端重新执行发布闸门。开发 flag 不提供真实评测统计，缺失数据不补零。</p>
    </section>
    <QualityAdmissionDenials :operator="op" :agent-id="selected.agent_id" :version="selected.version" :blocked="busy" />
  </section>
  <p v-if="props.releaseOnly&&!props.embedded"><router-link to="/manage/audit">查看发布与范围变更审计</router-link> · <router-link to="/manage/approvals">进入高风险工具审批中心</router-link></p>
  <section v-if="pending" role="alertdialog" aria-modal="false" aria-label="确认发布变更" class="confirmation-panel" tabindex="-1" ref="confirmationPanel" @keydown.esc.prevent="!busy&&(pending=null)">
    <h3>确认变更</h3><p>{{ pending.description }}</p>
    <pre>{{ JSON.stringify(pending.body ?? {}, null, 2) }}</pre>
    <button :disabled="busy" @click="confirmAction">确认执行上述变更</button>
    <button :disabled="busy" @click="pending = null">取消变更</button>
  </section>
</template>
<style scoped>
fieldset { margin: 16px 0; }
label { display: inline-block; margin: 6px; }
.block { display: block; }
.block input, textarea { width: 95%; }
button { margin: 4px; }
table { width: 100%; border-collapse: collapse; }
pre { overflow-wrap: anywhere; white-space: pre-wrap; }
.release-table-wrap{max-width:100%;overflow:auto;margin:16px 0;border:1px solid var(--border,#dce0de);border-radius:6px}.release-table-wrap:focus-visible{outline:2px solid var(--accent,#315e58);outline-offset:3px}.release-table-wrap table{margin:0;min-width:560px}.release-table-wrap td,.release-table-wrap th{overflow-wrap:anywhere;vertical-align:top}.release-table-wrap pre{min-width:110px;max-width:360px;margin:0;font-size:11px}.snapshot-pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;margin:18px 0}.release-empty{padding:20px;background:#f7f9f7;border:1px dashed var(--border,#dce0de);border-radius:6px;color:#65766a}.unsaved-note{border-left:3px solid #b57a21}.release-error{background:#fff4e8!important;color:#81471e!important;border-left:3px solid #bd6a2d}.confirmation-panel button:focus-visible{outline:3px solid #93b4ff;outline-offset:3px}
@media(max-width:800px){.snapshot-pair{grid-template-columns:minmax(0,1fr)}fieldset{min-width:0;padding:16px}label{max-width:100%;margin:6px 0}.block input,textarea{width:100%}section>nav{line-height:2}.release-table-wrap{margin:12px 0}}
</style>
