<!-- R-KB批（B1路）KB管理页主体：KB列表（名称/文档数/当前索引版本/挂载Agent数/状态，全部服务端聚合）+
     详情（文档管理/版本历史含回滚(RB01语义)/授权(沿既有access语义)/重索引走向导=新版本）。
     全部API经 src/rag-kb.ts 单点；三态如实：未接=无数据，不伪称空列表；无前端常量行。
     QR02：身份（令牌/租户载体）与目标（当前KB）各有代次；任一变即中止在途请求并由代次栅栏丢弃迟到响应
     （成功与错误都不复活旧数据、不触发后续读写）。切身份同步清空六组敏感状态（list/detail+selectedKb/
     versions/wizard/workbench/access表单），工作台与向导随详情一起卸载（其内部状态随之销毁）。
     已派发写的结果若未知（迟到/中止/代次失效）只登记未知台账并只读核对，绝不自动重发或在其他身份下重放。 -->
<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import RagKbIngestWizard from './RagKbIngestWizard.vue';
import RagKbRecallWorkbench from './RagKbRecallWorkbench.vue';
import {createKb,createKbGenerationFence,createKbWriteLedger,defaultWizardChunking,fetchKbDetail,fetchKbIndexVersions,fetchKbList,kbChunkingInput,kbFenced,putKbAccess,rollbackKbIndexVersion,type KbDetail,type KbFencedRead,type KbIndexVersion,type KbSummary,type KbUnknownWrite,type KbWriteKind} from '../rag-kb';

const props=defineProps<{token:string;initialKb?:string;initialAction?:string}>();
type Read<T>={kind:'ok';value:T}|{kind:'unavailable';message:string}|{kind:'failed';message:string};
// 身份代次（token 变化）与目标代次（切 KB）合一代次：任一变令旧请求失效；不要求物理断连，迟到响应由栅栏丢弃。
const fence=createKbGenerationFence(props.token);
const ledger=createKbWriteLedger();
const generationTick=ref(1);
const unknownWrites=ref<readonly KbUnknownWrite[]>([]);
const staleNotice='身份或目标已变化：本次结果已丢弃，未采用、未重发；请按当前身份重新读取。';

const list=ref<Read<KbSummary[]>|null>(null),listBusy=ref(false);
const newName=ref(''),newChunking=ref({strategy:defaultWizardChunking.strategy as string,size:String(defaultWizardChunking.size),overlap:String(defaultWizardChunking.overlap)}),createBusy=ref(false),createError=ref('');
const detail=ref<KbDetail|null>(null),detailRead=ref<Read<KbDetail>|null>(null),detailBusy=ref(false),selectedKb=ref<KbSummary|null>(null);
const versions=ref<KbIndexVersion[]>([]),versionsRead=ref<Read<KbIndexVersion[]>|null>(null),versionsBusy=ref(false);
const rollbackBusy=ref(0),rollbackMessage=ref(''),rollbackError=ref('');
const accessActive=ref(true),accessSubjects=ref(''),accessGroups=ref(''),accessRoles=ref(''),accessBusy=ref(false),accessMessage=ref(''),accessError=ref('');
const showWizard=ref(false);
const detailSection=ref<'overview'|'versions'|'access'>('overview');
const split=(value:string)=>value.split(/[\s,]+/).filter(Boolean);
/** 身份变化即清空六组敏感状态：不等新响应覆盖（同一tick内旧数据即不可见）。 */
function clearAll(){
 list.value=null;listBusy.value=false;
 detail.value=null;detailRead.value=null;detailBusy.value=false;
 selectedKb.value=null;
 versions.value=[];versionsRead.value=null;versionsBusy.value=false;
 rollbackBusy.value=0;rollbackMessage.value='';rollbackError.value='';
 accessActive.value=true;accessSubjects.value='';accessGroups.value='';accessRoles.value='';
 accessBusy.value=false;accessMessage.value='';accessError.value='';
 showWizard.value=false;detailSection.value='overview';
 createBusy.value=false;createError.value='';newName.value='';
}
// 令牌（身份/租户载体）变化：同步递增代次→中止在途→在途写转未知→清空全部旧状态。仅隐藏令牌字段不算修复。
watch(()=>props.token,next=>{
 if(!fence.updateIdentity(next))return;
 generationTick.value+=1;
 const abandoned=ledger.abandonAll();
 if(abandoned.length)unknownWrites.value=ledger.unknown;
 clearAll();
},{flush:'sync'});
onBeforeUnmount(()=>{fence.dispose();ledger.clear();acknowledgeAll();});
function acknowledgeAll(){unknownWrites.value=[];}
const syncUnknown=()=>{unknownWrites.value=ledger.unknown;};
function acknowledgeWrite(key:string){ledger.acknowledge(key);syncUnknown();}
/** 写结果登记：stale=结果未知（转未知台账，绝不重发）；其余=有确定结果。 */
function settleWrite(key:string,read:KbFencedRead<unknown>){
 if(read.kind==='stale'){ledger.abandon(key);syncUnknown();return;}
 ledger.settle(key);syncUnknown();
}
const writeLabel=(kind:KbWriteKind)=>kind==='create'?'创建KB':kind==='rollback'?'版本回滚':kind==='access'?'保存授权':kind==='upload'?'上传文档':'建索引版本';
// 向导内写入登记：派发时入台账，结束出账；身份切换时仍在途者统一转未知（不重发、不当未发生）。
function onWriteStart(payload:{request_id:string;kind:KbWriteKind;target?:string|null;detail?:string}){ledger.start({key:payload.request_id,kind:payload.kind,request_id:payload.request_id,target:payload.target??selectedKb.value?.kb_id??null,detail:payload.detail??''});}
function onWriteSettled(payload:{request_id:string;outcome:'known'|'unknown'}){
 if(payload.outcome==='unknown'){ledger.abandon(payload.request_id);syncUnknown();}else ledger.settle(payload.request_id);
}
async function loadList(){
 if(listBusy.value||!props.token.trim())return;
 listBusy.value=true;
 const read=await kbFenced(fence,({token,signal})=>fetchKbList({token,signal}));
 if(read.kind==='stale')return; // 迟到成功/错误一律丢弃：不赋值、不重试、不补拉
 listBusy.value=false;
 list.value=read;
}
async function create(){
 if(createBusy.value)return;
 createBusy.value=true;createError.value='';
 const name=newName.value.trim();
 if(!name||name.length>128){createError.value='KB名称须为1-128字符';createBusy.value=false;return;}
 let chunking;
 try{chunking=kbChunkingInput(newChunking.value);}catch(e){createError.value=String(e);createBusy.value=false;return;}
 const requestId=crypto.randomUUID();
 ledger.start({key:requestId,kind:'create',request_id:requestId,target:null,detail:'创建KB「'+name+'」'});
 const read=await kbFenced(fence,({token,signal})=>createKb({request_id:requestId,name,chunking},{token,signal}));
 settleWrite(requestId,read);
 if(read.kind==='stale'){createBusy.value=false;createError.value=staleNotice;return;} // 不得在别的身份下 openDetail
 createBusy.value=false;
 if(read.kind!=='ok'){createError.value=read.message;return;}
 newName.value='';
 await loadList();
 await openDetail(read.value);
}
async function openDetail(kb:KbSummary){
 fence.updateTarget(kb.kb_id); // 目标代次递增：旧KB的在途详情/版本响应随即失效
 generationTick.value+=1;
 selectedKb.value=kb;detail.value=null;detailRead.value=null;versions.value=[];versionsRead.value=null;accessMessage.value='';accessError.value='';rollbackMessage.value='';rollbackError.value='';showWizard.value=false;
 detailSection.value='overview';
 await refreshDetail(kb.kb_id);
}
async function refreshDetail(kbId:string){
 detailBusy.value=true;
 const read=await kbFenced(fence,({token,signal})=>fetchKbDetail(kbId,{token,signal}));
 if(read.kind==='stale')return; // 迟到响应不得赋值，也不得触发 refreshVersions 产生新身份下的请求
 detailBusy.value=false;
 if(read.kind==='ok'&&read.value.kb.kb_id!==kbId){detailRead.value={kind:'failed',message:'KB详情与目标不一致，已丢弃。'};return;}
 detailRead.value=read;
 if(read.kind==='ok'){
  detail.value=read.value;selectedKb.value=read.value.kb;
  accessActive.value=read.value.kb.active;
  accessSubjects.value=(read.value.kb.subjects??[]).join('\n');
  accessGroups.value=(read.value.kb.groups??[]).join('\n');
  accessRoles.value=(read.value.kb.roles??[]).join('\n');
 }
 await refreshVersions(kbId);
}
async function refreshVersions(kbId:string){
 versionsBusy.value=true;
 const read=await kbFenced(fence,({token,signal})=>fetchKbIndexVersions(kbId,{token,signal}));
 if(read.kind==='stale')return;
 versionsBusy.value=false;
 versionsRead.value=read;
 if(read.kind==='ok')versions.value=read.value;
}
async function rollback(version:KbIndexVersion){
 if(rollbackBusy.value||!selectedKb.value)return;
 if(!window.confirm('确认回滚到 v'+version.version+'？这是权威版本状态迁移（RB01语义），不重建索引。'))return;
 const key=crypto.randomUUID(),target=selectedKb.value.kb_id;
 rollbackBusy.value=version.version;rollbackError.value='';rollbackMessage.value='';
 ledger.start({key,kind:'rollback',request_id:null,target,detail:'回滚到 v'+version.version});
 const read=await kbFenced(fence,({token,signal})=>rollbackKbIndexVersion(target,version.version,{token,signal}));
 settleWrite(key,read);
 if(read.kind==='stale'){rollbackBusy.value=0;rollbackError.value=staleNotice;return;}
 rollbackBusy.value=0;
 if(read.kind!=='ok'){rollbackError.value=read.message;return;}
 rollbackMessage.value='已回滚：当前生效版本 v'+read.value.active_version+'（digest不变：'+read.value.index_digest.slice(0,12)+'…；被retired：'+(read.value.retired.map(v=>'v'+v).join('、')||'无')+'）。';
 await refreshDetail(target);
}
async function saveAccess(){
 if(!selectedKb.value||accessBusy.value)return;
 const key=crypto.randomUUID(),target=selectedKb.value.kb_id;
 accessBusy.value=true;accessError.value='';accessMessage.value='';
 ledger.start({key,kind:'access',request_id:null,target,detail:'保存KB授权'});
 const read=await kbFenced(fence,({token,signal})=>putKbAccess(target,{active:accessActive.value,subjects:split(accessSubjects.value),groups:split(accessGroups.value),roles:split(accessRoles.value)},{token,signal}));
 settleWrite(key,read);
 if(read.kind==='stale'){accessBusy.value=false;accessError.value=staleNotice;return;}
 accessBusy.value=false;
 if(read.kind!=='ok'){accessError.value=read.message;return;}
 accessMessage.value='KB授权已更新（权威行回读一致）。';
 await refreshDetail(target);
}
function onVersionBuilt(){if(selectedKb.value)void refreshDetail(selectedKb.value.kb_id);}
watch(()=>[props.initialKb,props.token],()=>{if(props.initialKb&&props.token.trim())void openInitial(props.initialKb!);},{immediate:true});
async function openInitial(kbId:string){
 if(!props.token.trim()||listBusy.value)return;
 // 经D8修复跳转进入：直接按ID读详情；KB不可见（未授权/不存在）时服务端如实拒绝。
 fence.updateTarget(kbId);
 generationTick.value+=1;
 detailBusy.value=true;detail.value=null;detailRead.value=null;
 const read=await kbFenced(fence,({token,signal})=>fetchKbDetail(kbId,{token,signal}));
 if(read.kind==='stale')return;
 detailBusy.value=false;
 detailRead.value=read;
 if(read.kind==='ok'&&read.value.kb.kb_id===kbId){selectedKb.value=read.value.kb;detail.value=read.value;await refreshVersions(kbId);detailSection.value=props.initialAction==='authorize'?'access':'overview';if(props.initialAction==='index')showWizard.value=true;}
}
const versionsSorted=computed(()=>[...versions.value].sort((a,b)=>b.version-a.version));
// 工作台/向导随"身份代次+目标KB+生效版本"重建：切身份或切KB即销毁其内部状态（召回/评测集/回执/向导进度）。
const workbenchKey=computed(()=>[generationTick.value,selectedKb.value?.kb_id??'',selectedKb.value?.active_version??''].join('|'));
const wizardKey=computed(()=>[generationTick.value,selectedKb.value?.kb_id??''].join('|'));
</script>
<template>
 <div class="kb-manager">
  <section v-if="unknownWrites.length" class="panel warning" aria-label="知识库未确认写入">
   <h3>存在未确认的知识库写入（不自动重发）</h3>
   <p class="muted">下列写入在结果返回前身份或目标已变化：结果未知，既未采用也未重发，更没有当作"未发生"。请用原身份只读核对对应KB详情/版本（或KB列表）后收口。</p>
   <ul class="kb-unknown"><li v-for="row in unknownWrites" :key="row.key">{{writeLabel(row.kind)}} · {{row.detail||'—'}} · 请求 {{row.request_id??row.key}}<button type="button" @click="acknowledgeWrite(row.key)">已只读核对，收口</button></li></ul>
  </section>
  <section class="panel" aria-label="知识库列表">
   <div class="section-heading"><h3>知识库（KB）列表</h3><button type="button" :disabled="listBusy||!token.trim()" @click="loadList">读取KB列表</button></div>
   <p class="muted">列表字段（文档数/当前索引版本/挂载Agent数/状态）全部来自服务端权威聚合；未读取前不展示任何清单。身份变化会立即清空本页全部旧数据。</p>
   <p v-if="list?.kind==='unavailable'" role="alert">KB列表API未接：{{list.message}}</p>
   <p v-else-if="list?.kind==='failed'" role="alert" class="error">KB列表读取失败：{{list.message}}</p>
   <div v-else-if="list?.kind==='ok'&&list.value.length" class="table-scroll" tabindex="0"><table><thead><tr><th>名称</th><th>文档数</th><th>当前索引版本</th><th>挂载Agent数</th><th>状态</th><th>操作</th></tr></thead><tbody>
    <tr v-for="kb in list.value" :key="kb.kb_id">
     <td>{{kb.name}}<small class="block muted">{{kb.kb_id}} · owner {{kb.owner}}</small></td>
     <td>{{kb.document_count}}</td>
     <td>{{kb.active_version?('v'+kb.active_version):'未建索引'}}</td>
     <td>{{kb.mount_count}}</td>
     <td><span :class="['badge',kb.active?'':'warning']">{{kb.active?'启用':'停用'}}</span></td>
     <td><button type="button" :disabled="detailBusy" @click="openDetail(kb)">详情</button></td>
    </tr>
   </tbody></table></div>
   <p v-else-if="list?.kind==='ok'" class="muted">当前授权下没有可见知识库；不能推断知识库为空。</p>
   <details class="kb-create"><summary>创建知识库（最小字段显式提交）</summary>
    <div class="form-grid">
     <label>KB名称<input v-model="newName" maxlength="128" placeholder="例如：客服知识库A" /></label>
     <label>切分策略<select v-model="newChunking.strategy"><option value="char-fixed">固定长度窗口</option><option value="paragraph">段落感知合并</option></select></label>
     <label>块大小<input v-model="newChunking.size" type="number" min="128" max="1024" /></label>
     <label>重叠<input v-model="newChunking.overlap" type="number" min="0" max="512" /></label>
    </div>
    <button class="primary" type="button" :disabled="createBusy||!newName.trim()" @click="create">创建KB</button>
    <p v-if="createError" role="alert" class="error">{{createError}}</p>
    <p class="muted">KB级切分配置持久化于权威行；后续索引版本按此配置构建（向导中可改，改配置=新版本）。</p>
   </details>
  </section>
  <template v-if="selectedKb">
   <nav class="filter-bar" aria-label="KB详情切换">
    <button :class="{'is-selected':detailSection==='overview'}" @click="detailSection='overview'">文档管理</button>
    <button :class="{'is-selected':detailSection==='versions'}" @click="detailSection='versions'">版本历史与回滚</button>
    <button :class="{'is-selected':detailSection==='access'}" @click="detailSection='access'">授权</button>
   </nav>
   <section v-if="detailSection==='overview'" class="panel" aria-label="KB详情概览">
    <div class="section-heading"><h3>{{selectedKb.name}} · 文档管理</h3><div><button type="button" :disabled="detailBusy" @click="refreshDetail(selectedKb.kb_id)">刷新详情</button><button type="button" @click="showWizard=!showWizard">{{showWizard?'收起向导':'摄取向导 / 重索引（新版本）'}}</button></div></div>
    <p v-if="detailRead?.kind==='unavailable'" role="alert">KB详情API未接：{{detailRead.message}}</p>
    <p v-else-if="detailRead?.kind==='failed'" role="alert" class="error">KB详情读取失败：{{detailRead.message}}</p>
    <template v-if="detail">
     <p>rev{{detail.kb.revision}} · 创建 {{detail.kb.created_at}} · 当前生效 {{detail.kb.active_version?('v'+detail.kb.active_version):'未建索引'}}</p>
     <div v-if="detail.documents.length" class="table-scroll" tabindex="0"><table><thead><tr><th>文档</th><th>格式</th><th>解析状态</th><th>内容摘要</th></tr></thead><tbody>
      <tr v-for="doc in detail.documents" :key="doc.kb_doc_id"><td>{{doc.filename}}</td><td>{{doc.format}}</td><td><span :class="['badge',doc.parse_status==='parsed'?'':'warning']">{{doc.parse_status}}</span></td><td><small class="mono">{{doc.content_sha256}}</small></td></tr>
     </tbody></table></div>
     <p v-else class="muted">该KB尚无成员文档；经摄取向导上传。</p>
     <p class="muted">重索引/新增文档/改切分/换模型都产生新的不可变索引版本，不原地覆盖；向导内预览必经、确认后才建索引。</p>
    </template>
    <RagKbIngestWizard v-if="showWizard" :key="wizardKey" :token="token" :kb="selectedKb" @version-built="onVersionBuilt" @write-start="onWriteStart" @write-settled="onWriteSettled" />
    <RagKbRecallWorkbench v-if="detail&&detail.kb.active_version" :key="workbenchKey" :token="token" :kb="selectedKb" :versions="versions" />
    <p v-else-if="detail" class="muted">当前KB尚无生效索引版本；先完成摄取向导再进入召回测试。</p>
   </section>
   <section v-if="detailSection==='versions'" class="panel" aria-label="版本历史">
    <div class="section-heading"><h3>{{selectedKb.name}} · 版本历史</h3><button type="button" :disabled="versionsBusy" @click="refreshVersions(selectedKb.kb_id)">刷新版本</button></div>
    <p v-if="versionsRead?.kind==='unavailable'" role="alert">版本API未接：{{versionsRead.message}}</p>
    <p v-else-if="versionsRead?.kind==='failed'" role="alert" class="error">版本读取失败：{{versionsRead.message}}</p>
    <p v-if="rollbackMessage" role="status">{{rollbackMessage}}</p><p v-if="rollbackError" role="alert" class="error">{{rollbackError}}</p>
    <div v-if="versionsSorted.length" class="table-scroll" tabindex="0"><table><thead><tr><th>版本</th><th>状态</th><th>切分（参数入版本）</th><th>模型指纹</th><th>块数</th><th>成员</th><th>索引digest</th><th>操作</th></tr></thead><tbody>
     <tr v-for="row in versionsSorted" :key="row.version">
      <td>v{{row.version}}<small class="block muted">{{row.created_at}}</small></td>
      <td><span :class="['badge',row.version===selectedKb.active_version?'':'']">{{row.version===selectedKb.active_version?'当前生效':row.status}}</span></td>
      <td>{{row.chunking_version}}<small class="block muted">{{row.chunking.strategy}} · {{row.chunking.size}}/{{row.chunking.overlap}}</small></td>
      <td><small class="mono">{{row.embedding.source}} · {{row.embedding.dimensions}}维 · {{row.embedding.fingerprint.slice(0,12)}}…</small></td>
      <td>{{row.chunk_count}}</td>
      <td>{{row.document_count??row.documents.length}}</td>
      <td><small class="mono">{{row.index_digest.slice(0,16)}}…</small></td>
      <td><button v-if="row.version!==selectedKb.active_version" type="button" :disabled="rollbackBusy===row.version" @click="rollback(row)">{{rollbackBusy===row.version?'回滚中…':'回滚到此版本'}}</button><span v-else class="muted">—</span></td>
     </tr>
    </tbody></table></div>
    <p v-else-if="versionsRead?.kind==='ok'" class="muted">尚无索引版本；经向导创建。</p>
    <p class="muted">每次切分/模型/文档集变更产生新版本；版本字段（digest/快照/指纹）不可变。回滚为权威状态迁移（RB01语义），不重建索引、digest不变。</p>
   </section>
   <section v-if="detailSection==='access'" class="panel" aria-label="KB授权">
    <h3>{{selectedKb.name}} · 授权</h3>
    <p class="muted">沿既有文档access语义（active/subjects/groups/roles）；仅owner可改，停用或撤权将阻止后续检索/挂载核验。编辑框按权威详情回读的当前授权预填；详情未携带授权字段时以空值起点，保存为全量覆盖。</p>
    <fieldset :disabled="accessBusy">
     <label class="check"><input v-model="accessActive" type="checkbox" />KB启用</label>
     <div class="form-grid">
      <label>授权用户主体<textarea v-model="accessSubjects" rows="3" placeholder="human:alice，每行或逗号分隔" /></label>
      <label>授权用户组<textarea v-model="accessGroups" rows="3" /></label>
      <label>授权用户角色<textarea v-model="accessRoles" rows="3" /></label>
     </div>
     <button class="primary" type="button" :disabled="accessBusy" @click="saveAccess">保存KB授权</button>
    </fieldset>
    <p v-if="accessError" role="alert" class="error">{{accessError}}</p><p v-if="accessMessage" role="status">{{accessMessage}}</p>
   </section>
  </template>
 </div>
</template>
<style scoped>
.kb-manager{display:grid;gap:16px}.kb-create{border:1px solid var(--border,#dfe3e8);border-radius:8px;padding:10px}.kb-unknown{padding-left:18px;margin:8px 0}.kb-unknown li{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.mono{font-family:monospace;font-size:12px;overflow-wrap:anywhere}
</style>
