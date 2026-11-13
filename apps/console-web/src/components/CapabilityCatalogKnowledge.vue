<!-- 统一能力目录 · 知识库Tab：聚合既有 RAG 文档权威源（GET /v1/rag/documents，与 RagKnowledge 同一真实链，需用户访问令牌），
     只读列出已解析/已索引文档；上传、索引构建、授权与检索调试跳既有 /manage/knowledge 完成（父裁决：不重建）。 -->
<script setup lang="ts">
import {ref,watch} from 'vue';
import type {Operator} from '../console-client';

interface RagDoc { document_id: string; filename: string; version: string; chunk_count: number; sha256: string; parser_version?: string; vector_index_digest?: string | null; neural_index_digest?: string | null }
const props=defineProps<{op:Operator;ragToken:string}>();
const docs=ref<RagDoc[]|null>(null),busy=ref(false),error=ref(''),read=ref(false),identity=ref('');
let generation=0;
function invalidate(){generation++;docs.value=null;read.value=false;error.value='';busy.value=false;identity.value='';}
watch(()=>[props.op.user,props.op.tenant,props.ragToken],invalidate);
async function load(){
 if(busy.value||!props.ragToken.trim()){if(!props.ragToken.trim())error.value='请先填写 RAG 用户访问令牌；未发起读取。';return;}
 const current=generation;busy.value=true;error.value='';docs.value=null;
 try{
  const response=await fetch('/v1/workbench/identity',{headers:{Authorization:'Bearer '+props.ragToken.trim()},cache:'no-store',redirect:'error'});
  if(!response.ok)throw new Error('RAG HTTP '+response.status+'：令牌核验失败');
  const who=await response.json();
  if(who.auth_method!=='user'||who.subject!=='human:'+props.op.user||who.tenant_id!==props.op.tenant)throw new Error('知识令牌与当前Console工作身份不一致');
  if(current!==generation)return;
  identity.value=who.subject;
  const result=await fetch('/v1/rag/documents',{headers:{Authorization:'Bearer '+props.ragToken.trim()},cache:'no-store',redirect:'error'});
  if(!result.ok)throw new Error('RAG HTTP '+result.status+'：文档目录读取失败');
  const value=await result.json();
  if(current!==generation)return;
  if(!value||value.complete!==false||!Array.isArray(value.items)||value.items.length>20)throw new Error('RAG文档目录格式无效，未采用。');
  docs.value=value.items.map((item:Record<string,unknown>)=>{
   const id=typeof item.document_id==='string'&&/^[a-f0-9-]{36}$/.test(item.document_id)?item.document_id:null;
   const filename=typeof item.filename==='string'&&item.filename?item.filename:null;
   const sha=typeof item.sha256==='string'&&/^[a-f0-9]{64}$/.test(item.sha256)?item.sha256:null;
   const chunks=typeof item.chunk_count==='number'&&Number.isInteger(item.chunk_count)&&item.chunk_count>=0?item.chunk_count:null;
   if(!id||!filename||!sha||chunks===null)throw new Error('RAG文档行字段无效，未采用。');
   return {document_id:id,filename,version:typeof item.version==='string'?item.version:'1',chunk_count:chunks,sha256:sha,
    parser_version:typeof item.parser_version==='string'?item.parser_version:undefined,
    vector_index_digest:typeof item.vector_index_digest==='string'?item.vector_index_digest:null,
    neural_index_digest:typeof item.neural_index_digest==='string'?item.neural_index_digest:null};
  });
  read.value=true;
 }catch(e){if(current===generation)error.value=e instanceof Error?String(e):'知识文档读取失败；未推断为空目录，未自动重试。';}
 finally{if(current===generation)busy.value=false;}
}
</script>
<template>
  <p class="muted">知识库文档行来自 Runtime 权威存储（既有 /v1/rag/documents 有界目录，≤20 项）。上传 TXT、构建索引、文档授权与检索调试在知识库平台既有页完成；本页只做目录聚合，不重建链路。</p>
  <div class="filter-bar">
    <button :disabled="busy" @click="load">读取知识文档目录</button>
    <router-link class="button" to="/manage/knowledge">前往知识库平台（上传/授权/检索）</router-link>
  </div>
  <p v-if="error" role="alert">{{ error }}</p>
  <p v-if="busy" role="status">正在核验身份并读取知识文档…</p>
  <p v-if="identity" role="status">已核验 {{ identity }}（{{ props.op.tenant }}）。</p>
  <div v-if="docs&&docs.length" class="table-scroll" tabindex="0"><table><thead><tr><th>文档</th><th>片段</th><th>索引状态</th><th>固定摘要</th></tr></thead><tbody>
    <tr v-for="d in docs" :key="d.document_id">
      <td><strong>{{ d.filename }}</strong><small class="block muted">{{ d.document_id }} · v{{ d.version }}</small></td>
      <td>{{ d.chunk_count }}</td>
      <td>已索引{{ d.neural_index_digest ? ' · 预训练' : d.vector_index_digest ? ' · 向量' : ' · 关键词' }}</td>
      <td><small class="muted">{{ d.sha256 }}</small></td>
    </tr>
  </tbody></table></div>
  <p v-else-if="docs&&!docs.length" class="muted">当前授权下没有可见文档；可能尚未上传或已撤权，不能推断知识库为空。</p>
  <p v-else class="muted">尚未读取。需要 RAG 用户访问令牌（与知识库平台同源）。</p>
</template>
