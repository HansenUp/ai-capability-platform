<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,reactive,ref,watch} from 'vue';
import {agentManagementRole,agentReadFailure,parseAgentRows,type AgentReadFailure} from '../agent-list-state';
import AgentPreflight from '../components/AgentPreflight.vue';
import {consoleRequest,presentation,savedOperator,type AgentVersion} from '../console-client';
const op=reactive(savedOperator()),identity=reactive({...op}),rows=ref<AgentVersion[]>([]),busy=ref(false),issue=ref<AgentReadFailure|null>(null),loaded=ref(false),selectionError=ref('');
const canManage=computed(()=>agentManagementRole(op.role));
const filters=reactive({search:'',status:'',owner:'',department:'',harness:'',model:''});
const selections=ref<string[]>([]);
const selectedItems=computed(()=>selections.value.map(key=>JSON.parse(key) as {agent_id:string;version:string}));
function selectionKey(row:AgentVersion){return JSON.stringify({agent_id:row.agent_id,version:row.version});}
function selectRow(row:AgentVersion,checked:boolean){const key=selectionKey(row);if(checked&&!selections.value.includes(key)){if(selections.value.length>=20){selectionError.value='单次预检最多选择20个版本。';return;}selections.value.push(key);}else if(!checked)selections.value=selections.value.filter(k=>k!==key);}
const sort=ref('name'),page=ref(1);let controller:AbortController|null=null,generation=0;
const options=(field:string)=>[...new Set(rows.value.map(r=>field==='harness'?r.harness:field==='model'?r.model_alias:presentation(r)[field]).filter((v):v is string=>!!v))].sort();
const filtered=computed(()=>rows.value.filter(r=>{const meta=presentation(r);return (!filters.search||`${r.agent_id} ${meta.name??''}`.toLowerCase().includes(filters.search.toLowerCase()))&&(!filters.status||r.status===filters.status)&&(!filters.owner||meta.owner===filters.owner)&&(!filters.department||meta.department===filters.department)&&(!filters.harness||r.harness===filters.harness)&&(!filters.model||r.model_alias===filters.model);}).sort((a,b)=>(sort.value==='status'?a.status.localeCompare(b.status):(presentation(a).name||a.agent_id).localeCompare(presentation(b).name||b.agent_id))||a.agent_id.localeCompare(b.agent_id)||b.version.localeCompare(a.version,undefined,{numeric:true})));
const visible=computed(()=>filtered.value.slice((page.value-1)*15,page.value*15));
watch([()=>JSON.stringify(filters),sort],()=>{page.value=1;});
watch(()=>filtered.value.length,()=>{page.value=Math.min(page.value,Math.max(1,Math.ceil(filtered.value.length/15)));});
async function load(){
 if(busy.value)return;
 const current=++generation,active=new AbortController();controller?.abort();controller=active;
 busy.value=true;issue.value=null;selectionError.value='';loaded.value=false;rows.value=[];selections.value=[];
 try{
  const value=await consoleRequest<unknown>(op,'/agents','GET',undefined,AbortSignal.any([active.signal,AbortSignal.timeout(15000)]));
  if(current!==generation)return;
  rows.value=parseAgentRows(value);loaded.value=true;page.value=1;
 }catch(error){if(current===generation&&!active.signal.aborted)issue.value=agentReadFailure(error);}
 finally{if(current===generation){busy.value=false;controller=null;}}
}
function applyIdentity(){if(busy.value)return;Object.assign(op,identity);try{localStorage.setItem('console.operator',JSON.stringify(op));}catch{}void load();}
function reset(){Object.assign(filters,{search:'',status:'',owner:'',department:'',harness:'',model:''});page.value=1;}
onMounted(load);onBeforeUnmount(()=>{generation++;controller?.abort();});
</script>
<template>
 <div class="page-heading"><div><h1>Agent 列表</h1><p class="muted">管理可访问的 Agent 与版本，从草稿配置到调试、发布与灰度。</p></div><router-link v-if="canManage" class="button" to="/manage/builder">零代码搭建</router-link><router-link v-if="canManage" class="button" to="/manage/builder-assistant">辅助搭建</router-link><router-link v-if="canManage" class="button primary" to="/manage/builder">新建 Agent</router-link></div>
 <details class="identity-settings"><summary>当前工作身份：{{op.tenant}} / {{op.user}} / {{op.role}}</summary><form @submit.prevent="applyIdentity"><label>用户<input v-model="identity.user" :disabled="busy" required /></label><label>角色<select v-model="identity.role" aria-label="工作角色" :disabled="busy"><option v-for="r in ['USER','ADMIN','TENANT_ADMIN','PLATFORM_ADMIN']" :key="r">{{r}}</option></select></label><label>租户<input v-model="identity.tenant" :disabled="busy" required /></label><button :disabled="busy">应用并刷新</button></form><small>本机开发身份，服务端仍校验角色、归属与租户。</small></details>
 <p v-if="!canManage" class="muted">当前身份没有 Agent 配置管理入口。页面读取仍由服务端检查角色、租户与归属；需要管理权限时请联系管理员。</p>
 <section v-if="issue" class="agent-read-state" role="alert"><h2>{{issue.title}}</h2><p>{{issue.detail}}</p><button type="button" :disabled="busy" @click="load">使用当前身份重新读取</button></section>
 <p v-if="selectionError" role="alert">{{selectionError}}</p>
 <section class="panel agent-list-panel" aria-label="Agent 管理列表" :aria-busy="busy"><div class="filter-bar"><input v-model="filters.search" aria-label="搜索名称或编号" placeholder="搜索名称或编号" @input="page=1" /><select v-model="filters.status" aria-label="状态筛选" @change="page=1"><option value="">全部状态</option><option value="draft">草稿</option><option value="published">已发布</option><option value="retired">已退役</option></select><select v-for="field in (['owner','department','harness','model'] as const)" :key="field" v-model="filters[field]" :aria-label="{owner:'Owner筛选',department:'部门筛选',harness:'Harness筛选',model:'模型筛选'}[field]" @change="page=1"><option value="">{{{owner:'全部 Owner',department:'全部部门',harness:'全部 Harness',model:'全部模型'}[field]}}</option><option v-for="v in options(field)" :key="v">{{v}}</option></select><button @click="reset">重置</button><button :disabled="busy" @click="load">刷新列表</button></div>
 <p v-if="busy" role="status" class="agent-loading">正在读取当前身份可见的 Agent 版本…</p><div v-if="loaded" class="list-summary"><span>共 {{new Set(filtered.map(r=>r.agent_id)).size}} 个 Agent · {{filtered.length}} 个版本</span><label>排序 <select v-model="sort"><option value="name">名称</option><option value="status">状态</option></select></label></div>
 <div v-if="loaded&&visible.length" class="table-scroll" tabindex="0" aria-label="Agent版本表，可横向滚动"><table><caption class="visually-hidden">当前筛选条件下的 Agent 版本</caption><thead><tr><th>选择</th><th>Agent / 版本</th><th>状态</th><th>Owner / 部门</th><th>Harness / 模型</th><th>灰度</th><th>操作</th></tr></thead><tbody><tr v-for="r in visible" :key="r.agent_id+'@'+r.version"><td><input :disabled="!canManage" type="checkbox" :aria-label="'选择版本 '+r.agent_id+'@'+r.version" :checked="selections.includes(selectionKey(r))" @change="selectRow(r,($event.target as HTMLInputElement).checked)" /></td><td><strong>{{presentation(r).name||r.agent_id}}</strong><small class="block muted">{{r.agent_id}} · v{{r.version}}</small></td><td><span class="badge" :class="r.status">{{{draft:'草稿',published:'已发布',retired:'已退役'}[r.status]||r.status}}</span></td><td>{{presentation(r).owner||'未设置'}}<small class="block muted">{{presentation(r).department||'未设置'}}</small></td><td>{{r.harness||'默认'}}<small class="block muted">{{r.model_alias}}</small></td><td>{{r.canary.percent}}%</td><td class="row-actions"><router-link v-if="canManage" :to="{path:'/manage/builder',query:{agent:r.agent_id,version:r.version}}">{{r.status==='draft'?'编辑草稿':'复制新版本'}}</router-link><router-link v-if="r.status==='draft'" :to="{path:'/manage/draft-debug',query:{agent:r.agent_id,version:r.version}}">草稿试跑</router-link><router-link :to="{path:'/manage/debug-preflight',query:{agent:r.agent_id,version:r.version}}">只读预检</router-link><router-link v-if="r.status==='published'" :to="{path:'/manage/debug',query:{agent:r.agent_id}}">试跑已发布版</router-link><router-link :to="{path:'/manage/releases',query:{agent:r.agent_id,version:r.version}}">评测与发布</router-link></td></tr></tbody></table></div>
 <section v-if="loaded&&!visible.length" class="empty-state" role="status"><h2>{{rows.length?'没有符合筛选条件的版本':'当前身份下没有可见 Agent'}}</h2><p>{{rows.length?'调整筛选条件，或清除筛选查看本次已读取的全部版本。':'本次读取成功，但没有可展示的版本；不能据此推断其他主体或租户的资源。'}}</p><button v-if="rows.length" type="button" @click="reset">清除筛选条件</button><router-link v-else-if="canManage" class="button" to="/manage/builder">创建第一个 Agent 草稿</router-link></section><div v-if="loaded&&filtered.length" class="pagination"><button :disabled="page===1" @click="page--">上一页</button><span>第 {{page}} / {{Math.max(1,Math.ceil(filtered.length/15))}} 页</span><button :disabled="page*15>=filtered.length" @click="page++">下一页</button></div></section>
 <p v-if="selectedItems.length"><router-link class="button primary" :to="{path:'/manage/lifecycle',query:{targets:JSON.stringify(selectedItems)}}">管理所选版本批次</router-link></p>
 <AgentPreflight v-if="selectedItems.length" :items="selectedItems" :operator="op" />
 <p class="muted">Owner 与部门显示草稿中的业务描述；实际管理归属由服务端授权决定。调用趋势与错误率需接入真实观测数据，当前不填充模拟指标。</p>
</template>

<style scoped>
.agent-read-state{margin:16px 0;padding:16px;border:1px solid var(--border);border-radius:8px;background:var(--surface,#f7f9f7)}
.agent-read-state h2,.empty-state h2{font-size:15px;margin:0 0 8px}.agent-read-state p,.empty-state p{margin:0 0 12px;overflow-wrap:anywhere}.agent-loading{padding:14px 0}.table-scroll:focus-visible{outline:2px solid var(--accent,#315e58);outline-offset:3px}.visually-hidden{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}.row-actions{white-space:normal;min-width:230px}.row-actions a{display:inline-block;margin-bottom:6px}.page-heading,.list-summary,.pagination{min-width:0}.filter-bar input,.filter-bar select{max-width:100%}@media(max-width:700px){.filter-bar>*{flex:1 1 135px;min-width:0}.filter-bar button{flex-grow:0}.pagination{justify-content:center}.identity-settings form label{min-width:0;max-width:100%}}
</style>
