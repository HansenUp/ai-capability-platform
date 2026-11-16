<!-- 统一能力目录 · 工具Tab：MCP Server 注册卡（登记+服务端真实探活+激活状态）、连接器列表/详情/探活/激活、
     能力条目目录（列表+行展开详情）与 section48 绑定授权（ADMIN）。
     全部数据经 gateway-catalog adapter 走 Console 转发（TODO(B2-contract)）；转发未接（404/405/501）时如实显示"未接"，
     本页无任何常量目录数据；探活/写规范校验/激活判定全部在服务端，前端只呈现结果。 -->
<script setup lang="ts">
import {computed,reactive,ref,watch} from 'vue';
import type {Operator} from '../console-client';
import CapabilityInvokeBench from './CapabilityInvokeBench.vue';
import CapabilitySchemaSync from './CapabilitySchemaSync.vue';
import {activateMcpVersion,capabilityUpsertInput,deleteAgentBinding,fetchAgentBindings,fetchAgentVisibleTools,fetchConnectorDetail,fetchConnectors,mcpRegistrationInput,probeMcpServer,putAgentBinding,registerMcpServer,upsertCapability,type AgentVisibleTool,type CatalogBinding,type CatalogCapability,type CatalogConnector,type CatalogConnectorDetail,type CatalogRead} from '../gateway-catalog';

const props=defineProps<{op:Operator;token:string}>();
const isAdmin=computed(()=>['TENANT_ADMIN','PLATFORM_ADMIN'].includes(props.op.role));

let generation=0;
const visible=ref<CatalogRead<AgentVisibleTool[]>|null>(null);
const connectors=ref<CatalogRead<CatalogConnector[]>|null>(null);
const detail=ref<CatalogRead<CatalogConnectorDetail[]>|null>(null);
const detailName=ref('');
const bindings=ref<CatalogRead<CatalogBinding[]>|null>(null);
const regResult=ref<CatalogRead<CatalogConnector>|null>(null);
const probeResult=ref<CatalogRead<CatalogConnectorDetail>|null>(null);
const activateResult=ref<CatalogRead<CatalogConnectorDetail>|null>(null);
const upsertResult=ref<CatalogRead<CatalogCapability>|null>(null);
const bindResult=ref<CatalogRead<CatalogBinding>|null>(null);
const busy=ref(false),issue=ref(''),capsError=ref('');
const openCap=ref<string|null>(null);
const reg=reactive({name:'',endpoint:'',protocol:'streamable-http',auth_type:'inherit',system:'',version:'1'});
const upsert=reactive({id:'',name:'',description:'',risk_level:'read',data_class:'internal',system:'',owner:'',version:'',connector:'',compensate_tool:''});
const bindForm=reactive({agent:'',capability:'',kind:'core' as 'core'|'discoverable'});
// 能力条目读取是**按 Agent 的第一级发现投影**（网关 GET /capabilities 必须带 subject+agent）：
// 不再发送无主体的裸列表请求（后端按契约 422 拒绝，页面曾因此永远读不到条目）。
const discover=reactive({subject:'',agent:''});

function invalidate(){generation++;visible.value=null;connectors.value=null;detail.value=null;detailName.value='';bindings.value=null;regResult.value=null;probeResult.value=null;activateResult.value=null;upsertResult.value=null;bindResult.value=null;openCap.value=null;issue.value='';busy.value=false;}
watch(()=>[props.op.user,props.op.role,props.op.tenant,props.token],invalidate);
const rows=computed(()=>visible.value&&visible.value.kind==='ok'?visible.value.value:[]);
const connectorRows=computed(()=>connectors.value&&connectors.value.kind==='ok'?connectors.value.value:[]);
const badMessage=(read:CatalogRead<unknown>|null):string=>read&&read.kind!=='ok'?read.message:'';
const capsMessage=computed(()=>badMessage(visible.value));
const connectorsMessage=computed(()=>badMessage(connectors.value));
const detailMessage=computed(()=>badMessage(detail.value));
interface Note{ok:boolean;text:string}
const regNote=computed<Note|null>(()=>{
 const read=regResult.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 const c=read.value;
 return {ok:true,text:`已登记 ${c.name}@${c.version} · 激活状态 ${c.status} · 健康 ${c.health}${c.manifest_hash?' · manifest '+c.manifest_hash.slice(0,12):''}${c.last_error?' · 失败原因 '+c.last_error:''}（探活与写规范校验由网关完成；失败保持 inactive 不会激活）`};
});
const probeNote=computed<Note|null>(()=>{
 const read=probeResult.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 const c=read.value;
 return {ok:true,text:`探活完成：${c.status} · ${c.health} · 工具 ${c.tools.length} 个${c.last_error?' · '+c.last_error:''}`};
});
const activateNote=computed<Note|null>(()=>{
 const read=activateResult.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 const c=read.value;
 return {ok:true,text:`激活结果：${c.status}${c.last_error?' · '+c.last_error:''}（探活不通过不会切换 active）`};
});
const upsertNote=computed<Note|null>(()=>{
 const read=upsertResult.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 const c=read.value;
 return {ok:true,text:`已登记 ${c.id} · ${c.name} · ${c.status}`};
});
const bindNote=computed<Note|null>(()=>{
 const read=bindResult.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 const b=read.value;
 return {ok:true,text:`已绑定 ${b.agent_id} → ${b.capability_id}（${b.kind}）`};
});
const bindingsNote=computed<Note|null>(()=>{
 const read=bindings.value;
 if(!read)return null;
 if(read.kind!=='ok')return {ok:false,text:read.message};
 return {ok:true,text:`该Agent共 ${read.value.length} 条绑定：`+read.value.map(b=>`${b.capability_id}（${b.kind}）`).join(' ')};
});
const detailVersions=computed(()=>detail.value&&detail.value.kind==='ok'?detail.value.value:[]);
/** ref.value 的属性窄化不跨闭包赋值可靠，用显式谓词检查（不用CFA）。 */
const isOkRead=<T,>(read:CatalogRead<T>|null):read is {kind:'ok';value:T}=>!!read&&read.kind==='ok';

/** 串行执行目录动作：忙时不重入；身份/令牌变化后（generation已前进）丢弃过期回执。 */
async function run<T>(apply:(read:CatalogRead<T>)=>void,action:()=>Promise<CatalogRead<T>>):Promise<void>{
 if(busy.value)return;
 const current=generation;busy.value=true;issue.value='';
 try{apply(await action());}
 catch(e){if(current===generation)issue.value=String(e);}
 finally{if(current===generation)busy.value=false;}
}
async function loadCapabilities(){
 const subject=discover.subject.trim(),agent=discover.agent.trim();
 if(!subject||!agent){visible.value=null;issue.value='';capsError.value='请先填写发现主体（subject，如 human:alice）与目标 Agent；能力条目按该 Agent 的 core 绑定投影，未发起读取。';return;}
 capsError.value='';
 const g=generation;await run(read=>{if(g===generation)visible.value=read;},()=>fetchAgentVisibleTools(props.op,props.token,{subject,agent}));
}
async function loadConnectors(){const g=generation;await run(read=>{if(g===generation){connectors.value=read;detail.value=null;detailName.value='';}},()=>fetchConnectors(props.op,props.token));}
async function toggleDetail(name:string){
 if(detailName.value===name){detailName.value='';detail.value=null;return;}
 detailName.value=name;detail.value=null;
 const g=generation;await run(read=>{if(g===generation&&detailName.value===name)detail.value=read;},()=>fetchConnectorDetail(name,props.op,props.token));
}
async function register(){
 regResult.value=null;
 let input;
 try{input=mcpRegistrationInput(reg);}
 catch(e){regResult.value={kind:'failed',message:String(e)};return;}
 const g=generation;
 await run(read=>{if(g===generation)regResult.value=read;},()=>registerMcpServer(input,props.op,props.token));
 if(g===generation&&isOkRead(regResult.value))await loadConnectors();
}
async function probe(name:string){
 probeResult.value=null;const g=generation;
 await run(read=>{if(g===generation)probeResult.value=read;},()=>probeMcpServer(name,props.op,props.token));
 if(g===generation)await loadConnectors();
}
async function activate(name:string,version:string){
 activateResult.value=null;const g=generation;
 await run(read=>{if(g===generation)activateResult.value=read;},()=>activateMcpVersion(name,version,props.op,props.token));
 if(g===generation){await loadConnectors();if(detailName.value===name){await toggleDetail(name);await toggleDetail(name);}}
}
async function submitCapability(){
 upsertResult.value=null;
 let input;
 try{input=capabilityUpsertInput(upsert);}
 catch(e){upsertResult.value={kind:'failed',message:String(e)};return;}
 const g=generation;
 await run(read=>{if(g===generation)upsertResult.value=read;},()=>upsertCapability(input,props.op,props.token));
 if(g===generation&&isOkRead(upsertResult.value))await loadCapabilities();
}
async function bind(c:AgentVisibleTool){
 if(!bindForm.agent.trim()){bindResult.value={kind:'failed',message:'请先填写要绑定的 Agent ID。'};return;}
 bindForm.capability=c.capability_id;bindResult.value=null;const g=generation;
 await run(read=>{if(g===generation)bindResult.value=read;},()=>putAgentBinding(bindForm.agent.trim(),c.capability_id,bindForm.kind,props.op,props.token));
}
/** 撤权（C-CAP-09 页面动作）：解除该 Agent 的能力绑定；网关 published 过滤仍是发现/执行面权威。 */
async function unbind(c:AgentVisibleTool){
 if(!bindForm.agent.trim()){bindResult.value={kind:'failed',message:'请先填写要撤权的 Agent ID。'};return;}
 if(!confirm(`解除 ${bindForm.agent.trim()} 与 ${c.capability_id} 的 ${bindForm.kind} 绑定？该操作即时生效（执行面每次调用仍由策略判定）。`))return;
 bindForm.capability=c.capability_id;bindResult.value=null;const g=generation;
 await run(read=>{if(g===generation)bindResult.value=read.kind==='ok'?{kind:'ok',value:{agent_id:bindForm.agent.trim(),capability_id:c.capability_id,kind:bindForm.kind}}:read as never;},
  ()=>deleteAgentBinding(bindForm.agent.trim(),c.capability_id,bindForm.kind,props.op,props.token));
 if(g===generation)await loadBindings();
}
async function loadBindings(){
 if(!bindForm.agent.trim()){bindings.value={kind:'failed',message:'请先填写要查询的 Agent ID。'};return;}
 bindings.value=null;const g=generation;
 await run(read=>{if(g===generation)bindings.value=read;},()=>fetchAgentBindings(bindForm.agent.trim(),props.op,props.token));
}
</script>
<template>
  <p class="muted">能力条目、连接器与绑定的读写经 Console 转发能力网关（TODO(B2-contract)：B2 契约接线中）：转发路由未接（HTTP 404/405/501）时如实显示"未接"，本页不展示任何占位数据；探活、写规范校验、激活与绑定权限判定全部在服务端完成。</p>
  <p v-if="issue" role="alert">{{issue}}</p>

  <section class="panel" aria-label="MCP Server 注册">
    <p class="page-kicker">能力录入 · MCP</p><h3>MCP Server 注册（登记 + 服务端真实探活）</h3>
    <p class="muted">填写本地回环 server（127.0.0.1/localhost）。登记后由网关对该 server 发起真实探活（tools/list 握手、manifest 哈希、逐工具写规范校验），通过才激活；不可达或不合规保持 inactive 并显示失败原因，不会静默入库。仅本地合成验收，不接真实外部业务。</p>
    <div class="form-grid">
      <label>连接器名称<input v-model="reg.name" :disabled="busy" maxlength="128" placeholder="如 ticket-bridge" /></label>
      <label>Server URL（回环）<input v-model="reg.endpoint" :disabled="busy" maxlength="512" placeholder="http://127.0.0.1:9xxx" /></label>
      <label>协议<select v-model="reg.protocol" :disabled="busy"><option value="streamable-http">MCP streamable-http</option><option value="mcp">MCP</option><option value="rest">REST</option><option value="http">HTTP</option></select></label>
      <label>认证<select v-model="reg.auth_type" :disabled="busy"><option value="inherit">继承调用方（OBO）</option><option value="service">服务身份</option></select></label>
      <label>所属系统<input v-model="reg.system" :disabled="busy" maxlength="64" /></label>
      <label>版本<input v-model="reg.version" :disabled="busy" maxlength="32" /></label>
    </div>
    <button class="primary" :disabled="busy" @click="register">登记并探活</button>
    <p v-if="regNote" :role="regNote.ok?'status':'alert'" :style="regNote.ok?'':'color:#d83931'">{{regNote.text}}</p>
  </section>

  <section class="panel" aria-label="连接器列表与探活">
    <div class="list-summary"><h3>已注册连接器</h3><div><button :disabled="busy" @click="loadConnectors">读取连接器</button></div></div>
    <p v-if="connectorsMessage" role="alert">{{connectorsMessage}}</p>
    <p v-else-if="!connectors" class="muted">尚未读取。连接器列表来自网关权威存储，仅显示 active 版本。</p>
    <div v-else-if="connectorRows.length" class="table-scroll" tabindex="0"><table><thead><tr><th>连接器 / 版本</th><th>激活</th><th>健康</th><th>协议 / 系统</th><th>探活</th><th>操作</th></tr></thead><tbody>
      <template v-for="c in connectorRows" :key="c.name+'@'+c.version">
        <tr>
          <td><strong>{{c.name}}</strong><small class="block muted">v{{c.version}} · {{c.endpoint}}</small></td>
          <td><span class="badge" :class="c.status==='active'?'published':'warning'">{{c.status}}</span></td>
          <td>{{c.health}}<small v-if="c.consecutive_failures" class="block muted">连续失败 {{c.consecutive_failures}}</small></td>
          <td>{{c.protocol}} / {{c.system||'—'}}</td>
          <td><span v-if="c.manifest_hash" class="muted">{{c.manifest_hash.slice(0,12)}}</span><span v-else class="muted">无manifest</span><small v-if="c.last_error" class="block muted">{{c.last_error}}</small></td>
          <td class="row-actions"><button :disabled="busy||!isAdmin" @click="probe(c.name)">立即探活</button><button :disabled="busy" @click="toggleDetail(c.name)">{{detailName===c.name?'收起':'版本与工具'}}</button></td>
        </tr>
        <tr v-if="detailName===c.name"><td colspan="6" style="background:#f7f8fa">
          <p v-if="detailMessage" role="alert">{{detailMessage}}</p>
          <div v-for="v in detailVersions" :key="v.version" style="margin-bottom:8px">
            <b>v{{v.version}}</b> · {{v.status}} · 健康 {{v.health}}<span v-if="v.activated_manifest_hash"> · 激活基线 {{v.activated_manifest_hash.slice(0,12)}}</span>
            <button v-if="v.status!=='active'" :disabled="busy||!isAdmin" style="margin-left:8px" @click="activate(c.name,v.version)">探活并激活此版本</button>
            <ul v-if="v.tools.length" style="margin:4px 0"><li v-for="t in v.tools" :key="t.name">{{t.name}} · {{t.read_only?'只读':'写'}}<span v-if="t.errors.length" style="color:#d83931"> · 校验未过：{{t.errors.join('；')}}</span></li></ul>
            <p v-else class="muted">该版本尚无探活成功的工具 manifest。</p>
          </div>
        </td></tr>
      </template>
    </tbody></table></div>
    <p v-else class="muted">当前没有 active 连接器；不可达的注册请在上卡查看失败原因。</p>
    <p v-if="probeNote" :role="probeNote.ok?'status':'alert'" :style="probeNote.ok?'':'color:#d83931'">{{probeNote.text}}</p>
    <p v-if="activateNote" :role="activateNote.ok?'status':'alert'" :style="activateNote.ok?'':'color:#d83931'">{{activateNote.text}}</p>
  </section>

  <section class="panel" aria-label="能力条目目录">
    <div class="list-summary"><h3>能力条目（工具）</h3><div>
      <label>发现主体<input v-model="discover.subject" maxlength="128" placeholder="subject，如 human:alice" style="width:180px" /></label>
      <label>目标 Agent<input v-model="discover.agent" maxlength="64" placeholder="agent_id" style="width:160px" /></label>
      <button :disabled="busy" @click="loadCapabilities">读取该 Agent 可见工具</button></div></div>
    <p class="muted">第一级发现投影：该 Agent 的 core 绑定中已发布、且当前主体租户可见的能力（网关 tools 信封）；不是全库清单，状态/版本请用连接器详情与下方登记动作核对。</p>
    <p v-if="capsError" role="alert">{{capsError}}</p>
    <p v-if="capsMessage" role="alert">{{capsMessage}}</p>
    <p v-else-if="!visible" class="muted">尚未读取。请填发现主体与目标 Agent 后点“读取该 Agent 可见工具”。</p>
    <div v-else-if="rows.length" class="table-scroll" tabindex="0"><table><thead><tr><th>工具 / 能力ID</th><th>风险 / 分级</th><th>系统 / 租户</th><th>写规范</th><th>操作</th></tr></thead><tbody>
      <template v-for="c in rows" :key="c.capability_id">
        <tr>
          <td><strong>{{c.name}}</strong><small class="block muted">{{c.capability_id}}</small></td>
          <td>{{c.risk_level}} / {{c.data_class}}</td>
          <td>{{c.system||'—'}}<small class="block muted">{{c.tenant||'—'}}</small></td>
          <td>dry-run {{c.supports_dry_run?'支持':'不支持'}}<small class="block muted">幂等键 {{c.requires_idempotency_key?'必需':'不要求'}}</small></td>
          <td class="row-actions"><button :disabled="busy" @click="openCap=openCap===c.capability_id?null:c.capability_id">{{openCap===c.capability_id?'收起':'详情'}}</button></td>
        </tr>
        <tr v-if="openCap===c.capability_id"><td colspan="5" style="background:#f7f8fa">
          <p>{{c.description||'（无描述）'}}</p>
          <details><summary>input_schema</summary><pre>{{JSON.stringify(c.input_schema,null,2)}}</pre></details>
          <div v-if="isAdmin" style="margin-top:8px">
            <h4>绑定授权（section48）</h4>
            <div class="form-grid">
              <label>Agent ID<input v-model="bindForm.agent" maxlength="64" placeholder="绑定到哪个Agent" /></label>
              <label>绑定类型<select v-model="bindForm.kind"><option value="core">core（第一级预载候选）</option><option value="discoverable">discoverable（第二级可检索）</option></select></label>
            </div>
            <button :disabled="busy||!bindForm.agent.trim()" @click="bind(c)">绑定 {{c.name}}</button>
            <button :disabled="busy||!bindForm.agent.trim()" @click="unbind(c)">解除绑定（撤权）</button>
            <button :disabled="busy||!bindForm.agent.trim()" @click="loadBindings">读取该Agent绑定</button>
            <p v-if="bindNote" :role="bindNote.ok?'status':'alert'" :style="bindNote.ok?'':'color:#d83931'">{{bindNote.text}}</p>
            <p v-if="bindingsNote" :role="bindingsNote.ok?'status':'alert'" :style="bindingsNote.ok?'':'color:#d83931'">{{bindingsNote.text}}</p>
            <p class="muted">绑定只影响发现面（预载/可检索），不是执行授权；执行仍由策略服务在每次调用判定。</p>
          </div>
        </td></tr>
      </template>
    </tbody></table></div>
    <p v-else class="muted">该 Agent 当前没有可见的 core 能力条目：可能尚未绑定、未发布或租户不可见（不推断全库为空）。</p>
  </section>

  <section class="panel" aria-label="登记能力条目">
    <p class="page-kicker">能力录入 · 声明</p><h3>登记能力条目（upsert）</h3>
    <p class="muted">对已探活连接器声明工具条目（描述/风险/分级/写规范）。服务端校验承载连接器 manifest 与写规范，不合规或同租户重名将被 409 拒绝；请求自报的治理字段不被采纳。</p>
    <div class="form-grid">
      <label>能力ID<input v-model="upsert.id" :disabled="busy" maxlength="128" placeholder="cap.<系统>.<动作>" /></label>
      <label>工具名<input v-model="upsert.name" :disabled="busy" maxlength="128" /></label>
      <label>风险级别<select v-model="upsert.risk_level" :disabled="busy"><option value="read">read</option><option value="write_low">write_low</option><option value="write_high">write_high</option></select></label>
      <label>数据分级<select v-model="upsert.data_class" :disabled="busy"><option value="public">public</option><option value="internal">internal</option><option value="confidential">confidential</option></select></label>
      <label>所属系统<input v-model="upsert.system" :disabled="busy" maxlength="64" /></label>
      <label>Owner<input v-model="upsert.owner" :disabled="busy" maxlength="128" /></label>
      <label>版本<input v-model="upsert.version" :disabled="busy" maxlength="32" placeholder="1.0.0" /></label>
      <label>承载连接器<input v-model="upsert.connector" :disabled="busy" maxlength="128" placeholder="为空按system匹配" /></label>
      <label>补偿工具（写工具必填）<input v-model="upsert.compensate_tool" :disabled="busy" maxlength="128" /></label>
    </div>
    <label class="block">描述<textarea v-model="upsert.description" :disabled="busy" rows="3" maxlength="16384" placeholder="面向模型与检索的中文描述" /></label>
    <button :disabled="busy" @click="submitCapability">登记能力条目</button>
    <p v-if="upsertNote" :role="upsertNote.ok?'status':'alert'" :style="upsertNote.ok?'':'color:#d83931'">{{upsertNote.text}}</p>
  </section>

  <CapabilitySchemaSync :op="op" />
  <CapabilityInvokeBench :op="op" :token="token" />
</template>
