<!-- 统一能力目录 · 知识库Tab：只读列出 R-KB 权威库存（GET /v1/rag/kb/kbs，与 /manage/knowledge 同一条真实链），
     上传、索引构建、授权与检索调试跳既有 /manage/knowledge 完成（父裁决：不重建）。
     旧实现读 legacy /v1/rag/documents 并强制令牌主体等于 human:<Console 用户>：Console 操作者头是开发态身份、
     与令牌主体本就是两件事，结果恒失败/恒空。现按 R-KB 库存投影，主体只取服务端回执。 -->
<script setup lang="ts">
import {ref,watch} from 'vue';
import type {Operator} from '../console-client';

interface KbRow { kb_id: string; name: string; status: string; document_count: number; active_version: number | null; mount_count: number }
const props=defineProps<{op:Operator;ragToken:string}>();
const rows=ref<KbRow[]|null>(null),busy=ref(false),error=ref(''),identity=ref('');
let generation=0;
function invalidate(){generation++;rows.value=null;error.value='';identity.value='';busy.value=false;}
watch(()=>[props.op.user,props.op.tenant,props.ragToken],invalidate);
async function load(){
 if(busy.value)return;
 if(!props.ragToken.trim()){error.value='请先填写 RAG 用户访问令牌；未发起读取。';return;}
 const current=generation;busy.value=true;error.value='';rows.value=null;
 try{
  const auth={Authorization:'Bearer '+props.ragToken.trim()};
  const who=await fetch('/v1/workbench/identity',{headers:auth,cache:'no-store',redirect:'error'});
  if(!who.ok)throw new Error('RAG HTTP '+who.status+'：令牌核验失败');
  const claims=await who.json();
  if(claims.auth_method!=='user'||claims.tenant_id!==props.op.tenant)throw new Error('知识令牌与当前 Console 租户不一致');
  if(current!==generation)return;
  identity.value=typeof claims.subject==='string'?claims.subject:'';
  const result=await fetch('/v1/rag/kb/kbs',{headers:auth,cache:'no-store',redirect:'error'});
  if(!result.ok)throw new Error('RAG HTTP '+result.status+'：知识库目录读取失败');
  const value=await result.json();
  if(current!==generation)return;
  if(!value||!Array.isArray(value.items))throw new Error('知识库目录格式无效，未采用。');
  rows.value=value.items.map((item:Record<string,unknown>)=>{
   const id=typeof item.kb_id==='string'&&/^[a-f0-9-]{36}$/.test(item.kb_id)?item.kb_id:null;
   const name=typeof item.name==='string'&&item.name?item.name:null;
   const docs=typeof item.document_count==='number'&&Number.isInteger(item.document_count)&&item.document_count>=0?item.document_count:null;
   if(!id||!name||docs===null)throw new Error('知识库行字段无效，未采用。');
   return {kb_id:id,name,document_count:docs,
    status:typeof item.status==='string'?item.status:'unknown',
    active_version:typeof item.active_version==='number'?item.active_version:null,
    mount_count:typeof item.mount_count==='number'?item.mount_count:0};
  });
 }catch(e){if(current===generation)error.value=e instanceof Error?String(e):'知识库目录读取失败；未推断为空，未自动重试。';}
 finally{if(current===generation)busy.value=false;}
}
</script>
<template>
  <p class="muted">知识库行来自 Runtime 的 R-KB 权威库存（GET /v1/rag/kb/kbs，与 /manage/knowledge 同源）。上传、建索引、授权挂载与召回调试在既有知识库页完成。</p>
  <div class="filter-bar">
    <button :disabled="busy" @click="load">读取知识库目录</button>
    <router-link class="button" to="/manage/knowledge">前往知识库建设与调试页</router-link>
  </div>
  <p v-if="error" role="alert">{{ error }}</p>
  <p v-if="busy" role="status">正在核验身份并读取知识库目录…</p>
  <p v-if="identity" role="status">读取主体：{{ identity }}（服务端回执）</p>
  <div v-if="rows&&rows.length" class="table-scroll" tabindex="0"><table><thead><tr><th>知识库</th><th>状态</th><th>文档数</th><th>当前索引版本</th><th>挂载 Agent</th><th>操作</th></tr></thead><tbody>
    <tr v-for="k in rows" :key="k.kb_id">
      <td><strong>{{ k.name }}</strong><small class="block muted">{{ k.kb_id }}</small></td>
      <td>{{ k.status }}</td>
      <td>{{ k.document_count }}</td>
      <td>{{ k.active_version === null ? '—' : 'v' + k.active_version }}</td>
      <td>{{ k.mount_count }}</td>
      <td><router-link :to="`/manage/knowledge?kb=${k.kb_id}`">打开</router-link></td>
    </tr>
  </tbody></table></div>
  <p v-else-if="rows&&!rows.length" class="muted">当前主体下没有知识库；不能推断平台无知识库能力（按租户与授权过滤）。</p>
  <p v-else-if="!error" class="muted">尚未读取。</p>
</template>
