/**
 * R-KB批（F1+F2，B1路）知识库工厂 adapter 单点：KB对象/四步向导/召回工作台/EvalSet/版本回滚/D8契约。
 *
 * 契约依据：docs/status/rag-factory-criteria-b3-20261112.json（R-KB-01..12冻结）与B2实装
 * services/runtime/src/runtime/api/rag_kb_v1.py + runtime/rag/kb.py（端点/行形/协议串/KB_*错误码
 * 已按其源码对齐；前缀 /v1/rag/kb 经既有 /v1 代理直连Runtime，Bearer用户令牌）。
 * TODO(B2-final)：B2 报告终稿若与 rag_kb_v1.py 现行实现有后续演进偏差，只回改本文件（单点收敛），
 * 页面与组件不改；任何未接端点（404/405/501）如实呈现"未接"，绝不以占位数据冒充。
 *
 * 三态纪律（沿 gateway-catalog.ts 口径）：404/405/501=unavailable（B2未接，如实呈现，无数据）；
 * 其他非2xx/网络失败/形状无效=failed（不自动重试、不采用旧结果）；本文件不含任何KB常量行。
 */
/** failed 的 `status`：HTTP 状态码（有响应时）。缺少 status = 无响应（网络中断/中止/超时）→ 写结果**未知**。 */
export type KbRead<T>={kind:'ok';value:T}|{kind:'unavailable';message:string}|{kind:'failed';message:string;status?:number};

const object=(value:unknown):Record<string,unknown>|null=>!value||typeof value!=='object'||Array.isArray(value)?null:value as Record<string,unknown>;
const text=(value:unknown,limit:number):string|null=>typeof value==='string'&&value.length<=limit?value:null;
const int=(value:unknown,min:number,max:number):number|null=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=min&&value<=max?value:null;
const uuid=(value:unknown):string|null=>typeof value==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value)?value:null;
const hash64=(value:unknown):string|null=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)?value:null;
const oneOf=<T extends string>(value:unknown,allowed:readonly T[]):T|null=>allowed.includes(value as T)?value as T:null;

// ---- 领域行投影（行形=runtime/rag/kb.py 权威模型） ----

export interface KbChunking{strategy:'char-fixed'|'paragraph';size:number;overlap:number}
export function parseKbChunking(value:unknown):KbChunking{
 const row=object(value);if(!row)throw new Error('KB切分配置格式无效');
 const strategy=oneOf(row.strategy,['char-fixed','paragraph'] as const);
 const size=int(row.size,128,1024),overlap=int(row.overlap,0,512);
 if(strategy===null||size===null||overlap===null||overlap>=size)throw new Error('KB切分配置参数无效（size 128–1024，overlap 须小于 size）');
 return {strategy,size,overlap};
}
/** KB级切分配置输入（向导步骤2 → 服务端；与 ChunkingConfig strict 模型一致）。 */
export function kbChunkingInput(form:{strategy:string;size:string|number;overlap:string|number}):KbChunking{
 const strategy=oneOf(form.strategy,['char-fixed','paragraph'] as const);
 const size=int(Number(form.size),128,1024),overlap=int(Number(form.overlap),0,512);
 if(strategy===null||size===null||overlap===null||overlap>=size)throw new Error('切分参数无效：size 128–1024、overlap≥0 且小于 size');
 return {strategy,size,overlap};
}

export interface KbSummary{kb_id:string;name:string;owner:string;revision:number;active:boolean;status:'ready'|'no_index';document_count:number;mount_count:number;active_version:number|null;created_at:string;tenant_id?:string;chunking_version?:string;subjects?:string[];groups?:string[];roles?:string[]}
const stringListField=(value:unknown):string[]|undefined=>{if(value===undefined)return undefined;if(!Array.isArray(value)||value.some(item=>typeof item!=='string'))throw new Error('知识库授权行格式无效');return value as string[];};
export function parseKbSummary(value:unknown):KbSummary{
 const row=object(value);if(!row)throw new Error('知识库行格式无效');
 const kbId=uuid(row.kb_id),name=text(row.name,128),owner=text(row.owner,128),created=text(row.created_at,64);
 const revision=int(row.revision,1,1e9),documents=int(row.document_count,0,8),mounts=int(row.mount_count,0,1e6);
 if(kbId===null||!name||!owner||!created||revision===null||documents===null||mounts===null||typeof row.active!=='boolean')throw new Error('知识库行字段无效');
 const activeVersion=row.active_version===null||row.active_version===undefined?null:int(row.active_version,1,1e9);
 if(row.active_version!==null&&row.active_version!==undefined&&activeVersion===null)throw new Error('知识库当前索引版本无效');
 const status=row.status===undefined?null:oneOf(row.status,['ready','no_index'] as const);
 if(row.status!==undefined&&status===null)throw new Error('知识库状态字段无效');
 const subjects=stringListField(row.subjects),groups=stringListField(row.groups),roles=stringListField(row.roles);
 const tenant=row.tenant_id===undefined?undefined:text(row.tenant_id,64)??undefined;
 const chunkingVersion=row.chunking_version===undefined?undefined:text(row.chunking_version,64)??undefined;
 return {kb_id:kbId,name,owner,revision,active:row.active,status:status??(activeVersion!==null?'ready':'no_index'),document_count:documents,mount_count:mounts,active_version:activeVersion,created_at:created,...(tenant!==undefined?{tenant_id:tenant}:{}),...(chunkingVersion!==undefined?{chunking_version:chunkingVersion}:{}),...(subjects!==undefined?{subjects}:{}),...(groups!==undefined?{groups}:{}),...(roles!==undefined?{roles}:{})};
}

export interface KbDocument{kb_doc_id:string;filename:string;format:'txt'|'md';content_sha256:string;parse_status:string;byte_length?:number;created_at?:string}
export function parseKbDocument(value:unknown):KbDocument{
 const row=object(value);if(!row)throw new Error('KB文档行格式无效');
 const docId=uuid(row.kb_doc_id),filename=text(row.filename,128),sha=hash64(row.content_sha256);
 const format=oneOf(row.format,['txt','md'] as const),status=text(row.parse_status,32);
 if(docId===null||!filename||sha===null||format===null||!status)throw new Error('KB文档行字段无效');
 const bytes=row.byte_length===undefined?undefined:int(row.byte_length,1,65536)??undefined;
 if(row.byte_length!==undefined&&bytes===undefined)throw new Error('KB文档大小字段无效');
 const created=row.created_at===undefined?undefined:text(row.created_at,64)??undefined;
 return {kb_doc_id:docId,filename,format,content_sha256:sha,parse_status:status,...(bytes!==undefined?{byte_length:bytes}:{}),...(created!==undefined?{created_at:created}:{})};
}

export interface KbVersionSnapshot{kb_doc_id:string;filename:string;content_sha256:string;format:'txt'|'md'}
export interface KbIndexVersion{kb_id:string;version:number;status:'active'|'retired';chunking:KbChunking;chunking_version:string;embedding:{source:string;dimensions:number;fingerprint:string};chunk_count:number;document_count?:number;index_digest:string;documents:KbVersionSnapshot[];reason:string;created_at:string}
export function parseKbIndexVersion(value:unknown):KbIndexVersion{
 const row=object(value);if(!row)throw new Error('KB索引版本行格式无效');
 const kbId=uuid(row.kb_id),version=int(row.version,1,1e9),digest=hash64(row.index_digest),reason=text(row.reason,256),created=text(row.created_at,64);
 const status=oneOf(row.status,['active','retired'] as const),chunkingVersion=text(row.chunking_version,64);
 if(kbId===null||version===null||digest===null||reason===null||created===null||status===null||chunkingVersion===null)throw new Error('KB索引版本行字段无效');
 const chunking=parseKbChunking(row.chunking);
 const embeddingRow=object(row.embedding);
 if(!embeddingRow)throw new Error('KB索引版本Embedding指纹无效');
 const source=text(embeddingRow.source,64),dimensions=int(embeddingRow.dimensions,1,4096);
 const vectorIndex=object(row.vector_index),neuralIndex=object(row.neural_index);
 const neuralModels=object(neuralIndex?.models);
 const fingerprint=hash64(embeddingRow.fingerprint??embeddingRow.index_digest??embeddingRow.manifest_digest??vectorIndex?.lexicon_digest??neuralModels?.embedding_digest)??text(embeddingRow.model,128);
 if(!source||dimensions===null||!fingerprint)throw new Error('KB索引版本模型指纹无效（须带manifest/lexicon digest或锁定模型标识）');
 const chunkCount=int(row.chunk_count,1,512)??(Array.isArray(row.chunks)&&row.chunks.length?int(row.chunks.length,1,512):null);
 if(chunkCount===null)throw new Error('KB索引版本块数无效');
 const documentCount=row.document_count===undefined?undefined:int(row.document_count,0,8)??undefined;
 if(row.document_count!==undefined&&documentCount===undefined)throw new Error('KB索引版本成员计数无效');
 const snapshots=Array.isArray(row.documents)?row.documents:[];
 if(snapmentsInvalid(snapshots))throw new Error('KB索引版本成员快照无效');
 return {kb_id:kbId,version,status,chunking,chunking_version:chunkingVersion,embedding:{source,dimensions,fingerprint:fingerprint},chunk_count:chunkCount,...(documentCount!==undefined?{document_count:documentCount}:{}),index_digest:digest,documents:snapshots.map(parseKbVersionSnapshot),reason,created_at:created};
}
const snapmentsInvalid=(rows:unknown[]):boolean=>rows.some(value=>{try{parseKbVersionSnapshot(value);return false;}catch{return true;}});
export function parseKbVersionSnapshot(value:unknown):KbVersionSnapshot{
 const row=object(value);if(!row)throw new Error('KB版本成员快照无效');
 const docId=uuid(row.kb_doc_id),filename=text(row.filename,128),sha=hash64(row.content_sha256),format=oneOf(row.format,['txt','md'] as const);
 if(docId===null||!filename||sha===null||format===null)throw new Error('KB版本成员快照字段无效');
 return {kb_doc_id:docId,filename,content_sha256:sha,format};
}

export interface KbDetail{kb:KbSummary;documents:KbDocument[];versions:KbIndexVersion[];evalsets:KbEvalSet[]}
export function parseKbDetail(value:unknown):KbDetail{
 const row=object(value);if(!row)throw new Error('KB详情格式无效');
 const kb=parseKbSummary(row); // 详情为平铺 kb_view + documents/index_versions/evalsets（B2 rag_kb_v1 kb_detail）
 const documents=Array.isArray(row.documents)?row.documents:[];
 const versions=Array.isArray(row.index_versions)?row.index_versions:(Array.isArray(row.versions)?row.versions:[]);
 const evalsets=Array.isArray(row.evalsets)?row.evalsets:[];
 return {kb,documents:documents.map(parseKbDocument),versions:versions.map(parseKbIndexVersion),evalsets:evalsets.map(parseKbEvalSet)};
}

/** 向导步骤2预览（服务端真实切分，R-KB-02"预览非假"防线在 parseKbPreview/previewMatches 双侧）。
 *  `items` 只是服务端前 `limit` 块样本（默认8）：**完整文档集只能用服务端 `document_count` 表达**，
 *  禁止从样本块反推文档集合（QR05：首文档>8块时第二文档不在样本，会把合法多文档流程永久判失效）。 */
export interface KbPreviewChunk{kb_doc_id:string;filename:string;ordinal:number;start:number;end:number;text:string;sha256:string}
export interface KbPreview{kb_id:string;chunking:KbChunking;chunking_version:string;total_chunks:number;document_count:number|null;items:KbPreviewChunk[]}
export function parseKbPreview(value:unknown):KbPreview{
 const row=object(value);if(!row)throw new Error('KB切分预览格式无效');
 const kbId=uuid(row.kb_id),chunkingVersion=text(row.chunking_version,64),total=int(row.total_chunks,1,512);
 const items=Array.isArray(row.items)?row.items:[];
 if(kbId===null||chunkingVersion===null||total===null||items.length<1)throw new Error('KB切分预览字段无效');
 // 完整文档集计数：服务端未下发时如实为null（下游=不可判定，不得判"匹配"）；下发了就必须是合法计数。
 const documentCount=row.document_count===undefined?null:int(row.document_count,1,8);
 if(row.document_count!==undefined&&documentCount===null)throw new Error('KB切分预览完整文档集字段无效（document_count须为1-8整数）');
 const chunks=items.map(parseKbPreviewChunk);
 if(chunks.length>total)throw new Error('KB切分预览样本块数超过total_chunks（服务端计数与样本不一致）');
 const sampleDocuments=new Set(chunks.map(chunk=>chunk.kb_doc_id));
 if(documentCount!==null&&sampleDocuments.size>documentCount)throw new Error('KB切分预览完整文档集与样本块不一致（样本文档数超过document_count）');
 return {kb_id:kbId,chunking:parseKbChunking(row.chunking),chunking_version:chunkingVersion,total_chunks:total,document_count:documentCount,items:chunks};
}
export function parseKbPreviewChunk(value:unknown):KbPreviewChunk{
 const row=object(value);if(!row)throw new Error('KB预览块格式无效');
 const docId=uuid(row.kb_doc_id),filename=text(row.filename,128),sha=hash64(row.sha256);
 const ordinal=int(row.ordinal,0,511),start=int(row.start,0,1e9),end=int(row.end,1,1e9);
 const chunkText=typeof row.text==='string'?row.text:null;
 if(docId===null||!filename||sha===null||ordinal===null||start===null||end===null||chunkText===null||end<=start||Array.from(chunkText).length!==end-start||end-start>1024)throw new Error('KB预览块边界或文本无效');
 return {kb_doc_id:docId,filename,ordinal,start,end,text:chunkText,sha256:sha};
}

/** 向导步骤3：Embedding模型目录行（来源=kb.py EMBEDDING_SYNTHETIC/EMBEDDING_NEURAL；锁定目录外不可选）。 */
export interface KbEmbeddingModel{source:'synthetic-feature-hash256'|'local-pretrained-minilm384';label:string;dimensions:number|null;available:boolean;fingerprint:string;models?:{embedding_digest:string;reranker_digest:string}}
export function parseKbEmbeddingModel(value:unknown):KbEmbeddingModel{
 const row=object(value);if(!row)throw new Error('KB Embedding模型行格式无效');
 const source=oneOf(row.id??row.source,['synthetic-feature-hash256','local-pretrained-minilm384'] as const);
 if(source===null||typeof row.available!=='boolean')throw new Error('KB Embedding模型行字段无效');
 const dimensions=row.dimensions===undefined||row.dimensions===null?null:int(row.dimensions,1,4096);
 if(row.dimensions!==undefined&&row.dimensions!==null&&dimensions===null)throw new Error('KB Embedding模型维度无效');
 if(source==='synthetic-feature-hash256'){
  if(dimensions===null)throw new Error('合成向量模型缺少维度');
  const model=text(row.model,128),fingerprint=hash64(row.fingerprint)??(model&&model.length?model:null);
  if(!fingerprint)throw new Error('合成向量模型指纹无效');
  return {source,label:'本地特征哈希 '+dimensions+' 维（确定性数值基线，非预训练语义）',dimensions,available:row.available,fingerprint};
 }
 const models=object(row.models);
 if(!models){ // 目录行未带清单绑定=不可用态（B2：不可用不注入models），如实呈现不可选
  if(row.available)throw new Error('预训练模型缺少锁定清单绑定');
  return {source,label:'本地预训练 MiniLM（锁定ONNX清单）',dimensions,available:false,fingerprint:text(row.note,256)??'unavailable'};
 }
 const embedding=hash64(models.embedding_digest),reranker=hash64(models.reranker_digest),fingerprint=hash64(row.fingerprint??models.embedding_digest);
 if(embedding===null||reranker===null||fingerprint===null)throw new Error('预训练模型manifest摘要无效');
 return {source,label:'本地预训练 MiniLM '+(dimensions??'?')+' 维（锁定ONNX清单）',dimensions,available:row.available,fingerprint,models:{embedding_digest:embedding,reranker_digest:reranker}};
}

/** D8挂载契约（kb.py mount_contract 权威形；字段服务端产生，前端不自报）。 */
export interface KbMountContract{protocol:'kb-mount-contract-v1';type:'RAG';kb_id:string;version:number;version_fingerprint:string;top_k:number;context_cost_estimate_tokens:number;cost_basis:string;risk_level:string;status:string;embedding:{source:string;dimensions:number}}
export function parseKbMountContract(value:unknown):KbMountContract{
 const row=object(value);if(!row)throw new Error('KB挂载契约格式无效');
 const kbId=uuid(row.kb_id),version=int(row.version,1,1e9),fingerprint=hash64(row.version_fingerprint);
 const consumption=object(row.consumption),reference=consumption?object(consumption.reference):null;
 const topK=reference?int(reference.top_k,1,8):null;
 const cost=int(row.context_cost_estimate_tokens,0,10_000_000);
 const costBasis=text(row.cost_basis,128),risk=text(row.risk_level,16),status=text(row.status,16);
 if(row.protocol!=='kb-mount-contract-v1'||row.type!=='RAG'||kbId===null||version===null||fingerprint===null||topK===null||cost===null||!costBasis||!risk||!status||!reference||hash64(reference.index_digest)!==fingerprint||reference.kb_id!==kbId||int(reference.version,1,1e9)!==version)throw new Error('KB挂载契约字段无效或指纹不一致');
 const embeddingRow=object(object(row.dependencies)?.embedding);
 const dimensions=embeddingRow?int(embeddingRow.dimensions,1,4096):null;
 const source=embeddingRow?text(embeddingRow.source,64):null;
 if(dimensions===null||!source)throw new Error('KB挂载契约依赖声明无效');
 return {protocol:'kb-mount-contract-v1',type:'RAG',kb_id:kbId,version,version_fingerprint:fingerprint,top_k:topK,context_cost_estimate_tokens:cost,cost_basis:costBasis,risk_level:risk,status,embedding:{source,dimensions}};
}

/** Builder D8匹配行（B2 /match：mountable判定与❌原因全部服务端产生，R-KB-09），前端只展示与跳转。 */
export interface KbMatchItem{kb_id:string;name:string;active_version:number|null;mountable:boolean;reason_code:string|null;reason:string|null;version_fingerprint:string|null;contract:KbMountContract|null}
export function parseKbMatchItem(value:unknown):KbMatchItem{
 const row=object(value);if(!row)throw new Error('KB匹配行格式无效');
 const kbId=uuid(row.kb_id),name=text(row.name,128);
 if(kbId===null||!name||typeof row.mountable!=='boolean')throw new Error('KB匹配行字段无效');
 const activeVersion=row.active_version===null||row.active_version===undefined?null:int(row.active_version,1,1e9);
 if(row.active_version!==null&&row.active_version!==undefined&&activeVersion===null)throw new Error('KB匹配行当前版本无效');
 if(row.mountable){
  const fingerprint=hash64(row.version_fingerprint);
  const contract=row.contract===null||row.contract===undefined?null:parseKbMountContract(row.contract);
  if(!fingerprint||!contract||row.reason_code||row.reason)throw new Error('可挂载项必须携带版本指纹与契约且不得携带拒绝原因');
  return {kb_id:kbId,name,active_version:activeVersion,mountable:true,reason_code:null,reason:null,version_fingerprint:fingerprint,contract};
 }
 const code=text(row.reason_code,64),reason=text(row.reason,512);
 if(!code||!reason||row.version_fingerprint||row.contract)throw new Error('不可挂载项必须携带服务端原因（code+说明）');
 return {kb_id:kbId,name,active_version:activeVersion,mountable:false,reason_code:code,reason,version_fingerprint:null,contract:null};
}

/** 召回工作台结果（R-KB-04：分数/高亮span/模式/参数全部以服务端响应为准并严格回验）。 */
export interface KbRecallSpan{start:number;end:number;term:string}
export interface KbRecallHit{kb_doc_id:string;filename:string;ordinal:number;chunk_id:string;chunk_sha256:string;start:number;end:number;text:string;score:number;rank:number;spans:KbRecallSpan[];stage_scores:Record<string,number|null>}
export interface KbRecallParams{mode:'keyword'|'vector'|'hybrid'|'rerank';k:number;threshold:number;rrf_k:number}
export interface KbRecall{schema:'local-synthetic-kb-search-v1';kb_id:string;version:number;index_digest:string;query_sha256:string;params:KbRecallParams;matched:boolean;results:KbRecallHit[];algorithm:Record<string,unknown>}
export function parseKbRecall(value:unknown,expected:KbRecallParams):KbRecall{
 const row=object(value);if(!row)throw new Error('KB召回响应格式无效');
 const kbId=uuid(row.kb_id),version=int(row.version,1,1e9),digest=hash64(row.index_digest),querySha=hash64(row.query_sha256);
 if(row.schema!=='local-synthetic-kb-search-v1'||kbId===null||version===null||digest===null||querySha===null||typeof row.matched!=='boolean'||!Array.isArray(row.results)||!object(row.algorithm))throw new Error('KB召回响应字段无效');
 const paramsRow=object(row.params);
 if(!paramsRow)throw new Error('KB召回参数回显无效');
 // 服务端契约（runtime/rag/kb.py recall）：mode 在顶层，params 只含 k/threshold/rrf_k。
 // 兼容读取 params.mode（历史 fixture），但两者同时出现且不一致时拒绝——防契约漂移被静默吞掉。
 const topMode=oneOf(row.mode,['keyword','vector','hybrid','rerank'] as const);
 const nestedMode=oneOf(paramsRow.mode,['keyword','vector','hybrid','rerank'] as const);
 if(topMode!==null&&nestedMode!==null&&topMode!==nestedMode)throw new Error('KB召回mode在顶层与params中不一致');
 const mode=topMode??nestedMode,k=int(paramsRow.k,1,8),rrfK=int(paramsRow.rrf_k,1,1000);
 const threshold=typeof paramsRow.threshold==='number'&&Number.isFinite(paramsRow.threshold)&&paramsRow.threshold>=0&&paramsRow.threshold<=1?paramsRow.threshold:null;
 if(mode!==expected.mode||k!==expected.k||rrfK!==expected.rrf_k||threshold===null||Math.abs(threshold-expected.threshold)>1e-12)throw new Error('KB召回模式或参数与本次请求不一致');
 const results=row.results.map(parseKbRecallHit);
 if(results.length>k)throw new Error('KB召回结果数超过请求k');
 for(const [index,hit] of results.entries()){
  if(hit.rank<1||index>0&&hit.rank<=results[index-1]!.rank)throw new Error('KB召回排名非升序');
  if(hit.score<threshold-1e-12)throw new Error('KB召回报含低于阈值的结果');
 }
 if(row.matched!==(results.length>0))throw new Error('KB召回命中标记与结果不一致');
 return {schema:'local-synthetic-kb-search-v1',kb_id:kbId,version,index_digest:digest,query_sha256:querySha,params:{mode,k,threshold,rrf_k:rrfK},matched:row.matched,results,algorithm:row.algorithm as Record<string,unknown>};
}
export function parseKbRecallHit(value:unknown):KbRecallHit{
 const row=object(value);if(!row)throw new Error('KB召回结果行格式无效');
 const docId=uuid(row.kb_doc_id),filename=text(row.filename,128),sha=hash64(row.chunk_sha256),chunkId=text(row.chunk_id,128);
 const ordinal=int(row.ordinal,0,511),start=int(row.start,0,1e9),end=int(row.end,1,1e9),rank=int(row.rank,1,512);
 const chunkText=typeof row.text==='string'?row.text:null;
 const score=typeof row.score==='number'&&Number.isFinite(row.score)?row.score:null;
 const spansRow=Array.isArray(row.spans)?row.spans:[];
 const stages=object(row.stage_scores)??{};
 if(docId===null||!filename||sha===null||!chunkId||chunkId!==docId+':'+ordinal||ordinal===null||start===null||end===null||rank===null||chunkText===null||score===null||end<=start||Array.from(chunkText).length!==end-start)throw new Error('KB召回结果行字段无效');
 const spans=spansRow.map(value=>{const span=object(value);const spanStart=int(span?.start,0,chunkText.length),spanEnd=int(span?.end,1,chunkText.length),term=text(span?.term,256);
  if(spanStart===null||spanEnd===null||term===null||spanEnd<=spanStart||chunkText.slice(spanStart,spanEnd)!==term)throw new Error('KB召回高亮span与片段文本不一致');
  return {start:spanStart,end:spanEnd,term};});
 const stageScores:Record<string,number|null>={};
 for(const [key,item] of Object.entries(stages)){if(item===null)stageScores[key]=null;else if(typeof item==='number'&&Number.isFinite(item))stageScores[key]=item;else throw new Error('KB召回阶段分数无效');}
 return {kb_doc_id:docId,filename,ordinal,chunk_id:chunkId,chunk_sha256:sha,start,end,text:chunkText,score,rank,spans,stage_scores:stageScores};
}
/** 高亮渲染段：服务端span逐字验证后按起始排序合并重叠（渲染裁剪不改变span本身）。 */
export function highlightSegments(text:string,spans:KbRecallSpan[]):{text:string;mark:boolean}[]{
 const sorted=[...spans].sort((a,b)=>a.start-b.start||b.end-a.end);
 const segments:{text:string;mark:boolean}[]=[];let cursor=0;
 for(const span of sorted){
  const start=Math.max(cursor,span.start);
  if(span.end<=start)continue;
  if(start>cursor)segments.push({text:text.slice(cursor,start),mark:false});
  segments.push({text:text.slice(start,span.end),mark:true});
  cursor=span.end;
 }
 if(cursor<text.length)segments.push({text:text.slice(cursor),mark:false});
 return segments;
}

/** 期望命中=单一文档块逐字引用（B2 EvalCase：expected 必须逐字引用绑定版本chunks，服务端校验）。 */
export interface KbEvalCaseInput{query:string;expected:{kb_doc_id:string;ordinal:number;chunk_sha256:string;text:string}}
export function kbEvalCaseInput(query:string,hit:{kb_doc_id:string;ordinal:number;chunk_sha256:string;text:string}):KbEvalCaseInput{
 const text=query.trim();
 if(!text||text.length>2000)throw new Error('用例query须为1-2000字符');
 if(!uuid(hit.kb_doc_id)||!int(hit.ordinal,0,511)||!hash64(hit.chunk_sha256)||!hit.text||hit.text.length>2048)throw new Error('期望命中须为合法文档块逐字引用');
 return {query:text,expected:{kb_doc_id:hit.kb_doc_id,ordinal:hit.ordinal,chunk_sha256:hit.chunk_sha256,text:hit.text}};
}
export interface KbEvalSet{evalset_id:string;kb_id:string;name:string;agent_id:string;kb_version:number;state:'draft'|'frozen';revision:number;case_count:number;evalset_digest:string|null;dataset_id:string|null;created_at:string}
export function parseKbEvalSet(value:unknown):KbEvalSet{
 const row=object(value);if(!row)throw new Error('KB评测集行格式无效');
 const evalsetId=uuid(row.evalset_id),kbId=uuid(row.kb_id),name=text(row.name,128),agent=text(row.agent_id,64),created=text(row.created_at,64);
 const kbVersion=int(row.kb_version,1,1e9),revision=int(row.revision,1,1e9),caseCount=int(row.case_count,0,50);
 const state=oneOf(row.state,['draft','frozen'] as const);
 const digestPresent=row.evalset_digest!==null&&row.evalset_digest!==undefined;
 const digest=digestPresent?hash64(row.evalset_digest):null;
 const datasetId=row.dataset_id===null||row.dataset_id===undefined?null:uuid(row.dataset_id);
 if(evalsetId===null||kbId===null||!name||!agent||!created||kbVersion===null||revision===null||caseCount===null||state===null||(digestPresent&&digest===null)||(row.dataset_id!==null&&row.dataset_id!==undefined&&datasetId===null))throw new Error('KB评测集行字段无效');
 if(state==='frozen'&&!digest)throw new Error('冻结评测集缺少digest');
 return {evalset_id:evalsetId,kb_id:kbId,name,agent_id:agent,kb_version:kbVersion,state,revision,case_count:caseCount,evalset_digest:digest,dataset_id:datasetId,created_at:created};
}
/** 一键跑回归回执（=既有 quality_regressions.view：regression_id/status/binding{agent_id,agent_version,...}）；跳转href仅由回执字段构造，不编造。 */
export interface KbRegressionReceipt{regression_id:string;status:string;agent_id:string;agent_version:string|null;dataset_id:string|null}
export function parseKbRegressionReceipt(value:unknown):KbRegressionReceipt{
 const row=object(value);if(!row)throw new Error('KB回归回执格式无效');
 const regressionId=text(row.regression_id,64),status=text(row.status,64),binding=object(row.binding);
 if(!regressionId||!status||!binding)throw new Error('KB回归回执字段无效');
 const agent=text(binding.agent_id,64),agentVersion=binding.agent_version===null||binding.agent_version===undefined?null:text(binding.agent_version,32);
 const datasetId=binding.dataset_id===null||binding.dataset_id===undefined?null:uuid(binding.dataset_id);
 if(!agent)throw new Error('KB回归回执绑定无效');
 return {regression_id:regressionId,status,agent_id:agent,agent_version:agentVersion,dataset_id:datasetId};
}

// ---- 四步向导状态机（纯函数；"未预览不建索引/预览签名随配置失效"为可测不变量） ----

export interface WizardUpload{filename:string;bytes:number;status:'parsed'|'failed';error?:string;kb_doc_id?:string}
/** 预览绑定：向导取得预览时记录"本次上传上下文"（签名）+服务端完整文档集/块数回显。
 *  只用于判定预览是否仍对应同一文档集与内容；不代替服务端完整文档集（后者以 document_count 为准）。
 *  说明：无绑定的旧/外部状态只能按服务端完整集判定——纯函数无法区分"删除本次上传的文档"与
 *  "重索引时已有文档本就不在本次uploads中"（两者服务端计数关系相同，见QR05验收的既有KB重索引用例），
 *  故删除/内容变化检测依赖 bindPreview（真实向导路径始终写入）。 */
export interface PreviewBinding{uploads:string;document_count:number|null;total_chunks:number}
export interface WizardState{step:1|2|3|4;uploads:WizardUpload[];chunking:KbChunking;preview:KbPreview|null;previewBinding:PreviewBinding|null;previewConfirmed:boolean;model:KbEmbeddingModel|null;builtVersion:KbIndexVersion|null}
export const defaultWizardChunking:KbChunking={strategy:'char-fixed',size:512,overlap:64};
export function createWizardState(chunking:KbChunking=defaultWizardChunking):WizardState{return {step:1,uploads:[],chunking,preview:null,previewBinding:null,previewConfirmed:false,model:null,builtVersion:null};}
export function wizardUploadsSignature(uploads:WizardUpload[]):string{return JSON.stringify(uploads.map(upload=>[upload.filename,upload.bytes,upload.status,upload.kb_doc_id??null]));}
export function wizardChunkingSignature(chunking:KbChunking):string{return JSON.stringify([chunking.strategy,chunking.size,chunking.overlap]);}
/** 取得预览成功后调用：把预览与当前上传上下文绑定（组件与测试走同一路径，不另造绑定）。 */
export function bindPreview(state:WizardState,preview:KbPreview):PreviewBinding{
 return {uploads:wizardUploadsSignature(state.uploads),document_count:preview.document_count,total_chunks:preview.total_chunks};
}
export type PreviewMismatchCode='no-preview'|'server-document-set-missing'|'chunking-changed'|'server-document-set-inconsistent'|'preview-binding-mismatch'|'uploads-changed';
export interface PreviewMismatch{code:PreviewMismatchCode;reason:string}
/** 预览与当前状态的差异（null=可继续）。完整文档集只认服务端 `document_count`：
 *  缺失即"不可判定"（不得判匹配）；上传数超过服务端完整集=口径矛盾；已有绑定则集合/内容/预览对象变化一律失效。 */
export function previewMismatch(state:WizardState,preview:KbPreview|null):PreviewMismatch|null{
 if(!preview)return {code:'no-preview',reason:'尚未获得服务端真实切分预览'};
 if(preview.document_count===null||preview.document_count===undefined)return {code:'server-document-set-missing',reason:'预览响应缺少服务端完整文档集字段（document_count），无法判定预览是否覆盖全部文档；本次不可判定，必须重新预览（不得视为已确认）'};
 if(wizardChunkingSignature(preview.chunking)!==wizardChunkingSignature(state.chunking))return {code:'chunking-changed',reason:'切分配置与预览不一致，请在当前配置下重新预览'};
 const uploaded=state.uploads.filter(upload=>upload.status==='parsed'&&!!upload.kb_doc_id).length;
 if(uploaded>preview.document_count)return {code:'server-document-set-inconsistent',reason:'本次已上传文档数（'+uploaded+'）超过服务端预览的完整文档集（'+preview.document_count+'）：请重新预览'};
 const binding=state.previewBinding;
 if(!binding)return null; // 未记录绑定：以服务端完整集为准（删除/内容变化检测只能靠绑定，见PreviewBinding说明）
 if(binding.document_count!==preview.document_count||binding.total_chunks!==preview.total_chunks)return {code:'preview-binding-mismatch',reason:'预览对象与文档集绑定不一致（预览已被替换）：请重新预览'};
 if(binding.uploads!==wizardUploadsSignature(state.uploads))return {code:'uploads-changed',reason:'文档集已变化（新增/删除/内容重传）：原预览失效，请重新预览'};
 return null;
}
/** 预览必须与当前文档集（服务端完整计数+本次上传绑定）及切分配置一致；任一变化或不可判定即不可用于建索引。 */
export function previewMatchesState(state:WizardState,preview:KbPreview|null):boolean{
 return previewMismatch(state,preview)===null;
}
export interface WizardBlock{step:1|2|3|4;reason:string}
/** 各步放行条件；返回null=可进入下一步/建索引。步骤4回执就绪前不可宣称完成。 */
export function wizardBlocked(state:WizardState):WizardBlock|null{
 if(state.step===1){
  if(!state.uploads.length)return {step:1,reason:'请先上传至少一个 TXT/MD 文档'};
  if(state.uploads.some(upload=>upload.status==='failed'))return {step:1,reason:'存在解析失败文件，请逐个处理失败出口（移除或重传）后再继续'};
  if(!state.uploads.every(upload=>upload.status==='parsed'&&upload.kb_doc_id))return {step:1,reason:'仍有文件未完成上传解析'};
  return null;
 }
 if(state.step===2){
  if(!state.uploads.length||state.uploads.some(upload=>upload.status!=='parsed'))return {step:2,reason:'步骤1文档集不完整，请返回重传'};
  if(!state.preview)return {step:2,reason:'必须先调用真实切分预览，未经预览不能配置下一步'};
  const mismatch=previewMismatch(state,state.preview);
  if(mismatch)return {step:2,reason:mismatch.reason+'（未经重新预览确认不能继续）'};
  if(!state.previewConfirmed)return {step:2,reason:'请在预览面板核对服务端完整文档集与切分块后显式确认，才能继续'};
  return null;
 }
 if(state.step===3){
  if(!state.model)return {step:3,reason:'请从锁定模型目录选择 Embedding 模型（含指纹）'};
  if(!state.model.available)return {step:3,reason:'所选模型当前不可用，不能建索引'};
  return null;
 }
 if(!state.builtVersion)return {step:4,reason:'索引版本尚未就绪：需要满足已确认预览+已选模型后显式建索引'};
 return null;
}
/** 建索引前置守卫：预览在途且签名匹配 + 已显式确认 + 模型可用（R-KB-02"预览→确认→建索引"显式链）。 */
export function wizardBuildGuard(state:WizardState):string|null{
 if(!state.uploads.length||state.uploads.some(upload=>upload.status!=='parsed'||!upload.kb_doc_id))return '步骤1未完成：文档集不完整';
 if(!state.preview)return '未预览：建索引前必须先获得服务端真实切分预览';
 const mismatch=previewMismatch(state,state.preview);
 if(mismatch)return '预览已失效：'+mismatch.reason;
 if(!state.previewConfirmed)return '未确认：请在步骤2核对服务端完整文档集与预览块后显式确认';
 if(!state.model||!state.model.available)return '未选模型：请返回步骤3从锁定目录选择可用Embedding模型';
 return null;
}
export function wizardStepLabels():string[]{return ['1 上传文档','2 切分配置与预览','3 Embedding模型','4 建索引版本'];}

// ---- HTTP 单点（全部端点只在此处；404/405/501=未接如实） ----

const KB_BASE='/v1/rag/kb';
const NOT_ROUTED=[404,405,501] as const;
export interface KbRequestContext{token:string;signal?:AbortSignal}
async function kbFetch(path:string,init:RequestInit,context:KbRequestContext,timeoutMs=30000):Promise<Response>{
 const active=new AbortController(),timer=setTimeout(()=>active.abort(),timeoutMs);
 if(context.signal)context.signal.addEventListener('abort',()=>active.abort(),{once:true});
 try{return await fetch(KB_BASE+path,{...init,cache:'no-store',redirect:'error',credentials:'omit',signal:active.signal,headers:{Authorization:'Bearer '+context.token,'Content-Type':'application/json',...(init.headers as Record<string,string>|undefined)}});}
 finally{clearTimeout(timer);}
}
async function kbErrorDetail(response:Response):Promise<string>{
 try{const body=await response.json();const row=object(body);const code=typeof row?.code==='string'?row.code:'';const detail=typeof row?.detail==='string'?row.detail.slice(0,300):'';return code?'['+code+'] '+(detail||''):detail;}catch{return '';}
}
/** 读三态：未接=unavailable（无数据）；其余非2xx/异常/形状无效=failed。 */
async function kbRead<T>(path:string,context:KbRequestContext,parse:(raw:unknown)=>T,method:'GET'|'POST'|'PUT'='GET',body?:unknown,timeoutMs?:number):Promise<KbRead<T>>{
 let response:Response;
 try{response=await kbFetch(path,{method,body:body===undefined?undefined:JSON.stringify(body)},context,timeoutMs);}
 catch{return {kind:'failed',message:'知识库API请求失败或中断；未采用任何旧结果，未自动重试。'};} // 无 status=结果未知（未拿到响应）
 if(NOT_ROUTED.includes(response.status as 404|405|501))return {kind:'unavailable',message:'KB API 未接（HTTP '+response.status+'；B2落地前如实呈现，本动作不可用，无占位数据）。'};
 if(!response.ok){const detail=await kbErrorDetail(response);return {kind:'failed',message:'HTTP '+response.status+(detail?'：'+detail:'')+'：请求未通过，未采用旧结果。',status:response.status};}
 try{return {kind:'ok',value:parse(await response.json())};}
 catch(e){return {kind:'failed',message:(e instanceof Error?e.message:'KB响应形状无效，未采用。'),status:response.status};} // 2xx 但形状无效：服务端已执行，结果不可采信=未知
}
const kbListParser=(raw:unknown):KbSummary[]=>{const rows=Array.isArray(raw)?raw:(object(raw)?.items??null);if(!rows||!Array.isArray(rows))throw new Error('KB列表信封无效');return rows.map(parseKbSummary);};

/** KB列表（R-KB-07：文档数/当前索引版本/挂载数全部服务端聚合）。 */
export function fetchKbList(context:KbRequestContext):Promise<KbRead<KbSummary[]>>{return kbRead('/kbs',context,kbListParser);}
/** 创建KB（最小字段显式提交；request_id幂等由服务端判定）。 */
export function createKb(input:{request_id:string;name:string;chunking:KbChunking},context:KbRequestContext):Promise<KbRead<KbSummary>>{
 const name=input.name.trim();
 if(!name||name.length>128)throw new Error('KB名称须为1-128字符');
 return kbRead('/kbs',context,parseKbSummary,'POST',{request_id:input.request_id,name,chunking:input.chunking});
}
/** KB详情（文档管理+版本历史单一真相）。 */
export function fetchKbDetail(kbId:string,context:KbRequestContext):Promise<KbRead<KbDetail>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 return kbRead('/kbs/'+kbId,context,parseKbDetail);
}
export interface KbAccessReceipt{kb_id:string;active:boolean;updated:boolean}
function parseKbAccessReceipt(value:unknown):KbAccessReceipt{
 const row=object(value);if(!row)throw new Error('KB授权回执格式无效');
 const kbId=uuid(row.kb_id);
 if(kbId===null||typeof row.active!=='boolean'||row.updated!==true)throw new Error('KB授权回执字段无效');
 return {kb_id:kbId,active:row.active,updated:true};
}
/** KB授权（沿既有access语义：active/subjects/groups/roles；仅owner；回执后需重读详情权威行）。 */
export function putKbAccess(kbId:string,wanted:{active:boolean;subjects:string[];groups:string[];roles:string[]},context:KbRequestContext):Promise<KbRead<KbAccessReceipt>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 return kbRead('/kbs/'+kbId+'/access',context,parseKbAccessReceipt,'PUT',wanted);
}
/** 向导步骤1：逐文件上传（TXT/MD；失败出口逐文件呈现，不静默跳过）。 */
export function uploadKbDocument(kbId:string,input:{request_id:string;filename:string;content:string;format:'txt'|'md'},context:KbRequestContext):Promise<KbRead<KbDocument>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 if(!input.filename||input.filename.length<5||input.filename.length>128||/[\\/\x00-\x1f]/.test(input.filename))throw new Error('文件名须为5-128字符且不含路径控制字符');
 if(!/\.(txt|md)$/i.test(input.filename))throw new Error('仅支持 TXT/MD 文件');
 if(!input.content||new TextEncoder().encode(input.content).length>65536)throw new Error('文档须为非空且不超过64 KiB');
 return kbRead('/kbs/'+kbId+'/documents',context,parseKbDocument,'POST',{request_id:input.request_id,filename:input.filename,content:input.content,format:input.format,synthetic:true});
}
/** 向导步骤2：真实切分预览（服务端按当前配置计算；未预览不建索引）。 */
export function previewKbChunking(kbId:string,chunking:KbChunking,context:KbRequestContext):Promise<KbRead<KbPreview>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 return kbRead('/kbs/'+kbId+'/chunking/preview',context,parseKbPreview,'POST',{chunking});
}
/** 向导步骤3：Embedding模型目录（锁定目录；显示维度/指纹）。 */
export function fetchKbEmbeddingModels(context:KbRequestContext):Promise<KbRead<KbEmbeddingModel[]>>{
 return kbRead('/embedding-models',context,(raw:unknown)=>{const rows=Array.isArray(raw)?raw:(object(raw)?.items??null);if(!rows||!Array.isArray(rows))throw new Error('KB模型目录信封无效');return rows.map(parseKbEmbeddingModel);});
}
/** 向导步骤4/管理页重索引：建不可变索引版本（显式confirm+KB revision CAS；切分参数+模型指纹入版本）。 */
export function buildKbIndexVersion(kbId:string,input:{request_id:string;expected_kb_revision:number;chunking:KbChunking;embedding_source:string;neural_models?:{embedding_digest:string;reranker_digest:string};document_ids?:string[]},context:KbRequestContext):Promise<KbRead<KbIndexVersion>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 if(!int(input.expected_kb_revision,1,1e9))throw new Error('KB revision无效，请刷新详情后重试');
 return kbRead('/kbs/'+kbId+'/index-versions',context,parseKbIndexVersion,'POST',{request_id:input.request_id,expected_kb_revision:input.expected_kb_revision,chunking:input.chunking,embedding_source:input.embedding_source,...(input.neural_models?{neural_models:input.neural_models}:{}),...(input.document_ids?{document_ids:input.document_ids}:{}),confirm:true},120000);
}
/** 版本历史（含回滚语义的状态由服务端权威行表达）。 */
export function fetchKbIndexVersions(kbId:string,context:KbRequestContext):Promise<KbRead<KbIndexVersion[]>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 return kbRead('/kbs/'+kbId+'/index-versions',context,(raw:unknown)=>{const rows=Array.isArray(raw)?raw:(object(raw)?.items??null);if(!rows||!Array.isArray(rows))throw new Error('KB版本列表信封无效');return rows.map(parseKbIndexVersion);});
}
export interface KbRollbackReceipt{kb_id:string;active_version:number;retired:number[];index_digest:string}
function parseKbRollbackReceipt(value:unknown):KbRollbackReceipt{
 const row=object(value);if(!row)throw new Error('KB回滚回执格式无效');
 const kbId=uuid(row.kb_id),active=int(row.active_version,1,1e9),digest=hash64(row.index_digest);
 const retired=Array.isArray(row.retired)?row.retired:[];
 if(kbId===null||active===null||digest===null||retired.some(item=>!int(item,1,1e9)))throw new Error('KB回滚回执字段无效');
 return {kb_id:kbId,active_version:active,retired:retired as number[],index_digest:digest};
}
/** 版本回滚（RB01语义真状态迁移；digest不变，服务端校验目标完整可复现）。 */
export function rollbackKbIndexVersion(kbId:string,version:number,context:KbRequestContext):Promise<KbRead<KbRollbackReceipt>>{
 if(!uuid(kbId)||!int(version,1,1e9))throw new Error('KB回滚目标无效');
 return kbRead('/kbs/'+kbId+'/index-versions/'+version+'/rollback',context,parseKbRollbackReceipt,'POST',{version});
}
/** 召回工作台：真实检索（top-k分数/高亮span/模式参数严格回验）。 */
export function recallKb(kbId:string,params:KbRecallParams&{query:string;version?:number},context:KbRequestContext):Promise<KbRead<KbRecall>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 const query=params.query.trim();
 if(!query||query.length>2000)throw new Error('检索问题须为1-2000字符');
 const body:{query:string;mode:KbRecallParams['mode'];k:number;threshold:number;rrf_k:number;version?:number}={query,mode:params.mode,k:params.k,threshold:params.threshold,rrf_k:params.rrf_k};
 if(params.version!==undefined)body.version=params.version;
 return kbRead('/kbs/'+kbId+'/recall',context,(raw:unknown)=>parseKbRecall(raw,{mode:params.mode,k:params.k,threshold:params.threshold,rrf_k:params.rrf_k}),'POST',body,120000);
}
/** A/B 对比中的一侧差异条目（服务端 recall_diff 的投影）。 */
export interface KbCompareDiffEntry{chunk_id:string;filename:string;ordinal:number;left_rank?:number;right_rank?:number;left_score?:number;right_score?:number;rank_delta?:number;rank?:number;score?:number}
export interface KbCompareDiff{overlap:KbCompareDiffEntry[];only_left:KbCompareDiffEntry[];only_right:KbCompareDiffEntry[];counts:{left:number;right:number;overlap:number;only_left:number;only_right:number}}
export interface KbRecallCompare{
 schema:'local-synthetic-kb-recall-compare-v1';kb_id:string;query_sha256:string;
 left:KbRecall;right:KbRecall;diff:KbCompareDiff;same_version:boolean;same_params:boolean;note:string;
}
const compareEntry=(raw:unknown):KbCompareDiffEntry=>{
 const row=object(raw);const chunkId=row?text(row.chunk_id,128):null;const filename=row?text(row.filename,128):null;
 const ordinal=row?int(row.ordinal,0,1e6):null;
 if(!row||!chunkId||!filename||ordinal===null)throw new Error('对比差异条目无效');
 const rankOf=(v:unknown)=>(typeof v==='number'&&Number.isSafeInteger(v)&&v>=1?v:undefined);
 const scoreOf=(v:unknown)=>(typeof v==='number'&&Number.isFinite(v)?v:undefined);
 return {chunk_id:chunkId,filename,ordinal,left_rank:rankOf(row.left_rank),right_rank:rankOf(row.right_rank),
  left_score:scoreOf(row.left_score),right_score:scoreOf(row.right_score),rank_delta:scoreOf(row.rank_delta),
  rank:rankOf(row.rank),score:scoreOf(row.score)};
};
export function parseKbRecallCompare(raw:unknown,expected:{left:KbRecallParams;right:KbRecallParams}):KbRecallCompare{
 const row=object(raw);if(!row)throw new Error('A/B对比响应格式无效');
 if(row.schema!=='local-synthetic-kb-recall-compare-v1')throw new Error('A/B对比响应schema不符');
 const kbId=uuid(row.kb_id),querySha=hash64(row.query_sha256);
 if(!kbId||!querySha||typeof row.same_version!=='boolean'||typeof row.same_params!=='boolean')throw new Error('A/B对比响应字段无效');
 const left=parseKbRecall(row.left,expected.left),right=parseKbRecall(row.right,expected.right);
 if(left.kb_id!==kbId||right.kb_id!==kbId||left.query_sha256!==querySha||right.query_sha256!==querySha)throw new Error('A/B对比两侧与请求不一致');
 const diffRow=object(row.diff);if(!diffRow)throw new Error('A/B对比差异无效');
 const countsRow=object(diffRow.counts);if(!countsRow)throw new Error('A/B对比差异计数无效');
 const count=(v:unknown,label:string)=>{const n=int(v,0,1e6);if(n===null)throw new Error('A/B对比计数无效：'+label);return n;};
 const counts={left:count(countsRow.left,'left'),right:count(countsRow.right,'right'),overlap:count(countsRow.overlap,'overlap'),only_left:count(countsRow.only_left,'only_left'),only_right:count(countsRow.only_right,'only_right')};
 if(counts.left!==left.results.length||counts.right!==right.results.length)throw new Error('A/B对比计数与两侧结果不一致');
 const list=(value:unknown,label:string)=>{if(!Array.isArray(value))throw new Error('A/B对比差异列表无效：'+label);return value.map(compareEntry);};
 return {schema:'local-synthetic-kb-recall-compare-v1',kb_id:kbId,query_sha256:querySha,left,right,
  diff:{overlap:list(diffRow.overlap,'overlap'),only_left:list(diffRow.only_left,'only_left'),only_right:list(diffRow.only_right,'only_right'),counts},
  same_version:row.same_version,same_params:row.same_params,note:text(row.note,512)??''};
}
/** A/B 召回对比：同一 query 两套参数（可跨版本）并排真实召回 + 集合差异。 */
export function recallKbCompare(kbId:string,query:string,left:KbRecallParams&{version?:number},right:KbRecallParams&{version?:number},context:KbRequestContext):Promise<KbRead<KbRecallCompare>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 const q=query.trim();
 if(!q||q.length>2000)throw new Error('检索问题须为1-2000字符');
 const side=(params:KbRecallParams&{version?:number})=>
  ({mode:params.mode,k:params.k,threshold:params.threshold,rrf_k:params.rrf_k,...(params.version!==undefined?{version:params.version}:{})});
 const body={query:q,left:side(left),right:side(right)};
 return kbRead('/kbs/'+kbId+'/recall-compare',context,
  (raw:unknown)=>parseKbRecallCompare(raw,{left:{mode:left.mode,k:left.k,threshold:left.threshold,rrf_k:left.rrf_k},right:{mode:right.mode,k:right.k,threshold:right.threshold,rrf_k:right.rrf_k}}),
  'POST',body,120000);
}
/** EvalSet列表（经KB详情权威读回；B2未设独立列表端点）。 */
export async function fetchKbEvalSets(kbId:string,context:KbRequestContext):Promise<KbRead<KbEvalSet[]>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 const read=await fetchKbDetail(kbId,context);
 return read.kind==='ok'?{kind:'ok',value:read.value.evalsets}:read;
}
/** 创建EvalSet（query+期望命中逐字校验由服务端对绑定版本chunks执行；1-50例）。 */
export function createKbEvalSet(kbId:string,input:{request_id:string;name:string;agent_id:string;kb_version:number;cases:KbEvalCaseInput[]},context:KbRequestContext):Promise<KbRead<KbEvalSet>>{
 if(!uuid(kbId))throw new Error('KB标识无效');
 if(!input.name.trim()||input.name.trim().length>128)throw new Error('评测集名称须为1-128字符');
 if(!input.agent_id.trim()||input.agent_id.trim().length>64)throw new Error('评测集必须绑定Agent标识（既有回归链same-Agent语义）');
 if(!int(input.kb_version,1,1e9))throw new Error('评测集必须绑定KB索引版本');
 if(!input.cases.length||input.cases.length>50)throw new Error('评测集须包含1-50条用例');
 return kbRead('/kbs/'+kbId+'/evalsets',context,parseKbEvalSet,'POST',{request_id:input.request_id,name:input.name.trim(),agent_id:input.agent_id.trim(),kb_version:input.kb_version,cases:input.cases});
}
/** 编辑draft评测集（全量替换cases；冻结后不可改）。 */
export function editKbEvalSet(evalsetId:string,input:{request_id:string;expected_revision:number;name:string;cases:KbEvalCaseInput[]},context:KbRequestContext):Promise<KbRead<KbEvalSet>>{
 if(!uuid(evalsetId))throw new Error('评测集标识无效');
 if(!input.name.trim()||input.name.trim().length>128||!input.cases.length||input.cases.length>50)throw new Error('评测集名称或用例数无效（1-50例）');
 return kbRead('/evalsets/'+evalsetId,context,parseKbEvalSet,'PUT',{request_id:input.request_id,expected_revision:input.expected_revision,name:input.name.trim(),cases:input.cases});
}
/** 冻结EvalSet（CAS revision+request幂等；物化为既有QualityDataset，未冻结不能跑回归）。 */
export function freezeKbEvalSet(evalsetId:string,input:{request_id:string;expected_revision:number},context:KbRequestContext):Promise<KbRead<KbEvalSet>>{
 if(!uuid(evalsetId))throw new Error('评测集标识无效');
 if(!int(input.expected_revision,1,1e9))throw new Error('评测集revision无效，请刷新后重试');
 return kbRead('/evalsets/'+evalsetId+'/freeze',context,parseKbEvalSet,'POST',{request_id:input.request_id,expected_revision:input.expected_revision});
}
/** 一键跑质量回归（镜像既有quality_regressions.Start：agent_version+expected_config_digest+显式consent；政策不变）。 */
export function startKbEvalRegression(evalsetId:string,input:{request_id:string;agent_version:string;expected_config_digest:string;consent:boolean},context:KbRequestContext):Promise<KbRead<KbRegressionReceipt>>{
 if(!uuid(evalsetId))throw new Error('评测集标识无效');
 if(!input.agent_version.trim()||input.agent_version.trim().length>32)throw new Error('回归须绑定Agent版本（既有链same-Agent语义）');
 if(!hash64(input.expected_config_digest))throw new Error('回归须提供候选配置摘要（64位hex，来自已保存候选）');
 if(input.consent!==true)throw new Error('回归须显式确认consent后发起');
 return kbRead('/evalsets/'+evalsetId+'/regressions',context,parseKbRegressionReceipt,'POST',{request_id:input.request_id,agent_version:input.agent_version.trim(),expected_config_digest:input.expected_config_digest,consent:true},120000);
}
/** 既有报告视图跳转（QualityWorkbench hints：agent/version；无agent绑定时不可构造，如实返回''）。 */
export function kbRegressionHref(receipt:KbRegressionReceipt):string{
 if(!receipt.agent_id)return '';
 return '/manage/evaluations?'+new URLSearchParams({agent:receipt.agent_id,...(receipt.agent_version?{version:receipt.agent_version}:{})}).toString();
}
/** D8匹配数据面（GET /match?agent_id&agent_version；与保存预检同源，判定全部服务端产生）。 */
export function fetchKbMatchItems(context:KbRequestContext,agentId:string,agentVersion:string):Promise<KbRead<KbMatchItem[]>>{
 if(!agentId.trim()||agentId.trim().length>64||!agentVersion.trim()||agentVersion.trim().length>32)throw new Error('KB匹配须绑定Agent标识与版本（先保存底稿）');
 const query='?'+new URLSearchParams({agent_id:agentId.trim(),agent_version:agentVersion.trim()}).toString();
 return kbRead('/match'+query,context,(raw:unknown)=>{const row=object(raw);const rows=row?.items??null;if(!row||row.protocol!=='kb-match-v1'||!Array.isArray(rows))throw new Error('KB匹配列表信封无效');return rows.map(parseKbMatchItem);});
}
/** 保存预检（POST /validate {config}；服务端强制+拒绝留痕，前端只呈现结果，不可绕过）。 */
export function preflightKbMount(config:Record<string,unknown>,context:KbRequestContext):Promise<KbRead<{protocol:string;reference:Record<string,unknown>;contract:KbMountContract}>>{
 return kbRead('/validate',context,(raw:unknown)=>{const row=object(raw);if(!row||row.protocol!=='synthetic-kb-mount-v1')throw new Error('KB预检回执无效');const reference=object(row.reference);if(!reference)throw new Error('KB预检引用无效');return {protocol:'synthetic-kb-mount-v1',reference,contract:parseKbMountContract(row.contract)};},'POST',{config});
}

/** D8修复跳转（仅路由映射；权威判定与原因来自服务端）：授权→KB详情授权区，索引未就绪/漂移→KB详情索引区。 */
export function kbFixHref(kbId:string,code:string):string{
 if(!uuid(kbId))return '/manage/knowledge';
 const target=code==='KB_UNAUTHORIZED'?'authorize':code==='KB_INDEX_NOT_READY'||code==='KB_FINGERPRINT_DRIFT'?'index':'';
 return '/manage/knowledge?'+new URLSearchParams({kb:kbId,...(target?{action:target}:{})}).toString();
}

// ---- 身份/目标代次栅栏（QR02）：身份或目标一变，旧代次的在途请求既被中止也不得被采用 ----

/** 一次请求的发起上下文：代次+身份令牌+AbortSignal。令牌只保存在内存，不落盘/不入日志。 */
export interface KbFenceScope{generation:number;token:string;aborted:boolean;signal:AbortSignal}
export interface KbGenerationFence{
 readonly generation:number;
 readonly token:string;
 /** 捕获当前代次（每次发起请求前调用）。 */
 scope():KbFenceScope;
 /** 该 scope 的响应是否仍可被采用（代次/身份一致且未被中止）。 */
 accepts(scope:KbFenceScope):boolean;
 /** 身份（令牌/租户载体）变化：代次递增、中止在途、返回是否真的变了。 */
 updateIdentity(token:string):boolean;
 /** 目标（KB/文档）变化：代次递增、中止在途，返回是否真的变了。 */
 updateTarget(targetKey:string|null):boolean;
 readonly targetKey:string|null;
 /** 页面卸载：中止在途（不再复活）。 */
 dispose():void;
}
/**
 * 身份代次栅栏：单计数器覆盖身份与目标两级变化——任一变即令旧代次的响应失效。
 * 仅做"逻辑取消 + 迟到响应丢弃"（父政策：不要求物理断连；mock/代理忽略 abort 时仍由代次栅栏丢弃）。
 */
export function createKbGenerationFence(initialToken=''):KbGenerationFence{
 let generation=1,token=initialToken,targetKey:string|null=null,controller=new AbortController();
 const rotate=()=>{controller.abort();controller=new AbortController();};
 return {
  get generation(){return generation;},
  get token(){return token;},
  get targetKey(){return targetKey;},
  scope(){return {generation,token,aborted:controller.signal.aborted,signal:controller.signal};},
  accepts(scope){return !scope.signal.aborted&&scope.generation===generation&&scope.token===token;},
  updateIdentity(next){
   if(next===token)return false;
   generation+=1;token=next;targetKey=null;rotate();
   return true;
  },
  updateTarget(next){
   if(next===targetKey)return false;
   generation+=1;targetKey=next;rotate();
   return true;
  },
  dispose(){rotate();},
 };
}
export type KbFencedRead<T>=KbRead<T>|{kind:'stale';message:string};
/**
 * 带代次栅栏的调用：只用发起时的令牌/信号；响应到达后若代次或身份已变（或已被中止）→ `stale`：
 * 既不采用成功结果，也不把错误挂到新身份上；不自动重试、不补拉。调用方必须显式处理 `stale`。
 */
export async function kbFenced<T>(fence:KbGenerationFence,run:(context:{token:string;signal:AbortSignal})=>Promise<KbRead<T>>):Promise<KbFencedRead<T>>{
 const scope=fence.scope();
 let read:KbRead<T>;
 try{read=await run({token:scope.token,signal:scope.signal});}
 catch{return fence.accepts(scope)?{kind:'failed',message:'知识库API请求失败或中断；未采用任何旧结果，未自动重试。'}:{kind:'stale',message:'身份或目标已变化：该请求结果已丢弃（不采用、不重发）。'};}
 if(!fence.accepts(scope))return {kind:'stale',message:'身份或目标已变化：该响应已丢弃（不采用、不重发、不当作已发生）。'};
 return read;
}

// ---- 已派发写的未知结果台账（QR02-N5）：只记录、不重发；切身份不重放 ----

export type KbWriteKind='create'|'access'|'rollback'|'upload'|'build-index';
export interface KbUnknownWrite{key:string;kind:KbWriteKind;request_id:string|null;target:string|null;detail:string}
export interface KbWriteLedger{
 /** 派发写时登记（key 建议用请求幂等 id；无服务端 request_id 时用本地生成 id）。 */
 start(input:{key:string;kind:KbWriteKind;request_id?:string|null;target?:string|null;detail?:string}):void;
 /** 已获得确定结果（成功/明确拒绝）：出账。 */
 settle(key:string):void;
 /** 结果未知（迟到/中止/代次失效）：转入未知台账，绝不重发。 */
 abandon(key:string):KbUnknownWrite|null;
 /** 身份或目标变化：把所有在途写转未知（返回本次新增条目）。 */
 abandonAll():KbUnknownWrite[];
 /** 本人只读核对后收口。 */
 acknowledge(key:string):void;
 readonly unknown:readonly KbUnknownWrite[];
 readonly inflight:readonly string[];
 clear():void;
}
export function createKbWriteLedger():KbWriteLedger{
 const inflight=new Map<string,{kind:KbWriteKind;request_id:string|null;target:string|null;detail:string}>();
 const unknown=new Map<string,KbUnknownWrite>();
 const toUnknown=(key:string)=>{const row=inflight.get(key);if(!row)return null;inflight.delete(key);const entry:KbUnknownWrite={key,...row};unknown.set(key,entry);return entry;};
 return {
  start(input){inflight.set(input.key,{kind:input.kind,request_id:input.request_id??null,target:input.target??null,detail:input.detail??''});},
  settle(key){inflight.delete(key);},
  abandon(key){return toUnknown(key);},
  abandonAll(){const added:KbUnknownWrite[]=[];for(const key of [...inflight.keys()]){const entry=toUnknown(key);if(entry)added.push(entry);}return added;},
  acknowledge(key){unknown.delete(key);},
  get unknown(){return [...unknown.values()];},
  get inflight(){return [...inflight.keys()];},
  clear(){inflight.clear();unknown.clear();},
 };
}

// ---- 质量回归提交（QR06）：提交前完整校验 + 异步 catch/finally + 未知写锁语义 ----

export interface KbRegressionForm{agent_version:string;expected_config_digest:string;consent:boolean}
export interface KbRegressionUnknownPending{evalset_id:string;request_id:string}
/** 组件端口：busy 只表达"正在提交"；未知结果用 unknown 保留原 request 绑定与写锁（不重发）。 */
export interface KbRegressionPorts{
 busy:(evalsetId:string)=>void;
 idle:()=>void;
 error:(message:string)=>void;
 notice:(message:string)=>void;
 stale:(message:string)=>void;
 unknown:(pending:KbRegressionUnknownPending,message:string)=>void;
 receipt:(row:KbRegressionReceipt|null)=>void;
}
export interface KbRegressionDeps{
 fence:KbGenerationFence;
 requestId?:()=>string;
 call?:(evalsetId:string,body:{request_id:string;agent_version:string;expected_config_digest:string;consent:boolean},context:KbRequestContext)=>Promise<KbRead<KbRegressionReceipt>>;
}
export type KbRegressionOutcome={kind:'blocked';reason:string}|{kind:'ok';receipt:KbRegressionReceipt}|{kind:'unknown';request_id:string}|{kind:'rejected';message:string}|{kind:'stale'};
const KB_REGRESSION_STALE='身份或目标已变化：上一次回归提交的结果未确认，本次不会重发；请在当前身份重新核对状态。';
const digestHex=/^[a-f0-9]{64}$/;
/** 提交前完整校验（置 busy 之前）：返回可读原因或 null。空/非hex/长度不符/含空格/未冻结/未consent 一律本地拒绝。 */
export function validateKbRegressionSubmit(evalset:{evalset_id?:string;state?:string}|null|undefined,form:KbRegressionForm):string|null{
 if(!evalset||!uuid(evalset.evalset_id))return '评测集标识无效：请先读取评测集再发起回归。';
 if(evalset.state!=='frozen')return '仅已冻结的评测集可发起质量回归：请先冻结该评测集。';
 const version=typeof form?.agent_version==='string'?form.agent_version.trim():'';
 if(!version||version.length>32)return 'Agent版本须为1-32字符（既有回归链same-Agent语义）。';
 const digest=typeof form?.expected_config_digest==='string'?form.expected_config_digest:'';
 if(!digest)return '候选配置摘要不能为空：请填入已保存候选的64位hex配置摘要。';
 if(/\s/.test(digest))return '候选配置摘要不得包含空格或换行：请填64位小写hex。';
 if(!digestHex.test(digest))return digest.length!==64?('候选配置摘要须恰好64位hex（当前 '+digest.length+' 位）。'):'候选配置摘要只能包含0-9/a-f（64位小写hex）。';
 if(form.consent!==true)return '须显式勾选consent确认后才可发起质量回归。';
 return null;
}
/**
 * 发起质量回归（QR06 单点）：校验→busy→一次派发→分类收口。
 * 分类：stale=身份/目标已变（丢弃，不重发、不显示旧回执）；4xx/未接=确定拒绝（可重试）；
 * 无 status（网络中断/超时/中止）或 5xx/2xx形状无效=**结果未知**→保留原 request 与写锁，只读核对后收口。
 * `finally` 只复位"正在提交"标志，绝不把未知写当成"未发生"。
 */
export async function submitKbRegression(evalset:KbEvalSet,form:KbRegressionForm,ports:KbRegressionPorts,deps:KbRegressionDeps):Promise<KbRegressionOutcome>{
 const reason=validateKbRegressionSubmit(evalset,form);
 if(reason){ports.error(reason);return {kind:'blocked',reason};}
 const request_id=deps.requestId?deps.requestId():crypto.randomUUID();
 const call=deps.call??startKbEvalRegression;
 let localError:string|null=null; // 适配器同步抛错=未派发（本地校验），与"已派发但无响应"区分
 ports.receipt(null);
 ports.busy(evalset.evalset_id);
 try{
  const read=await kbFenced(deps.fence,({token,signal})=>{
   try{return call(evalset.evalset_id,{request_id,agent_version:form.agent_version.trim(),expected_config_digest:form.expected_config_digest,consent:true},{token,signal});}
   catch(e){localError=e instanceof Error?e.message:String(e);throw e;}
  });
  if(localError!==null){ports.error(localError+'（本地校验未通过：本请求未派发，可修正后重试。）');return {kind:'rejected',message:localError};}
  if(read.kind==='stale'){ports.stale(KB_REGRESSION_STALE);return {kind:'stale'};}
  if(read.kind==='ok'){
   ports.receipt(read.value);
   ports.notice('回归已提交至既有质量链：regression '+read.value.regression_id+'（'+read.value.status+'）。');
   return {kind:'ok',receipt:read.value};
  }
  if(read.kind==='unavailable'){ports.error(read.message);return {kind:'rejected',message:read.message};}
  const status=read.status;
  if(typeof status==='number'&&status>=400&&status<500){ports.error(read.message+'（未冻结或绑定不满足时由服务端拒绝，如实呈现。）');return {kind:'rejected',message:read.message};}
  const message='回归提交结果未知（请求 '+request_id+'）：未自动重发、也未当作未发生。请按原请求到既有质量回归/报告视图只读核对，确认后在本页收口。';
  ports.unknown({evalset_id:evalset.evalset_id,request_id},message);
  return {kind:'unknown',request_id};
 }finally{ports.idle();}
}
