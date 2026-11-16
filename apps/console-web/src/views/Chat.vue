<script setup lang="ts">
import RagSources from "../components/RagSources.vue";
import {ragEvidence} from "../rag-agent-flow";
import {runQualityHandoff} from "../run-quality-handoff";
import {requestContextEvidence} from "../request-context";
import { computed, inject, nextTick, onBeforeUnmount, reactive, ref, watch } from "vue";
import {approvalInboxPage, type ApprovalInboxRow} from "../approval-inbox";
import {approvalHistoryPage,expiryObserved,visibleUsage,type ExpiryPending} from "../approval-surface";
import {persistedPreview,pendingDeadline} from "../approval-evidence";
import { useRoute } from "vue-router";
import { useDemoTokens } from "../demo-token";
import TaskGuide from "../components/TaskGuide.vue";
import RunOutcome from "../components/RunOutcome.vue";
import ContextMeter from "../components/ContextMeter.vue";
import { eventStage, runHint, agentHint } from "../run-outcome";
import { demoContextKey } from "../demo-context";
import { answerValue, RuntimeRequestError, RuntimeRunClient, workbenchCards, type SyntheticAttachment, type AttachmentStatus, type ApprovalCard, type WorkbenchEvent, type WorkbenchRun, type WorkbenchIdentity, type WriteAttempt } from "@ai-platform/sdk-web/run-client";

const approvalHistory=ref<{run_id:string;call_id:string;outcome:string;at:string}[]>([]),historyCursor=ref<string|null>(null),approvalClock=ref(Date.now());
const approvalTimer=setInterval(()=>{approvalClock.value=Date.now();},1000);
function waitSeconds(card:ApprovalCard){const deadline=pendingDeadline(events.value,card.call_id,card.params_hash);return deadline?Math.max(0,Math.ceil((Date.parse(deadline)-approvalClock.value)/1000)):null;}
const historyLoaded=ref(false),expiryPending=ref<ExpiryPending|null>(null);
async function approvalRead(path:string,current:number,controller:AbortController){
 let response:Response;try{response=await fetch(path,{headers:{...credentials.value},cache:'no-store',redirect:'error',signal:controller.signal});}
 catch{throw new RuntimeRequestError('审批读取中断或超时；未获得新证据，请显式重新读取。',0);}
 if(current!==generation)throw new DOMException('身份已改变','AbortError');
 if(!response.ok)throw new RuntimeRequestError(`审批读取失败 HTTP ${response.status}；旧私密记录已清理，请核对身份和授权。`,response.status);
 try{return await response.json();}catch{throw new RuntimeRequestError('审批读取响应不可核验；未获得新证据。',response.status);}
}
async function openApprovalHistoryRun(id:string){
 if(!applied.value||busy.value||checking.value)return;
 runId.value=id;
 await perform(refresh);
}
async function loadApprovalHistory(next=false){
 if(!applied.value||busy.value)return;const current=generation,cursor=next?historyCursor.value:null;
 approvalHistory.value=[];historyCursor.value=null;historyLoaded.value=false;
 await perform(async()=>{const q=new URLSearchParams({limit:'20'});if(cursor)q.set('cursor',cursor);const controller=new AbortController();readController=controller;reading.value=true;const deadline=setTimeout(()=>controller.abort(),15000);
  try{const result=approvalHistoryPage(await approvalRead('/v1/approvals/history?'+q,current,controller),cursor);if(current===generation){approvalHistory.value=result.items;historyCursor.value=result.next_cursor;historyLoaded.value=true;}}
  finally{clearTimeout(deadline);if(current===generation&&readController===controller){readController=null;reading.value=false;}}
 });
}
async function expireApproval(){
 if(!run.value||!verified.value||busy.value||writeBlocked.value||!window.confirm('仅在服务端确认全部待批调用已到期时终结此Run，不执行工具。确定提交一次？'))return;
 const current=generation,id=run.value.run_id,seq=run.value.last_seq;
 expiryPending.value={run_id:id,last_seq:seq,scope_id:verified.value.scope_id,subject:verified.value.subject,calls:cards.value.approvals.map(card=>({call_id:card.call_id,params_hash:card.params_hash}))};
 await perform(async()=>{const controller=new AbortController(),deadline=setTimeout(()=>controller.abort(),15000);
  try{let response:Response;try{response=await fetch('/v1/approvals/'+encodeURIComponent(id)+'/expire',{method:'POST',headers:{...credentials.value,'Content-Type':'application/json'},body:JSON.stringify({expected_last_seq:seq}),cache:'no-store',redirect:'error',signal:controller.signal});}
   catch{throw new RuntimeRequestError('审批到期收口结果未知；只读核对原Run，不得重新提交。',0);}
   if(current!==generation)return;
   if(!response.ok){if([401,403,404,422].includes(response.status))expiryPending.value=null;throw new RuntimeRequestError(`审批到期收口 HTTP ${response.status}；请只读核对原Run，未确认时不重投。`,response.status);}
   let result;try{result=await response.json();}catch{throw new RuntimeRequestError('审批到期收口响应不可核验；保持写锁并只读核对。',response.status);}
   if(result.run_id!==id||result.state!=='failed'||result.outcome!=='expired')throw new RuntimeRequestError('审批到期收口回执范围不匹配；保持写锁并只读核对。',response.status);
   expiryPending.value=null;await refresh();message.value='服务端已确认审批到期收口；本次未执行工具。';
  }finally{clearTimeout(deadline);}
 });
}
function confirmExpiryObservation(){if(busy.value||!expiryReadable.value||!expiryObserved(expiryPending.value,run.value,events.value,verified.value?.scope_id))return;expiryPending.value=null;message.value='已核对原审批到期事件并显式结束等待；未重新发送到期收口请求。';}
const queueRows = ref<ApprovalInboxRow[]>([]), queueNext = ref<string | null>(null), queueLoaded = ref(false);
async function loadApprovalQueue(next = false) {
 if (!applied.value || busy.value) return;
 const current = generation; const cursor = next ? queueNext.value : null;
 queueRows.value = []; queueNext.value = null; queueLoaded.value = false;
 await perform(async () => {
  const query = new URLSearchParams({ limit: "20" }); if (cursor) query.set("cursor", cursor);
  const controller = new AbortController(); readController = controller; reading.value = true; const deadline=setTimeout(()=>controller.abort(),15000);
  try {
   const result = approvalInboxPage(await approvalRead(`/v1/approvals?${query}`,current,controller), cursor); if (current !== generation) return;
   queueRows.value = result.items; queueNext.value = result.next_cursor; queueLoaded.value = true;
  } finally { clearTimeout(deadline); if (current === generation && readController === controller) { readController = null; reading.value = false; } }
 });
}
const debugUsage = computed(() => run.value ? visibleUsage(events.value,run.value.last_seq) : null);
function navigateSection(id: string) { const section = document.getElementById(id); section?.scrollIntoView({ block: "start" }); section?.focus({ preventScroll: true }); }

const props = defineProps<{ studioMode?: "debug" | "approval"; businessTask?: {agent:string;text:string;title:string}; isolatedQueryText?: string; isolatedCountText?: string; isolatedGroupsText?: string; isolatedCompareText?: string; isolatedAmountCompareText?: string; portalAgent?: string; portalTokenProvider?: () => Promise<string> }>();
const route = useRoute();
const linkedAgent = computed(() => agentHint(route?.query.agent));
const linkedRun = computed(() => runHint(route?.query.run));
const development = import.meta.env.DEV && !props.portalTokenProvider;
async function applyPortal() {
  if (!props.portalTokenProvider || busy.value) return;
  identity.mode = "token"; identity.token = ""; apply();
  message.value = "正在读取门户身份，旧身份和数据已清空；尚未允许新写。";
  const current = generation;
  try {
    const token = await props.portalTokenProvider();
    if (current !== generation) return;
    identity.mode = "token"; identity.token = token; apply();
    agent.value = props.portalAgent ?? "";
  } catch {
    if (current === generation) message.value = "门户身份读取失败，请重新登录后显式应用；未发送业务写。";
  }
}
const demo = inject(demoContextKey, null);
const identity = reactive({ mode: "token", token: "", subject: "human:alice", tenant: "default" });
// 本地隔离演示：预填演示主体令牌（仍需点“应用身份并清空旧数据”，不自动应用、不写存储）。
useDemoTokens(computed({ get: () => identity.token, set: (value: string) => { identity.token = value; } }));
const credentials = ref<Record<string, string>>({});
const applied = ref(false), busy = ref(false), uncertain = ref(false), authorizationLost=ref(false);
const activeIdentity = ref("");
const reading = ref(false);
const ledgerReady = ref(false), checking = ref(false), tokenMode = ref(false);
const verified = ref<WorkbenchIdentity | null>(null), activeAttempt = ref<WriteAttempt | null>(null), ackPreview = ref<WriteAttempt | null>(null);
const expectedAttempt = ref(""), expectedRun = ref("");
const expectedAction = ref<WriteAttempt["action"] | null>(null), expectedApproval = ref<{ call_id: string; params_hash?: string } | null>(null);
const closedFeedback = ref<WriteAttempt | null>(null);
const executionAnswer = ref("");
const feedbackScore = ref(1), feedbackRevision = ref<number | null>(null);
const expectedFeedback = ref<{ score: number; score_revision: number } | null>(null);
const executionCreate = ref(""), expectedCreateAgent = ref("");
const expiryReadable=computed(()=>applied.value&&tokenMode.value&&ledgerReady.value&&!authorizationLost.value&&verified.value?.scope_id===expiryPending.value?.scope_id);
const writeBlocked = computed(() => uncertain.value || expiryPending.value!==null || !ledgerReady.value || activeAttempt.value !== null);
let ledgerController: AbortController | null = null;
const following = ref(false), followedEvents = ref<WorkbenchEvent[]>([]), followRun = ref(""), followCursor = ref(0);
let readController: AbortController | null = null;
const agent = ref(props.businessTask?.agent ?? props.portalAgent ?? "demo"), text = ref(""), runId = ref(""), answer = ref("");
const history = ref<WorkbenchRun[]>([]), nextHistory = ref<string | null>(null);
const conversationId = ref(""), conversationIds = ref<string[]>([]), selectedHistory = ref<string[]>([]);
const conversationHistory = ref<{ run_id: string; state: string; selectable: boolean }[]>([]);
const attachments = ref<SyntheticAttachment[]>([]), attachmentStatuses = ref<AttachmentStatus[]>([]), registeredAttachments = ref<AttachmentStatus[]>([]);
const attachmentMessage = ref(""), attachmentLoading = ref(false), attachmentInvalid = ref(false);
let attachmentGeneration = 0;
watch(() => activeAttempt.value?.attempt_id, () => { registeredAttachments.value = []; }, { flush: "sync" });
function attachmentReason(reason: string | null | undefined) {
  return ({ INVALID_UTF8: "不是有效UTF-8", TXT_FILENAME_REQUIRED: "文件名必须为txt且不能含路径", TOO_LARGE: "超过1MiB",
    SYNTHETIC_REJECTED: "合成扫描拒绝", SCANNER_UNAVAILABLE: "合成扫描不可用" } as Record<string, string>)[reason ?? ""] ?? "";
}
const attachmentsReady = computed(() => !attachmentLoading.value && !attachmentInvalid.value && attachments.value.length === attachmentStatuses.value.length && attachmentStatuses.value.every(item => item.status === "passed"));
function clearAttachments() { attachmentInvalid.value = false; attachmentGeneration++; attachments.value = []; attachmentStatuses.value = []; registeredAttachments.value = []; attachmentMessage.value = ""; attachmentLoading.value = false; }
watch(conversationId, clearAttachments, { flush: "sync" });
async function chooseAttachments(event: Event) {
  clearAttachments();
  const input = event.target as HTMLInputElement, files = [...(input.files ?? [])]; input.value = "";
  if (!files.length) return;
  if (files.length > 3 || files.some(file => !file.name.endsWith(".txt") || file.size > 1048576)) { attachmentInvalid.value = true; attachmentMessage.value = "仅允许最多3个合成txt附件，每个不超过1MiB。"; return; }
  const current = generation, revision = attachmentGeneration; attachmentLoading.value = true;
  try {
    const loaded = await Promise.all(files.map(async file => ({ name: file.name, text: new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer()) })));
    if (current !== generation || revision !== attachmentGeneration) return;
    attachments.value = loaded; attachmentMessage.value = "待扫描：内容仅在内存中，尚未登记。";
  } catch { if (current === generation && revision === attachmentGeneration) { attachmentInvalid.value = true; attachmentMessage.value = "附件必须为有效UTF-8文本；未登记。"; } }
  finally { if (current === generation && revision === attachmentGeneration) attachmentLoading.value = false; }
}
async function scanAttachments() {
  if (!verified.value || attachmentLoading.value || !attachments.value.length) return;
  const current = generation, revision = ++attachmentGeneration, scope = verified.value.scope_id;
  attachmentLoading.value = true; attachmentStatuses.value = []; attachmentMessage.value = "正在运行合成扫描替身…";
  try {
    const rows = await client.previewAttachments(attachments.value, scope);
    if (current !== generation || revision !== attachmentGeneration) return;
    attachmentStatuses.value = rows;
    attachmentMessage.value = rows.every(item => item.status === "passed") ? "合成扫描通过；登记时服务端仍会重新扫描并绑定内容。" : "扫描失败：请移除或更换附件后重新扫描；未登记。";
  } catch { if (current === generation && revision === attachmentGeneration) attachmentMessage.value = "扫描不可用或响应不匹配；未登记，不自动重试。"; }
  finally { if (current === generation && revision === attachmentGeneration) attachmentLoading.value = false; }
}
async function readRegisteredAttachments() {
  const row = activeAttempt.value, current = generation; registeredAttachments.value = [];
  if (!row || row.action !== "create") return;
  await perform(async () => { const items = await client.registeredAttachments(row); if (current === generation && activeAttempt.value?.fingerprint === row.fingerprint) registeredAttachments.value = items; });
}
const conversationNext = ref<string | null>(null), historyNext = ref<string | null>(null);
const conversationPageNumber = ref(0), historyPageNumber = ref(0);
const conversationPageReady = ref(false), historyPageReady = ref(false);
let conversationGeneration = 0;
function newConversation() { clearConversations(); conversationId.value = crypto.randomUUID(); }
function resetConversationHistory() { conversationGeneration++; selectedHistory.value = []; conversationHistory.value = []; historyNext.value = null; historyPageNumber.value = 0; historyPageReady.value = false; }
function clearConversations() { clearAttachments(); resetConversationHistory(); conversationId.value = ""; conversationIds.value = []; conversationNext.value = null; conversationPageNumber.value = 0; conversationPageReady.value = false; }
watch(agent, clearConversations, { flush: "sync" });
watch(conversationId, resetConversationHistory, { flush: "sync" });
async function readConversations(detail = false, next = false) {
  if (!verified.value || busy.value) return;
  const scope = verified.value.scope_id, selectedAgent = agent.value, id = conversationId.value;
  const cursor = next ? (detail ? historyNext.value : conversationNext.value) : null;
  if (next && cursor === null) return;
  const page = next ? (detail ? historyPageNumber.value : conversationPageNumber.value) + 1 : 1;
  const current = generation, revision = ++conversationGeneration;
  selectedHistory.value = []; conversationHistory.value = []; historyNext.value = null; historyPageReady.value = false;
  if (!detail) { conversationIds.value = []; conversationNext.value = null; conversationPageReady.value = false; }
  await perform(async () => {
    if (detail) {
      const result = await client.conversationPage(id, selectedAgent, scope, cursor);
      if (current !== generation || revision !== conversationGeneration) return;
      conversationHistory.value = result.items; historyNext.value = result.next_cursor; historyPageNumber.value = page; historyPageReady.value = true;
    } else {
      const result = await client.conversationsPage(selectedAgent, scope, cursor);
      if (current !== generation || revision !== conversationGeneration) return;
      conversationIds.value = result.items; conversationNext.value = result.next_cursor; conversationPageNumber.value = page; conversationPageReady.value = true;
    }
  });
}
async function loadHistory(next = false) {
  if (!props.portalTokenProvider || !verified.value) return;
  const subject = verified.value.subject, selectedAgent = agent.value, current = generation;
  const cursor = next ? nextHistory.value : null;
  await perform(async () => {
    history.value = []; nextHistory.value = null;
    const controller = new AbortController(); readController = controller; reading.value = true;
    try {
      const page = await client.listOwnRuns(selectedAgent, subject, cursor, controller.signal);
      if (current !== generation) return;
      history.value = page.items; nextHistory.value = page.next_cursor;
      message.value = "已读取本人当前 Agent 的 Run 记录；不是多轮会话，不包含他人审批收件箱。";
    } finally { if (readController === controller) { readController = null; reading.value = false; } }
  });
}
const run = ref<WorkbenchRun | null>(null), events = ref<WorkbenchEvent[]>([]), message = ref(""),operationError=ref(false);
const contextEvidence=computed(()=>requestContextEvidence(events.value));
const contextBudget=computed(()=>contextEvidence.value.budget);
const contextMeter=computed(()=>contextEvidence.value.meter);
const confirmation = ref<{ card: ApprovalCard; approve: boolean } | null>(null);
const decisionRegion=ref<HTMLElement|null>(null);let decisionTrigger:HTMLElement|null=null;
function previewDecision(card:ApprovalCard,approve:boolean,event:Event){decisionTrigger=event.currentTarget as HTMLElement;confirmation.value={card,approve};void nextTick(()=>decisionRegion.value?.focus());}
function closeDecision(){if(busy.value)return;confirmation.value=null;void nextTick(()=>decisionTrigger?.focus());}

const cards = computed(() => run.value ? workbenchCards(run.value, events.value) : { approvals: [], input: null });
const responses = computed(() => events.value.filter(event => event.type === "model.response" && typeof event.payload.text === "string"));
const client = new RuntimeRunClient(async () => ({ ...credentials.value }));
let generation = 0;
const qualityReadScope=ref(false);let qualityReadEpoch=0;
function invalidateQualityHandoff(){qualityReadScope.value=false;qualityReadEpoch++;}
const ragSources=computed(()=>ragEvidence(events.value,qualityReadScope.value&&applied.value&&!busy.value));
const generatedRagAnswer=computed(()=>{
 if(!ragSources.value?.generation||run.value?.state!=='completed')return undefined;
 const final=events.value.filter(event=>event.type==='model.response');
 return final.length===1&&typeof final[0]?.payload.text==='string'?final[0].payload.text:undefined;
});
const qualityHandoff=computed(()=>runQualityHandoff(run.value,events.value,qualityReadScope.value&&applied.value&&tokenMode.value&&!authorizationLost.value&&!busy.value&&!reading.value&&!writeBlocked.value&&verified.value?.subject===run.value?.subject,runId.value.trim()));
watch(()=>route?.fullPath,invalidateQualityHandoff,{flush:"sync"});
watch([()=>identity.mode,()=>identity.token,()=>identity.subject,()=>identity.tenant,agent],invalidateQualityHandoff,{flush:"sync"});
function clear() { invalidateQualityHandoff();approvalHistory.value=[];historyCursor.value=null;historyLoaded.value=false;queueRows.value = []; queueNext.value = null; queueLoaded.value = false; feedbackRevision.value = null; run.value = null; events.value = []; answer.value = ""; confirmation.value = null; }
function resetFollow() { followedEvents.value = []; followRun.value = ""; followCursor.value = 0; }
watch(runId, () => { clear(); resetFollow(); }, { flush: "sync" });
watch(runId, value => { if (demo && value) demo.run.value = value; }, { flush: "sync" });
function applyDemo() {
  if (!demo || busy.value) return;
  const selectedRun = demo.run.value;
  identity.mode = "token"; identity.token = demo.token(); apply();
  if (applied.value) { agent.value = demo.agent.value; runId.value = selectedRun; }
}
function apply() {
  operationError.value=false; authorizationLost.value=true;
  if (following.value) stopReading();
  if (busy.value) return;
  clearConversations();
  history.value = []; nextHistory.value = null;
  generation++; closedFeedback.value = null; ledgerController?.abort(); ledgerController = null; checking.value = false;
  ledgerReady.value = false; verified.value = null; activeAttempt.value = null; ackPreview.value = null; expectedAttempt.value = ""; expectedRun.value = ""; expectedAction.value = null; expectedApproval.value = null;
  expectedFeedback.value = null; clear(); executionAnswer.value = ""; executionCreate.value = ""; expectedCreateAgent.value = ""; resetFollow(); credentials.value = {}; applied.value = false; runId.value = ""; text.value = "";
  if (identity.mode === "token" && identity.token.trim()) credentials.value = { Authorization: `Bearer ${identity.token.trim()}` };
  else if (identity.mode === "dev" && development && identity.subject.trim() && identity.tenant.trim()) {
    credentials.value = { "X-AI-Subject": identity.subject.trim(), "X-AI-Tenant": identity.tenant.trim() };
  } else { message.value = "请提供用户令牌或本机开发身份。"; return; }
  identity.token = ""; applied.value = true;
  tokenMode.value = identity.mode === "token";
  activeIdentity.value = identity.mode === "dev" ? `${identity.tenant} / ${identity.subject}` : "用户 Bearer 令牌（按服务端验签确定身份）";
  message.value = "身份已应用，旧 Run 与卡片已清空；令牌仅当前页面内存保存。未知写请求锁定不会因切换身份解除。";
  if (tokenMode.value) void checkLedger();
  else message.value = "开发身份仅允许只读定位；新写需要服务端验签用户身份与权威账本。";
}
async function checkLedger(): Promise<boolean> {
  if (!applied.value || !tokenMode.value) return false;
  const current = generation, previous = activeAttempt.value, scope = verified.value?.scope_id;
  ledgerController?.abort();
  const controller = new AbortController(); ledgerController = controller;
  ledgerReady.value = false; checking.value = true; ackPreview.value = null; closedFeedback.value = null;
  try {
    const result = await client.ledger(controller.signal);
    if (current !== generation || ledgerController !== controller) return false;
    if (!result.active && previous?.action === "feedback" && previous.scope_id === result.identity.scope_id) {
      const proof = await client.feedbackReceipt(previous.attempt_id, result.identity.scope_id, controller.signal);
      if (current !== generation || ledgerController !== controller) return false;
      if (proof.acknowledged && proof.status === "OBSERVED" && proof.run_id === previous.run_id && proof.request_seq === previous.request_seq
        && proof.fingerprint === previous.fingerprint && proof.score === previous.score && proof.score_revision === previous.score_revision
        && proof.payload_hash === previous.payload_hash && proof.revision > previous.revision) {
        verified.value = result.identity; closedFeedback.value = proof;
        message.value = "已读取本人已收口反馈的精确回执；仍保持锁定，须显式只读确认，不再执行ACK。";
        return false;
      }
    }
    if ((scope && result.identity.scope_id !== scope) || (previous && (!result.active || result.active.attempt_id !== previous.attempt_id))
      || (expectedAttempt.value && (result.active?.attempt_id !== expectedAttempt.value || (expectedRun.value ? result.active.run_id !== expectedRun.value : expectedAction.value !== "create")
        || result.active.action !== expectedAction.value || (expectedApproval.value && (result.active.call_id !== expectedApproval.value.call_id || result.active.params_hash !== expectedApproval.value.params_hash))))
      || (expectedFeedback.value && (result.active?.score !== expectedFeedback.value.score || result.active?.score_revision !== expectedFeedback.value.score_revision))
      || (expectedCreateAgent.value && result.active?.create_agent !== expectedCreateAgent.value)
      || (previous && result.active && (result.active.run_id !== previous.run_id || result.active.request_seq !== previous.request_seq
        || result.active.action !== previous.action || result.active.call_id !== previous.call_id || result.active.params_hash !== previous.params_hash || result.active.value_hmac !== previous.value_hmac
        || result.active.create_agent !== previous.create_agent || result.active.create_version !== previous.create_version || result.active.create_model !== previous.create_model
        || result.active.create_snapshot !== previous.create_snapshot || result.active.create_reason !== previous.create_reason
        || result.active.fingerprint !== previous.fingerprint || result.active.revision < previous.revision
        || result.active.score !== previous.score || result.active.score_revision !== previous.score_revision || result.active.payload_hash !== previous.payload_hash
        || (previous.action === "feedback" ? ["PREPARED", "PENDING_OBSERVATION", "OBSERVED"].indexOf(result.active.status) < ["PREPARED", "PENDING_OBSERVATION", "OBSERVED"].indexOf(previous.status)
          : previous.status !== "PREPARED" && (result.active.status !== previous.status || result.active.evidence_seq !== previous.evidence_seq || result.active.rejection !== previous.rejection))))) {
      throw new Error("账本与已知未决记录冲突，保持写锁，不以空列表解锁。");
    }
    verified.value = result.identity; activeAttempt.value = result.active; ledgerReady.value = true; authorizationLost.value=false;
    message.value = result.active ? "已恢复服务端活动账本；终结回执不会自动解除写锁。" : "验签身份与账本读取完成；令牌仅在内存保存。";
    return result.active === null;
  } catch (failure) {
    if (current === generation && ledgerController === controller) {authorizationLost.value=true;operationError.value=true;message.value = String(failure);}
    return false;
  } finally { if (ledgerController === controller) { checking.value = false; ledgerController = null; } }
}
async function preflight() {
  if (!await checkLedger() || uncertain.value) throw new Error("新写已锁定；请只读核对当前主体账本。");
}
async function ledgerAction(action: () => Promise<void>) {
  if (busy.value || checking.value || !applied.value || !tokenMode.value || uncertain.value) return;
  const current = generation; busy.value = true; ackPreview.value = null; operationError.value=false;
  try { await action(); }
  catch (failure) { if (current === generation) {
    if (failure instanceof RuntimeRequestError && [401, 403, 404].includes(failure.status)) {clear();authorizationLost.value=true;}
    ledgerReady.value = false; operationError.value=true; message.value = `${String(failure)} 请只读核对账本；不得重发或自动解锁。`;
  } }
  finally { if (current === generation) busy.value = false; }
}
async function settle(acknowledge = false) {
  const row = acknowledge ? ackPreview.value : activeAttempt.value;
  if (!row || row.scope_id !== verified.value?.scope_id || !ledgerReady.value) return;
  let value: unknown;
  if (row.action === "create" && !acknowledge) {
    if (!executionCreate.value.trim()) { message.value = "请填写登记时的原始消息；尚未发送写请求。"; return; }
    value = executionCreate.value;
  }
  if (row.action === "answer" && !acknowledge) {
    try { value = JSON.parse(executionAnswer.value); }
    catch { message.value = "请填写登记时的原始 JSON 回答（字符串需引号）；尚未发送写请求。"; return; }
  }
  await ledgerAction(async () => {
    const current = generation;
    executionAnswer.value = ""; executionCreate.value = "";
    const receipt = await client.settleAttempt(row, acknowledge, value);
    if (current !== generation) return;
    activeAttempt.value = acknowledge ? null : receipt;
    if (acknowledge) { expectedAttempt.value = ""; expectedRun.value = ""; expectedAction.value = null; expectedApproval.value = null; expectedCreateAgent.value = ""; expectedFeedback.value = null; ledgerReady.value = false; await checkLedger(); }
    else {
      message.value = receipt.status === "PENDING_OBSERVATION" ? "反馈发送结果仍待只读对账；禁止重发，仍冻结全部新写。" : "已取得终结回执；仍冻结新写，须由原操作者显式确认收口。";
      if (receipt.action === "create" && receipt.status === "COMMITTED") { runId.value = receipt.run_id; await refresh(); }
    }
  });
}
async function confirmClosedFeedback() {
  if (busy.value || checking.value || !closedFeedback.value || closedFeedback.value.scope_id !== verified.value?.scope_id) return;
  closedFeedback.value = null; activeAttempt.value = null; expectedAttempt.value = ""; expectedRun.value = "";
  expectedAction.value = null; expectedApproval.value = null; expectedFeedback.value = null; expectedCreateAgent.value = "";
  ledgerReady.value = false;
  await checkLedger();
}
async function readFeedbackHead() {
  await perform(async () => {
    if (!run.value || !verified.value) return;
    const current = generation, id = run.value.run_id, scope = verified.value.scope_id;
    const controller = new AbortController(); readController = controller; reading.value = true;
    feedbackRevision.value = null;
    try {
      const revision = await client.feedbackHead(id, scope, controller.signal);
      if (current === generation && run.value?.run_id === id && verified.value?.scope_id === scope) feedbackRevision.value = revision;
    } finally { if (readController === controller) { readController = null; reading.value = false; } }
  });
}
async function registerFeedback() {
  if (!run.value || feedbackRevision.value === null || writeBlocked.value) return;
  const id = run.value.run_id, score = feedbackScore.value, revision = feedbackRevision.value;
  await ledgerAction(async () => {
    await preflight(); const current = generation;
    expectedAttempt.value = crypto.randomUUID(); expectedRun.value = id; expectedAction.value = "feedback";
    expectedApproval.value = null; expectedCreateAgent.value = ""; expectedFeedback.value = { score, score_revision: revision + 1 };
    const prepared = await client.prepareFeedback(id, score, revision, verified.value!.scope_id, expectedAttempt.value);
    if (current === generation) { activeAttempt.value = prepared; feedbackRevision.value = null; message.value = "反馈已登记，尚未发送；请核对分值与修订后显式执行一次。"; }
  });
}
async function reconcileFeedback() {
  const row = activeAttempt.value;
  if (!row || row.action !== "feedback" || row.status !== "PENDING_OBSERVATION" || !ledgerReady.value) return;
  await ledgerAction(async () => {
    const current = generation;
    const result = await client.feedbackAction(row, "reconcile");
    if (current === generation) { activeAttempt.value = result; message.value = result.status === "OBSERVED" ? "严格读回证据匹配；仍须原操作者显式确认收口。" : "尚无匹配来源证据，继续锁定；未重新发送评分。"; }
  });
}
async function refresh() {
  const current = generation,id=runId.value.trim();
  clear();
  const qualityEpoch=qualityReadEpoch;
  const controller = new AbortController();
  readController = controller; reading.value = true;
  try {
    const result = await client.inspect(id, controller.signal);
    if (current !== generation || runId.value.trim()!==id) return;
    run.value = result.run; events.value = result.events;qualityReadScope.value=qualityEpoch===qualityReadEpoch;
  } finally { if (readController === controller) { readController = null; reading.value = false; } }
}
function stopReading() {
  if (!readController) return;
  generation++; readController.abort(); readController = null; reading.value = false; following.value = false; busy.value = false; clear();
  message.value = "已停止本次只读刷新；未取消 Run，也未重发任何写请求。未知写锁定保持不变。";
}
async function follow() {
  await perform(async () => {
    const id = runId.value.trim(), current = generation;
    if (!id) throw new Error("Run ID 必填。");
    if (followRun.value !== id) resetFollow();
    clear(); followRun.value = id;
    const controller = new AbortController();
    readController = controller; reading.value = true; following.value = true;
    message.value = "正在只读跟随同 Run 已持久化事件；不是 Token 流。";
    try {
      for await (const event of client.follow(id, followCursor.value, controller.signal)) {
        if (current !== generation) return;
        followedEvents.value.push(event); followCursor.value = event.seq;
      }
      if (current === generation) message.value = "服务端已结束本次跟随；不推断 Run 完成，请手动读取状态与卡片。";
    } catch (failure) {
      if (current === generation && failure instanceof RuntimeRequestError && [401, 403, 404].includes(failure.status)) resetFollow();
      throw failure;
    } finally {
      if (readController === controller) { readController = null; reading.value = false; following.value = false; }
    }
  });
}
async function perform(action: () => Promise<void>) {
  if (busy.value || !applied.value) return;
  const current = generation;
  busy.value = true; message.value = ""; operationError.value=false; confirmation.value = null;
  try { await action(); }
  catch (failure) {
    if (current !== generation) return;
    if (failure instanceof RuntimeRequestError && [401, 403, 404].includes(failure.status)) { clear(); resetFollow(); ledgerReady.value=false; authorizationLost.value=true; }
    if (failure instanceof RuntimeRequestError && failure.outcomeUnknown) uncertain.value = true;
    operationError.value=true;
    message.value = failure instanceof RuntimeRequestError ? String(failure) : "读取或校验未完成；请核对当前身份及原Run后显式重读，不重复未知写。";
  } finally { if (current === generation) busy.value = false; }
}
async function send() {
  if (writeBlocked.value || !attachmentsReady.value) return;
  if (props.businessTask ? !props.businessTask.agent || !props.businessTask.text : !agent.value.trim() || !text.value.trim()) return;
  const selectedAgent = props.businessTask?.agent ?? (props.isolatedAmountCompareText !== undefined ? "f10-order-amount-compare" : props.isolatedCompareText !== undefined ? "f10-order-compare" : props.isolatedGroupsText !== undefined ? "f10-order-groups" : props.isolatedCountText !== undefined ? "f10-order-count" : props.isolatedQueryText !== undefined ? "f4-data-query" : agent.value.trim()), original = props.businessTask ? props.businessTask.text : text.value;
  if (props.businessTask || props.isolatedAmountCompareText !== undefined || props.isolatedCompareText !== undefined || props.isolatedQueryText !== undefined || props.isolatedCountText !== undefined || props.isolatedGroupsText !== undefined) clearConversations();
  await ledgerAction(async () => {
    await preflight();
    const current = generation; clear();
    expectedAttempt.value = crypto.randomUUID(); expectedRun.value = ""; expectedAction.value = "create"; expectedApproval.value = null;
    expectedCreateAgent.value = selectedAgent;
    const prepared = await client.prepareCreate(selectedAgent, original, verified.value!.scope_id, expectedAttempt.value,
      conversationId.value ? { id: conversationId.value, selected: [...selectedHistory.value], attachments: attachments.value.map(item => ({ ...item })) } : undefined);
    if (current !== generation) return;
    activeAttempt.value = prepared; expectedRun.value = prepared.run_id; executionCreate.value = original; text.value = ""; clearAttachments();
    message.value = "创建已登记，仅预留 Run 标识，尚未创建或入队；请核对 Agent 快照并显式执行一次。";
  });
}
async function decide() {
  const pending = confirmation.value;
  if (!pending || !run.value || writeBlocked.value) return;
  const id = run.value.run_id;
  await ledgerAction(async () => { await preflight(); const current = generation;
    expectedAttempt.value = crypto.randomUUID(); expectedRun.value = id;
    expectedAction.value = pending.approve ? "approve" : "reject"; expectedApproval.value = { call_id: pending.card.call_id, params_hash: pending.card.params_hash };
    const prepared = await client.prepareApproval(id, pending.card, pending.approve, verified.value!.scope_id, expectedAttempt.value);
    if (current === generation) { activeAttempt.value = prepared; confirmation.value = null; message.value = "审批动作已登记，尚未批准或拒绝；请核对后显式执行一次。"; }
  });
}
async function provide() {
  if (!run.value || !cards.value.input || writeBlocked.value) return;
  const input = cards.value.input, id = run.value.run_id;
  if (input.kind === "credential") {
    await ledgerAction(async () => { await preflight(); const current = generation;
      expectedAttempt.value = crypto.randomUUID(); expectedRun.value = id;
      expectedAction.value = "credential"; expectedApproval.value = null;
      const prepared = await client.prepareCredential(id, verified.value!.scope_id, expectedAttempt.value);
      if (current === generation) { activeAttempt.value = prepared; message.value = "已完成写前登记，尚未刷新凭据；请核对后显式执行一次。"; }
    });
    return;
  }
  let value: unknown;
  try { value = answerValue(input, answer.value); }
  catch (failure) { message.value = String(failure); return; }
  await ledgerAction(async () => { await preflight(); const current = generation;
    expectedAttempt.value = crypto.randomUUID(); expectedRun.value = id;
    expectedAction.value = "answer"; expectedApproval.value = { call_id: input.call_id! };
    const prepared = await client.prepareAnswer(id, input, value, verified.value!.scope_id, expectedAttempt.value);
    if (current === generation) {
      activeAttempt.value = prepared; executionAnswer.value = JSON.stringify(value); answer.value = "";
      message.value = "回答已登记，尚未提交；原值仅当前页内存保存，重载后须重新输入原始 JSON 并显式执行一次。";
    }
  });
}
onBeforeUnmount(() => { clearInterval(approvalTimer);clearConversations(); generation++; readController?.abort(); ledgerController?.abort(); readController = null; ledgerController = null; credentials.value = {}; identity.token = ""; executionAnswer.value = ""; executionCreate.value = ""; verified.value = null; activeAttempt.value = null; clear(); resetFollow(); });
</script>

<template>
  <div class="workbench-head"><div class="page-kicker">AGENT CONSOLE</div><h2>{{ props.studioMode === 'debug' ? '调试台' : props.studioMode === 'approval' ? '审批中心' : '使用工作台 · 本机最小闭环' }}</h2><p>{{props.studioMode === 'debug' ? '试跑已发布或白名单预发布版本，查看输出与工具调用轨迹。未发布草稿可使用隔离草稿调试入口，并遵守该入口支持的能力范围。' : props.studioMode === 'approval' ? '核对高风险工具调用的参数、批准或驳回，并确认执行回执。' : '发起任务、处理待办，并查看同一 Run 的执行进度。'}}</p><div class="workflow-steps"><span>01 核对身份</span><span>02 登记与执行</span><span>03 审批 / 补充输入</span><span>04 本人确认回执</span></div></div>
  <details v-if="props.studioMode==='approval'" class="approval-guide"><summary>审批工作说明与通用任务指南</summary><TaskGuide /></details><TaskGuide v-else />
  <button v-if="props.portalTokenProvider" :disabled="busy" @click="applyPortal">应用门户登录身份并核对账本</button>
  <button v-if="demo" :disabled="busy || !demo.role.value" @click="applyDemo">应用演示身份并定位同Run</button>
  <details class="protocol-notes"><summary>使用范围与安全规则</summary><p>复用 SDK 与 Runtime Run API，直接使用用户身份，不使用 Console 服务账号。每次发送创建独立 Run；可手动跟随同 Run 已持久化事件，断连后手动续读，不自动重试写请求。会话与附件仅限下方明确启用的本机隔离入口，不代表真实业务多轮或通用文件接入；不提供未验证的 Token 流。</p>
  <p>创建、凭据刷新、单卡批准、拒绝和回答均先登记，再由本人显式执行及确认终结回执。创建登记只预留标识，不代表 Run 已创建；消息和回答原值不另存账本，重载后需重新输入。旧 API 的未登记请求不追溯纳入此协议。开发身份仅允许只读。</p></details>
  <nav class="workbench-nav" aria-label="工作台分区">
    <button type="button" @click="navigateSection('workbench-identity')">身份与状态</button><button type="button" @click="navigateSection('workbench-receipt')">写账本与回执</button><button v-if="props.studioMode!=='approval'" type="button" @click="navigateSection('workbench-compose')">发起任务</button><button v-else type="button" @click="navigateSection('approval-queue')">待审批队列</button><button type="button" @click="navigateSection('workbench-locate')">定位 Run</button><button type="button" @click="navigateSection('workbench-results')">结果与待办</button>
  </nav>
  <h3 id="workbench-identity" tabindex="-1">身份与状态</h3>
  <p v-if="!applied" class="empty-state">尚未应用身份。请先显式应用当前用户身份，核对账本后才能发起任务。</p>
  <fieldset v-if="!props.portalTokenProvider" :disabled="busy && !following"><legend>Runtime 身份（仅内存、不持久化）</legend>
    <label>鉴权方式 <select v-model="identity.mode"><option value="token">用户 Bearer 令牌</option><option v-if="development" value="dev">本机开发身份</option></select></label>
    <label v-if="identity.mode === 'token'">用户访问令牌 <input v-model="identity.token" type="password" autocomplete="off" /></label>
    <template v-else><label>主体 <input v-model="identity.subject" /></label><label>租户 <input v-model="identity.tenant" /></label></template>
    <button @click="apply">应用身份并清空旧数据</button>
  </fieldset>
  <p role="status" aria-live="polite" :class="{'operation-error':operationError}">{{ message }}</p>
  <p v-if="operationError" role="alert" class="sr-feedback">当前操作未完成，请按上方原因核对。页面不会把读取失败当作空结果。</p>
  <section v-if="expiryPending" class="expiry-recovery" aria-label="审批到期结果核对"><h3>审批到期结果尚待核对</h3><p v-if="!expiryReadable">存在原身份尚未核对的操作，后续写入保持锁定。请原主体重新应用有效身份并核对账本；当前身份不展示原操作标识。</p><template v-else><p>原 Run {{expiryPending.run_id}} · 请求时序号 {{expiryPending.last_seq}}。后续写入已锁定；队列缺项或读取失败均不证明未生效。</p><button :disabled="busy||!applied" @click="runId=expiryPending.run_id;perform(refresh)">只读核对原到期Run</button><button :disabled="busy||!expiryObserved(expiryPending,run,events,verified?.scope_id)" @click="confirmExpiryObservation">已核对精确到期事件，结束本次等待</button></template></section>
  <p v-if="busy || checking || reading" class="activity-hint" role="status">正在处理当前操作，请等待结果；请勿重复提交。</p>
  <p v-if="applied && tokenMode && !ledgerReady" class="recovery-hint">下一步：使用“只读核对写账本”确认当前状态；身份已过期时请重新认证并显式应用。不要重新发送结果未知的写请求。</p>
  <button v-if="reading" @click="stopReading">停止本次只读刷新</button>
  <p v-if="applied">当前已应用：{{ activeIdentity }}。上方身份字段仅为草稿，修改后须点击应用；不持久化令牌或消息。</p>
  <p v-if="identity.mode === 'dev'">开发态 Runtime 不强制身份或自批隔离，不能代替权限验收；隔离验收请使用强制 JWT 验签的测试身份。</p>
  <p v-if="uncertain" role="alert">写请求结果未知，已锁定所有写操作。只读刷新或到 Run 调试列表定位；不以查无记录或页面刷新作为重发依据。</p>
  <section v-if="props.studioMode === 'approval'" aria-label="待审批队列" id="approval-queue" tabindex="-1"><h3>待审批队列</h3><p>读取当前用户有资格进入审批视图的同租户他人待批 Run，排除本人及受限专属场景；这是有界非快照列表，不是全租户任务统计。打开卡片或批准时由服务端重新验权。</p><button :disabled="busy || !applied || !tokenMode" @click="loadApprovalQueue()">读取待审批队列</button><button :disabled="busy || !queueNext" @click="loadApprovalQueue(true)">待审批下一页</button><p v-if="!queueLoaded" class="muted">尚未取得待审批队列；请显式读取，空白不表示没有待办。</p><p v-if="queueLoaded && !queueRows.length" role="status">当前读取范围无待审批记录。</p><table v-if="queueRows.length"><thead><tr><th>Run</th><th>Agent</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="row in queueRows" :key="row.run_id"><td>{{row.run_id}}</td><td>{{row.agent_id}}</td><td>{{row.state}}</td><td><button @click="runId=row.run_id;perform(refresh)">查看审批卡片</button></td></tr></tbody></table><p>剩余审批有效期未由队列接口提供，不显示推算倒计时。</p></section>
  <section v-if="props.studioMode==='approval'" aria-label="审批历史" id="approval-history" tabindex="-1"><h3>审批历史</h3><button :disabled="busy||!applied" @click="loadApprovalHistory()">读取审批历史</button><button :disabled="busy||!historyCursor" @click="loadApprovalHistory(true)">审批历史下一页</button><p v-if="!historyLoaded" class="muted">尚未读取审批历史。</p><p v-else-if="!approvalHistory.length" role="status">当前读取范围无审批历史记录。</p><table v-if="approvalHistory.length"><thead><tr><th>Run</th><th>调用</th><th>结果</th><th>时间</th><th>后续处理</th></tr></thead><tbody><tr v-for="item in approvalHistory" :key="item.run_id+item.call_id+item.at"><td>{{item.run_id}}</td><td>{{item.call_id}}</td><td>{{item.outcome}}</td><td>{{item.at}}</td><td><button :disabled="busy||checking||!applied" @click="openApprovalHistoryRun(item.run_id)">查看同Run处理结果</button></td></tr></tbody></table><p class="muted">历史结果不代表Run当前状态。查看时重新按当前身份读取同一Run与持久事件，不重新提交审批。</p></section>
  <h3 id="workbench-receipt" tabindex="-1">写账本与回执</h3>
  <section v-if="applied && tokenMode" aria-label="权威写账本">
    <h3>当前主体写账本</h3><p v-if="verified && !authorizationLost">{{ verified.tenant_id }} / {{ verified.subject }} · {{ verified.scope_id }}</p>
    <p v-if="!ledgerReady" role="alert">账本尚未权威读取，禁止新写。</p>
    <button :disabled="busy || checking" @click="checkLedger">只读核对写账本</button>
    <section v-if="activeAttempt && !authorizationLost" aria-label="活动写回执"><p role="alert">存在活动账本，已锁定所有写操作；刷新、Run 终态或重新登录均不自动收口。</p>
      <p>attempt {{ activeAttempt.attempt_id }} · {{ activeAttempt.action }} · Run {{ activeAttempt.run_id }} · 请求序号 {{ activeAttempt.request_seq }}</p>
      <p v-if="activeAttempt.rejection==='AGENT_CONCURRENCY_LIMIT'" role="alert">Agent并发已满，本次未创建Run。先核对拒绝回执并由本人确认收口；已有任务终结后再显式发起新请求，不自动重试。</p><template v-if="activeAttempt.action === 'create'"><p>Agent {{ activeAttempt.create_agent }} / {{ activeAttempt.create_version }} · 模型 {{ activeAttempt.create_model }} · 快照 {{ activeAttempt.create_snapshot }} · 选版 {{ activeAttempt.create_reason }}。</p>
        <p v-if="activeAttempt.status !== 'COMMITTED'">此 Run 标识仅为预留，尚无创建提交回执；404 不解锁、不允许重新创建。</p>
        <label v-if="activeAttempt.status === 'PREPARED'">登记时的原始创建消息 <textarea v-model="executionCreate" :disabled="busy || checking || !ledgerReady" autocomplete="off" /></label>
      </template>
      <p v-if="activeAttempt.action === 'approve' || activeAttempt.action === 'reject'">调用 {{ activeAttempt.call_id }} · 参数指纹 {{ activeAttempt.params_hash }}。批准有效期固定为执行时起 900 秒，无附加审批意见；只处理当前单卡片。</p>
      <template v-if="activeAttempt.action === 'answer'"><p>调用 {{ activeAttempt.call_id }} · 回答绑定 {{ activeAttempt.value_hmac }}。账本不保存或恢复原始回答；重载后请重新输入同一 JSON 值，不得换值执行。</p>
        <label v-if="activeAttempt.status === 'PREPARED'">登记时的原始 JSON 回答 <textarea v-model="executionAnswer" :disabled="busy || checking || !ledgerReady" autocomplete="off" /></label>
      </template>
      <template v-if="activeAttempt.action === 'feedback'"><p>反馈分值 {{ activeAttempt.score }} · 评分修订 {{ activeAttempt.score_revision }} · 来源绑定 {{ activeAttempt.payload_hash }}。</p>
        <button v-if="closedFeedback" :disabled="busy || checking" @click="confirmClosedFeedback">确认已收口反馈（仅只读恢复）</button>
        <p>0 为中性，不是撤回。PENDING_OBSERVATION 不代表未发送，不允许重发；OBSERVED 仅证明严格读回，仍须本人确认。</p>
        <button v-if="activeAttempt.status === 'PENDING_OBSERVATION'" :disabled="busy || checking || !ledgerReady" @click="reconcileFeedback">只读对账反馈来源（不重发）</button>
      </template>
      <p>状态 {{ activeAttempt.status }} · 版本 {{ activeAttempt.revision }} · 指纹 {{ activeAttempt.fingerprint }} · 证据 {{ activeAttempt.evidence_seq ?? activeAttempt.rejection ?? '尚无终结回执' }}</p>
      <p v-if="activeAttempt.action !== 'feedback'">COMMITTED 只表示本次工作台写已提交，不代表工具执行成功或 Run 完成；查询及收口不会延长审批有效期。</p>
      <button v-if="activeAttempt.status === 'PREPARED'" :disabled="busy || checking || !ledgerReady || uncertain" @click="settle()">{{ activeAttempt.action === 'feedback' ? '确认发送已登记反馈一次' : activeAttempt.action === 'create' ? '确认执行已登记创建一次' : activeAttempt.action === 'credential' ? '确认执行已登记凭据刷新一次' : activeAttempt.action === 'approve' ? '确认执行已登记批准一次' : activeAttempt.action === 'answer' ? '确认执行已登记回答一次' : '确认执行已登记拒绝一次' }}</button>
      <button v-else-if="activeAttempt.status !== 'PENDING_OBSERVATION'" :disabled="busy || checking || !ledgerReady || uncertain" @click="ackPreview = { ...activeAttempt }">预览本人确认收口</button>
      <section v-if="ackPreview"><p>仅确认 {{ ackPreview.attempt_id }} / {{ ackPreview.fingerprint }} / 版本 {{ ackPreview.revision }}；不重新执行业务写。</p>
        <button :disabled="busy || checking || !ledgerReady" @click="settle(true)">确认收口此回执</button><button @click="ackPreview = null">取消收口</button>
      </section>
    </section>
  </section>
  <component :is="props.studioMode==='approval'?'details':'div'" class="compose-tools"><summary v-if="props.studioMode==='approval'">辅助：发起独立任务与隔离会话</summary>
  <h3 id="workbench-compose" tabindex="-1">发起新任务</h3>
  <p>每次创建独立 Run；已有任务请使用下方定位入口继续读取。</p>
  <section v-if="!props.businessTask && props.isolatedAmountCompareText === undefined && props.isolatedCompareText === undefined && props.isolatedQueryText === undefined && props.isolatedCountText === undefined && props.isolatedGroupsText === undefined" class="panel" aria-label="隔离会话">
      <h3>隔离会话 · 每轮独立任务</h3>
      <p>仅本机试用启用。会话列表限定当前 Agent，重载后请重新核对 Agent 并读取本人会话。显式选择历史后登记下一轮；不自动重发，原始问题与历史快照由服务端绑定。</p>
      <fieldset :disabled="busy || checking || !verified || writeBlocked">
        <button type="button" @click="newConversation()">开始新会话（尚未写入）</button>
        <button type="button" @click="readConversations()">读取本人会话</button>
        <button type="button" :disabled="conversationNext === null" @click="readConversations(false, true)">会话下一页</button>
        <p v-if="conversationPageReady" aria-label="会话分页状态">第 {{ conversationPageNumber }} 页 · 本页 {{ conversationIds.length }} 条 · {{ conversationNext ? '还有下一页' : '已到末页' }}。每页20条，无全量总数；点击读取本人会话返回首页。</p>
        <button type="button" @click="clearConversations()">返回独立任务</button>
        <label for="conversation-select">会话</label><select id="conversation-select" aria-label="会话" v-model="conversationId" >
          <option value="">独立任务</option><option v-if="conversationId &amp;&amp; !conversationIds.includes(conversationId)" :value="conversationId">{{ conversationId }}</option>
          <option v-for="id in conversationIds" :key="id" :value="id">{{ id }}</option>
        </select>
        <div v-if="conversationId" aria-label="合成txt附件">
          <p>仅选合成UTF-8 txt；每个≤1MiB，最多3个。扫描为替身，不是真实杀毒；不会自动沿用历史附件。</p>
          <label>选择合成txt附件<input type="file" accept=".txt" multiple @change="chooseAttachments" /></label>
          <button type="button" :disabled="attachmentLoading || !attachments.length" @click="scanAttachments">扫描合成附件</button>
          <button type="button" @click="clearAttachments">移除全部附件</button>
          <p role="status" aria-label="附件状态">{{ attachmentMessage }}</p>
          <article v-for="(item, index) in attachments" :key="index">
            <strong>{{ item.name }}</strong><pre>{{ item.text.slice(0, 2000) }}</pre><p v-if="item.text.length > 2000">预览仅显示前2000字符，登记绑定完整内容。</p>
            <p>{{ attachmentStatuses[index] ? (attachmentStatuses[index].status === 'passed' ? '通过' : '未通过') : '待扫描' }} {{ attachmentReason(attachmentStatuses[index]?.reason) }}</p>
          </article>
        </div>
        <button type="button" :disabled="!conversationId" @click="readConversations(true)">读取权威历史</button>
        <button type="button" :disabled="historyNext === null" @click="readConversations(true, true)">历史下一页</button>
        <p>翻页或刷新会清空历史选择；最多选择20条终态记录。列表按读取时状态展示，不是固定快照，新增记录可能需要回到首页查看。</p>
        <p v-if="historyPageReady" aria-label="历史分页状态">第 {{ historyPageNumber }} 页 · 本页 {{ conversationHistory.length }} 条 · {{ historyNext ? '还有下一页' : '已到末页' }} · 已选 {{ selectedHistory.length }} 条。点击读取权威历史返回首页。</p>
        <label v-for="item in conversationHistory" :key="item.run_id"><input v-model="selectedHistory" type="checkbox" :value="item.run_id" :disabled="!item.selectable || (selectedHistory.length >= 20 && !selectedHistory.includes(item.run_id))" />{{ item.run_id }} · {{ item.state }}
          <button type="button" @click="runId = item.run_id">查看同 Run 轨迹</button>
        </label>
      </fieldset>
    </section>
    <div v-if="activeAttempt?.action === 'create'">
      <button type="button" :disabled="busy" @click="readRegisteredAttachments">只读核对登记附件摘要</button>
      <p>恢复只读取服务端绑定的名称和摘要，不恢复附件正文、不重新上传。独立任务可能没有附件记录。</p>
      <p v-for="(item, index) in registeredAttachments" :key="index">{{ item.name }} · {{ item.bytes }} bytes · {{ item.sha256 }} · 合成扫描通过</p>
    </div>
    <form @submit.prevent="send"><fieldset :disabled="busy || checking || !applied || writeBlocked"><legend>发送消息</legend>
    <p v-if="linkedAgent && !props.portalTokenProvider">发布页推荐 Agent：{{ linkedAgent }}。0%评测候选须已显式加入当前主体白名单；这里创建正式Run，隔离草稿私样不能替代正式质量来源。仅填入标识，不固定版本、不转移管理权限；执行时由 Runtime 重新验权。</p>
    <button v-if="linkedAgent && !props.portalTokenProvider" type="button" @click="agent = linkedAgent">使用发布页 Agent（不创建任务）</button>
    <button v-if="props.isolatedAmountCompareText !== undefined" type="button" @click="agent = 'f10-order-amount-compare'; text = props.isolatedAmountCompareText; clearConversations()">填入金额对比草稿（不创建）</button>
    <button v-if="props.isolatedCompareText !== undefined" type="button" @click="agent = 'f10-order-compare'; text = props.isolatedCompareText; clearConversations()">填入订单对比草稿（不创建）</button>
    <button v-if="props.isolatedGroupsText !== undefined" type="button" @click="agent = 'f10-order-groups'; text = props.isolatedGroupsText; clearConversations()">填入订单分组草稿（不创建）</button>
    <button v-if="props.isolatedCountText !== undefined" type="button" @click="agent = 'f10-order-count'; text = props.isolatedCountText; clearConversations()">填入订单统计草稿（不创建）</button>
    <button v-if="props.isolatedQueryText !== undefined" type="button" @click="agent = 'f4-data-query'; text = props.isolatedQueryText; clearConversations()">填入受限查询草稿（不创建）</button>
    <p v-if="props.businessTask">已确认任务：{{ props.businessTask.title }}。点击下方登记按钮，仅登记任务，尚不执行。</p>
    <details v-if="props.businessTask"><summary>查看本次请求明细</summary><p>{{props.businessTask.agent}}</p><pre>{{props.businessTask.text}}</pre></details>
    <div v-if="!props.businessTask"><label>Agent ID <input v-model="agent" :readonly="props.isolatedCompareText !== undefined || !!props.portalTokenProvider || props.isolatedQueryText !== undefined || props.isolatedCountText !== undefined || props.isolatedGroupsText !== undefined" required maxlength="64" /></label><label>消息 <textarea v-model="text" required /></label></div><button :disabled="!attachmentsReady">登记新 Run（尚未创建）</button>
  </fieldset></form>
  <section v-if="props.portalTokenProvider && verified" aria-label="本人 Run 记录">
    <h3>当前 Agent · 本人 Run 记录</h3>
    <p>仅按 Runtime 验签主体查询；每条是独立 Run，不是多轮会话。只读列表不解除未决写锁。</p>
    <button :disabled="busy || checking" @click="loadHistory()">读取本人 Run 首页</button>
    <button :disabled="busy || checking || nextHistory === null" @click="loadHistory(true)">读取本人 Run 下一页</button>
    <ul><li v-for="item in history" :key="item.run_id">{{ item.run_id }} · {{ item.state }}
      <button :disabled="busy" @click="runId = item.run_id">定位此 Run（尚未读取）</button>
    </li></ul>
  </section>
  </component>
 <h3 id="workbench-locate" tabindex="-1">定位已有 Run</h3>
  <fieldset :disabled="busy || !applied"><legend>定位与手动刷新</legend>
    <label>Run ID <input v-model="runId" /></label><button @click="perform(refresh)">读取 Run 与待办卡片</button>
    <button @click="follow">跟随／续读已持久化事件</button>
    <button v-if="linkedRun" @click="runId = linkedRun">定位链接中的 Run（尚未读取）</button>
    <router-link v-if="!props.portalTokenProvider" :to="{ path: '/manage/runs', query: runId ? { run: runId } : {} }">到 Run 只读调试列表</router-link>
  </fieldset>
  <section v-if="followRun" aria-label="已持久化事件跟随">
    <h3>只读跟随 {{ followRun }} · 已确认序号 {{ followCursor }}</h3>
    <p>仅当前身份与 Run 的内存游标；断连不自动重连，切换身份清空。done 只表示本次流结束，不替代 Run 状态或审批授权。</p>
    <ol><li v-for="event in followedEvents" :key="event.seq">{{ event.seq }} · {{ event.type }}<span v-if="event.type === 'model.response' && typeof event.payload.text === 'string'"> · {{ event.payload.text }}</span></li></ol>
  </section>
  <h3 id="workbench-results" tabindex="-1">执行结果与待办</h3>
  <p v-if="!run" class="empty-state">尚未读取 Run。请填写 Run ID 并点击“读取 Run 与待办卡片”；空白页面不表示任务不存在或写锁已解除。</p>
  <section v-if="run"><h3>{{ run.run_id }} · {{ run.state }} · 发起人 {{ run.subject }}</h3>
    <p v-if="props.studioMode==='approval'" class="muted">下方为当前身份重新读取的同一Run结果；审批后如进入补充输入，由有权主体继续处理，未自动重新执行审批。</p>
    <router-link v-if="props.studioMode==='approval'" :to="{path:'/manage/runs',query:{run:run.run_id}}">查看此审批Run的只读执行轨迹</router-link>
    <RagSources :value="ragSources" :answer="generatedRagAnswer" />
    <RunOutcome :state="run.state" :events="events" :receipt="activeAttempt ? { status: activeAttempt.status, runId: activeAttempt.run_id } : null" />
    <section v-if="props.studioMode==='debug'" aria-label="正式Run评测交接"><router-link v-if="qualityHandoff" :to="qualityHandoff">将此正式Run固化为评测用例</router-link><p v-else>完成正式Run并重新完整读取、收口当前操作后，可进入评测固化；仅已读完整事件的当前本人Run提供入口。</p><p class="muted">下一页须重新应用身份并读取来源；支持本人公开纯文本、本地合成TXT摘录及显式本地生成式RAG来源；其他工具、附件或检索暂不支持，是否可固化由服务端重验，不自动保存或授权。</p></section>
    <ContextMeter v-if="props.studioMode==='debug'" :value="contextMeter" :budget="contextBudget" :incomplete="(events[events.length-1]?.seq??0)<run.last_seq" />
    <template v-if="props.portalTokenProvider">
      <button type="button" @click="navigateSection('workbench-trace')">查看此 Run 只读轨迹</button>
      <section aria-label="同 Run 只读轨迹">
        <h4 id="workbench-trace" tabindex="-1">执行轨迹 · {{ run.run_id }}</h4>
        <p>仅展示本次读取的当前身份可见事件；不额外请求、不解除写锁。刷新请使用上方只读读取或手动跟随入口。</p>
        <p v-if="!events.length">尚无可见事件，不能推断执行成功。</p>
        <ol><li v-for="event in events" :key="event.seq">
          <p>#{{ event.seq }} · {{ eventStage(event.type) }} · {{ event.type }}</p>
          <details><summary>查看事件内容 #{{ event.seq }}</summary><pre>{{ JSON.stringify(event.payload, null, 2) }}</pre></details>
        </li></ol>
      </section>
    </template>
    <section v-for="card in cards.approvals" :key="card.call_id" class="card approval-card" aria-label="工具审批卡片">
      <h4>审批卡片：{{ card.tool }}</h4><p>调用 {{ card.call_id }} · 参数指纹 {{ card.params_hash }}</p>
      <p>以下是 Runtime 日志返回的待批参数，不是重新计算的影响预演。强制鉴权时发起人不可自批；审批角色、租户、参数指纹与状态由 Runtime 复核。</p>
      <pre>{{ JSON.stringify(card.input, null, 2) }}</pre>
      <section aria-label="持久影响预演"><h4>影响预演</h4><template v-if="persistedPreview(events,card.call_id,card.params_hash)?.status==='available'"><p>服务端已保存预演 · {{persistedPreview(events,card.call_id,card.params_hash)?.checked_at}} · 对象数 {{persistedPreview(events,card.call_id,card.params_hash)?.object_count??'未知'}}</p><ul><li v-for="object in persistedPreview(events,card.call_id,card.params_hash)?.objects" :key="object.id+object.action">{{object.id}} · {{object.action}}</li></ul><p v-if="persistedPreview(events,card.call_id,card.params_hash)?.truncated">仅展示有界对象子集，不能推断完整影响范围。</p></template><p v-else>预演未提供或不可核验；不能将未知影响显示为零。刷新不会重新执行工具预演。</p><p v-if="waitSeconds(card)!==null">待批截止 {{pendingDeadline(events,card.call_id,card.params_hash)}} · 本机显示剩余 {{waitSeconds(card)}} 秒，服务端最终复核</p><p v-else>服务端未设置待批截止；批准后授权TTL与等待期限不同。</p><button v-if="waitSeconds(card)===0" :disabled="busy||checking||writeBlocked" @click="expireApproval">显式核对并终结已超时审批</button></section>
      <button :disabled="busy || checking || writeBlocked" @click="previewDecision(card,true,$event)">预览批准</button>
      <button :disabled="busy || checking || writeBlocked" @click="previewDecision(card,false,$event)">预览拒绝</button>
    </section>
    <section v-if="confirmation" ref="decisionRegion" class="card approval-confirmation" role="alertdialog" aria-label="审批动作登记确认" tabindex="-1" @keydown.esc="closeDecision"><p>确认登记{{ confirmation.approve ? '批准' : '拒绝' }} {{ run.run_id }} / {{ confirmation.card.call_id }}？指纹 {{ confirmation.card.params_hash }}。此步仅写前登记，尚不批准或拒绝；批准有效期为显式执行时起 900 秒。</p>
      <button :disabled="busy || checking || writeBlocked" @click="decide">确认登记一次</button><button :disabled="busy" @click="closeDecision">取消</button></section>
    <section v-if="cards.input" class="card"><h4>输入补充：{{ cards.input.kind }}</h4><p>{{ cards.input.prompt }}</p>
      <template v-if="cards.input.kind === 'answer'"><pre v-if="cards.input.schema">{{ JSON.stringify(cards.input.schema, null, 2) }}</pre>
        <p>{{ cards.input.schema ? '请提交 JSON 值（字符串也需引号）；Runtime 按 schema 最终校验。' : '请输入自由文本回答。' }}</p>
        <textarea v-model="answer" :disabled="busy || checking || writeBlocked" /><button :disabled="busy || checking || writeBlocked" @click="provide">登记回答一次</button></template>
      <template v-else-if="cards.input.kind === 'credential'"><p>重新应用发起人的有效用户令牌、按原 Run ID 定位后，才能刷新凭据；令牌不放请求体或日志。</p>
        <button :disabled="busy || checking || writeBlocked || !tokenMode" @click="provide">登记当前用户凭据刷新</button></template>
      <p v-else>未知写结果对账仅展示，不在本轮提供 done／skip／retry；不得以回答输入绕过对账。</p>
    </section>
    <section v-if="props.studioMode" aria-label="执行诊断"><div class="diagnostic-stats"><span>完整可见事件的 Token <strong>{{debugUsage ?? '未知'}}</strong></span><span>可见工具调用 <strong>{{events.filter(e=>e.type==='tool.requested').length}}</strong></span><span>成本 / 耗时 <strong>未提供计量</strong></span></div><h4>工具调用时间轴</h4><ol class="tool-timeline" aria-label="当前授权范围的工具调用时间轴"><li v-for="event in events.filter(e=>e.type.startsWith('tool.')||e.type==='run.error')" :key="event.seq"><strong>#{{event.seq}} · {{event.type}}</strong><details><summary>查看入参 / 结果 / 判定</summary><pre>{{JSON.stringify(event.payload,null,2)}}</pre></details></li></ol><p v-if="!events.some(e=>e.type.startsWith('tool.'))" class="muted">当前可见事件中暂无工具调用。</p><router-link :to="{path:'/manage/runs',query:{run:run.run_id}}">查看完整 Run 记录与 Trace</router-link></section>
    <section v-if="responses.length" aria-label="已验证助手输出"><h4>助手输出</h4><p v-for="event in responses" :key="event.seq">{{ event.payload.text }}</p></section>
    <section v-if="!props.portalTokenProvider && run.state === 'completed'" aria-label="可信反馈提交">
      <h4>可信反馈 · 本机协议</h4><p>仅原发起人可评分；不接评论或修正。登记、发送、来源对账与本人收口分开操作，不自动重投。</p>
      <fieldset :disabled="busy || checking || writeBlocked || !tokenMode || verified?.subject !== run.subject">
        <button @click="readFeedbackHead">读取反馈当前修订</button><p>当前修订 {{ feedbackRevision ?? '尚未读取' }}</p>
        <label>反馈分值 <select v-model.number="feedbackScore"><option :value="1">点赞 +1</option><option :value="0">中性 0（不撤回）</option><option :value="-1">点踩 -1</option></select></label>
        <button :disabled="feedbackRevision === null" @click="registerFeedback">登记反馈（尚未发送）</button>
      </fieldset>
    </section>
    <p v-if="!cards.approvals.length && !cards.input">当前读取范围内无待办卡片；不推断为完整授权或执行完成。</p>
  </section>
</template>
<style scoped>fieldset { margin:16px 0; padding:12px; } label { display:inline-flex; gap:8px; margin:6px; } button { margin:6px; } textarea { min-height:60px; } .card { border:1px solid #d97706; padding:12px; margin:12px 0; } pre { white-space:pre-wrap; overflow-wrap:anywhere; }
.approval-guide,.compose-tools:has(>summary){margin:12px 0;padding:10px 14px;border:1px solid var(--border,#e1e5e3);border-radius:8px;background:#fafbfa}
summary{cursor:pointer;font-weight:600}.approval-card,.approval-confirmation{border-color:#cbd9d3;background:#fcfdfc}.approval-confirmation:focus{outline:3px solid #6b9b8b;outline-offset:3px}
.operation-error{background:#fff5e8!important;border-left:3px solid #b87624;color:#754b1e!important}.expiry-recovery{border:1px solid #d4ad71;background:#fffaf1;padding:16px;border-radius:8px;margin:16px 0}
.sr-feedback{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.diagnostic-stats{display:flex;flex-wrap:wrap;gap:12px}.diagnostic-stats>span{flex:1 1 180px;padding:12px;border:1px solid var(--border,#e1e5e3);border-radius:6px}.diagnostic-stats strong{display:block;font-size:18px}
.tool-timeline{padding-left:24px}.tool-timeline>li{padding:8px 0}.workbench-nav{gap:6px}section,fieldset{min-width:0}table{display:block;overflow-x:auto;max-width:100%}td,th{overflow-wrap:anywhere}button{max-width:100%;white-space:normal}
@media(max-width:600px){fieldset label{display:flex;width:auto;min-width:0}label input,label select{max-width:100%;min-width:0}.workbench-head{padding:16px}button{min-height:40px}.card,.expiry-recovery{padding:12px}.diagnostic-stats>span{flex-basis:100%}}
</style>
