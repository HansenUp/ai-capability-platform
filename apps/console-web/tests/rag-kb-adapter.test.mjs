// R-KB批（B1路）adapter单测：rag-kb.ts 三态纪律/解析严格性/召回回验（假打分防线）/高亮span逐字/无假数据。
// 反例锚定：未接伪称空列表、分数或span前端伪造、参数只回显不校验、契约❌原因前端枚举猜测。
import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleUrl} from './support/compile-query-modules.mjs';
const mod=await import(moduleUrl(new URL('../src/rag-kb.ts',import.meta.url)));
const {parseKbChunking,kbChunkingInput,parseKbSummary,parseKbIndexVersion,parseKbPreview,parseKbRecall,parseKbMountContract,parseKbMatchItem,parseKbEvalSet,parseKbRegressionReceipt,highlightSegments,fetchKbList,fetchKbDetail,recallKb,fetchKbEmbeddingModels,fetchKbMatchItems,kbRegressionHref,kbFixHref}=mod;

const UUID='a0b1c2d3-e4f5-4607-8809-0a1b2c3d4e5f',SHA='a'.repeat(64),SHA2='b'.repeat(64);
const kb={kb_id:UUID,name:'客服知识库',owner:'human:alice',tenant_id:'tenant-a',revision:1,active:true,document_count:2,mount_count:1,active_version:2,created_at:'2026-11-12T10:00:00Z',subjects:['human:alice'],groups:[],roles:[]};
const version={kb_id:UUID,version:2,status:'active',chunking:{strategy:'char-fixed',size:512,overlap:64},chunking_version:'kb-chunking-v2-char-fixed512-ov64',embedding:{source:'synthetic-feature-hash256',model:'synthetic-feature-hash256-concepts-v1',dimensions:256},documents:[{kb_doc_id:UUID,filename:'a.txt',content_sha256:SHA,format:'txt'}],chunks:new Array(4).fill(0),chunk_count:4,reason:'initial',index_digest:SHA,created_at:'2026-11-12T10:05:00Z'};
const hit=(over={})=>({kb_doc_id:UUID,filename:'a.txt',ordinal:0,chunk_id:UUID+':0',chunk_sha256:SHA,start:0,end:8,text:'退货退款政策如下',score:0.5,rank:1,spans:[{start:0,end:2,term:'退货'}],stage_scores:{keyword:2,bm25:null,vector:null,fusion:null,rerank:null},...over});
const recallBody={schema:'local-synthetic-kb-search-v1',kb_id:UUID,version:2,index_digest:SHA,query_sha256:SHA2,mode:'keyword',params:{mode:'keyword',k:3,threshold:0,rrf_k:60},matched:true,results:[hit()],stages:{keyword:[],bm25:[],vector:[],fusion:[],rerank:[]},algorithm:{keyword:'unicode-keyword-overlap-v1'}};

test('KB行/切分配置严格解析：合法通过，非法拒绝且不留猜测',()=>{
 assert.deepEqual(parseKbChunking({strategy:'paragraph',size:768,overlap:0}),{strategy:'paragraph',size:768,overlap:0});
 for(const bad of [{strategy:'magic',size:512,overlap:64},{strategy:'char-fixed',size:100,overlap:0},{strategy:'char-fixed',size:512,overlap:512},{strategy:'char-fixed',size:512,overlap:'64'}])assert.throws(()=>parseKbChunking(bad),/无效/);
 assert.equal(parseKbSummary(kb).active_version,2);assert.deepEqual(parseKbSummary(kb).subjects,['human:alice']);
 assert.throws(()=>parseKbSummary({...kb,mount_count:-1}),/无效/);
 assert.throws(()=>parseKbSummary({...kb,active_version:0}),/无效/);
 assert.throws(()=>parseKbSummary({...kb,subjects:'alice'}),/无效/);
 assert.deepEqual(kbChunkingInput({strategy:'char-fixed',size:'512',overlap:'64'}),{strategy:'char-fixed',size:512,overlap:64});
 for(const bad of [{strategy:'char-fixed',size:'64',overlap:'0'},{strategy:'char-fixed',size:'512',overlap:'512'}])assert.throws(()=>kbChunkingInput(bad),/无效/);
});
test('索引版本/预览/契约/评测集/回归回执严格解析',()=>{
 const parsed=parseKbIndexVersion(version);
 assert.equal(parsed.index_digest,SHA);assert.equal(parsed.embedding.dimensions,256);assert.equal(parsed.chunk_count,4);
 assert.equal(parsed.embedding.fingerprint,'synthetic-feature-hash256-concepts-v1'); // 无digest字段时回退锁定模型标识（服务端原样，不伪造digest）
 assert.throws(()=>parseKbIndexVersion({...version,index_digest:'zz'}),/无效/);
 assert.equal(parseKbIndexVersion({kb_id:UUID,version:3,status:'retired',chunking:{strategy:'char-fixed',size:512,overlap:64},chunking_version:'kb-chunking-v2-char-fixed512-ov64',embedding:{source:'synthetic-feature-hash256',model:'synthetic-feature-hash256-concepts-v1',dimensions:256},document_count:2,chunk_count:9,index_digest:SHA,reason:'r',created_at:'t',owner:'human:alice'}).document_count,2); // 列表视图无documents快照也合法（计数来自服务端）
 assert.throws(()=>parseKbIndexVersion({...version,documents:[{kb_doc_id:UUID}]}),/快照/); // 快照存在时字段必须完整
 const preview=parseKbPreview({kb_id:UUID,chunking:{strategy:'char-fixed',size:512,overlap:64},chunking_version:'kb-chunking-v2-char-fixed512-ov64',total_chunks:2,items:[{kb_doc_id:UUID,filename:'a.txt',ordinal:0,start:0,end:6,text:'退货退款政策',sha256:SHA}]});
 assert.equal(preview.total_chunks,2);
 assert.throws(()=>parseKbPreview({kb_id:UUID,chunking:{strategy:'char-fixed',size:512,overlap:64},chunking_version:'x',total_chunks:2,items:[{kb_doc_id:UUID,filename:'a',ordinal:0,start:0,end:9,text:'退货退款政策',sha256:SHA}]}),/边界/); // end-start必须等于文本长度
 const contract={protocol:'kb-mount-contract-v1',type:'RAG',kb_id:UUID,version:2,version_fingerprint:SHA,consumption:{config_key:'synthetic_rag_kb',reference:{kb_id:UUID,version:2,index_digest:SHA,top_k:3}},context_cost_estimate_tokens:512,cost_basis:'estimated:chars-div-3,k-largest-chunks-worst-case',risk_level:'read',requires:{agent_data_class:'public',agent_profile:'model-free-rag'},dependencies:{embedding:{source:'synthetic-feature-hash256',dimensions:256}},status:'active'};
 assert.equal(parseKbMountContract(contract).version_fingerprint,SHA);
 assert.throws(()=>parseKbMountContract({...contract,version_fingerprint:SHA2}),/无效/); // 契约指纹与引用不一致必拒
 assert.equal(parseKbMatchItem({kb_id:UUID,name:'kb-a',active_version:2,mountable:true,version_fingerprint:SHA,contract,reference:{kb_id:UUID,version:2,index_digest:SHA,top_k:3}}).mountable,true);
 assert.throws(()=>parseKbMatchItem({kb_id:UUID,name:'kb-a',active_version:2,mountable:true,version_fingerprint:SHA,contract:null}),/契约/); // ✅必须带契约与指纹
 assert.throws(()=>parseKbMatchItem({kb_id:UUID,name:'kb-a',active_version:null,mountable:false}),/原因/); // ❌必须带服务端原因
 assert.throws(()=>parseKbMatchItem({kb_id:UUID,name:'kb-a',active_version:2,mountable:true,version_fingerprint:SHA,contract,reason_code:'X',reason:'r'}),/不得携带拒绝原因/);
 assert.deepEqual(parseKbMatchItem({kb_id:UUID,name:'kb-a',active_version:null,mountable:false,reason_code:'KB_INDEX_NOT_READY',reason:'去建索引'}).reason_code,'KB_INDEX_NOT_READY');
 assert.equal(parseKbEvalSet({evalset_id:UUID,kb_id:UUID,name:'baseline',agent_id:'agent-a',kb_version:2,state:'draft',revision:1,case_count:0,evalset_digest:null,created_at:'2026-11-12T10:00:00Z'}).state,'draft');
 assert.throws(()=>parseKbEvalSet({evalset_id:UUID,kb_id:UUID,name:'x',agent_id:'a',kb_version:2,state:'frozen',revision:1,case_count:1,evalset_digest:null,created_at:'t'}),/digest/); // 冻结必须有digest
 const receipt=parseKbRegressionReceipt({regression_id:'reg-1',status:'RUNNING',revision:1,binding:{agent_id:'agent-a',agent_version:'3',dataset_id:UUID},children:[],summary:{},created_at:'t'});
 assert.equal(receipt.agent_version,'3');assert.equal(receipt.dataset_id,UUID);
 assert.throws(()=>parseKbRegressionReceipt({regression_id:'r',status:'S',binding:{}}),/无效/);
});
test('召回回验（R-KB-04假打分防线）：参数回显/排名/阈值/span逐字/命中标记',()=>{
 const params={mode:'keyword',k:3,threshold:0,rrf_k:60};
 assert.equal(parseKbRecall(recallBody,params).results.length,1);
 assert.throws(()=>parseKbRecall({...recallBody,params:{...recallBody.params,mode:'vector'}},params),/不一致/); // 模式假切换必拒
 assert.throws(()=>parseKbRecall({...recallBody,params:{...recallBody.params,k:5}},params),/不一致/); // 参数只回显不校验必拒
 assert.throws(()=>parseKbRecall({...recallBody,results:[hit(),hit({rank:1,ordinal:1,chunk_id:UUID+':1'})]},params),/排名/);
 assert.throws(()=>parseKbRecall({...recallBody,results:[hit({score:0.5})],params:{...recallBody.params,threshold:0.8}},{mode:'keyword',k:3,threshold:0.8,rrf_k:60}),/阈值/);
 assert.throws(()=>parseKbRecall({...recallBody,matched:false},params),/命中标记/);
 assert.throws(()=>parseKbRecall({...recallBody,results:[hit({spans:[{start:0,end:2,term:'换货'}]})]},params),/span/); // span文本与片段不一致=伪造
 assert.throws(()=>parseKbRecall({...recallBody,results:[hit({chunk_id:UUID+':9'})]},params),/无效/);
 const segments=highlightSegments(hit().text,[{start:0,end:2,term:'退货'},{start:2,end:4,term:'退款'}]);
 assert.deepEqual(segments,[{text:'退货',mark:true},{text:'退款',mark:true},{text:'政策如下',mark:false}]);
 const overlapped=highlightSegments('abcdef',[{start:0,end:4,term:'abcd'},{start:2,end:5,term:'cde'}]); // 重叠裁剪不丢文本
 assert.equal(overlapped.map(s=>s.text).join(''),'abcdef');
});
const status=(code,body)=>({ok:code<400,status:code,json:async()=>body});
const withFetch=(mock,fn)=>async()=>{const original=globalThis.fetch;globalThis.fetch=mock;try{return await fn();}finally{globalThis.fetch=original;}};
const ctx={token:'tok'};
test('读三态：未接=unavailable无数据；5xx/网络/形状无效=failed；ok=权威行',async()=>{
 await withFetch(async()=>status(404),async()=>{const read=await fetchKbList(ctx);assert.equal(read.kind,'unavailable');assert.ok(!('value'in read),'unavailable不得携带value');assert.match(read.message,/未接/);})();
 for(const code of [405,501])await withFetch(async()=>status(code),async()=>{const read=await fetchKbDetail(UUID,ctx);assert.equal(read.kind,'unavailable');})();
 await withFetch(async()=>status(500,{detail:'boom'}),async()=>{const read=await fetchKbList(ctx);assert.equal(read.kind,'failed');assert.match(read.message,/HTTP 500/);})();
 await withFetch(async()=>{throw new Error('network');},async()=>{assert.equal((await fetchKbList(ctx)).kind,'failed');})();
 await withFetch(async()=>status(200,{items:[kb]}),async()=>{const read=await fetchKbList(ctx);assert.equal(read.kind,'ok');assert.equal(read.value.length,1);})();
 await withFetch(async()=>status(200,{items:[{...kb,name:''}]}),async()=>{assert.equal((await fetchKbList(ctx)).kind,'failed');})(); // 行严格校验，坏行不猜
 await withFetch(async()=>status(200,{}),async()=>{assert.equal((await fetchKbList(ctx)).kind,'failed');})(); // 信封无效
 await withFetch(async()=>status(200,{items:[]}),async()=>{const read=await fetchKbList(ctx);assert.equal(read.kind,'ok');assert.deepEqual(read.value,[]);})(); // 空列表=服务端权威空，可区分未接
});
test('写路径三态与请求形状：recall带query/模式参数；模型目录/契约匹配未接如实',async()=>{
 let captured;
 await withFetch(async(input,init)=>{captured={url:String(input),method:init.method,body:init.body,headers:init.headers};return status(200,recallBody);},async()=>{const read=await recallKb(UUID,{mode:'keyword',k:3,threshold:0,rrf_k:60,query:'退货',version:2},ctx);assert.equal(read.kind,'ok');assert.equal(captured.url,'/v1/rag/kb/kbs/'+UUID+'/recall');assert.equal(captured.method,'POST');assert.equal(captured.headers.Authorization,'Bearer tok');assert.deepEqual(JSON.parse(captured.body),{query:'退货',mode:'keyword',k:3,threshold:0,rrf_k:60,version:2});})();
 await withFetch(async()=>status(404),async()=>{assert.equal((await fetchKbEmbeddingModels(ctx)).kind,'unavailable');})();
 await withFetch(async()=>status(200,{protocol:'kb-embedding-models-v1',items:[{id:'synthetic-feature-hash256',kind:'synthetic-feature-hash',model:'synthetic-feature-hash256-concepts-v1',dimensions:256,available:true}]}),async()=>{const read=await fetchKbEmbeddingModels(ctx);assert.equal(read.kind,'ok');assert.equal(read.value[0].fingerprint,'synthetic-feature-hash256-concepts-v1');})();
 await withFetch(async()=>status(200,{protocol:'kb-embedding-models-v1',items:[{id:'local-pretrained-minilm384',kind:'local-pretrained-onnx',available:false,note:'unavailable'}]}),async()=>{const read=await fetchKbEmbeddingModels(ctx);assert.equal(read.kind,'ok');assert.equal(read.value[0].available,false);})(); // 不可用行如实（无models=不可选）
 await withFetch(async()=>status(200,{protocol:'kb-embedding-models-v1',items:[{id:'magic-model',dimensions:8,available:true}]}),async()=>{const read=await fetchKbEmbeddingModels(ctx);assert.equal(read.kind,'failed');})(); // 目录外来源整读拒绝
 await withFetch(async()=>status(404),async()=>{const read=await fetchKbMatchItems(ctx,'agent-a','3');assert.equal(read.kind,'unavailable');assert.ok(!('value'in read));})();
 assert.throws(()=>fetchKbMatchItems(ctx,'','3'),/须绑定Agent标识与版本/); // 未保存底稿不可读匹配
 await withFetch(async()=>status(200,{items:[]}),async()=>{const read=await fetchKbMatchItems(ctx,'agent-a','3');assert.equal(read.kind,'failed');})(); // 信封缺protocol=形状无效
 await withFetch(async()=>status(200,{protocol:'kb-match-v1',agent_id:'agent-a',agent_version:'3',items:[{kb_id:UUID,name:'kb-a',active_version:null,mountable:false,reason_code:'KB_UNAUTHORIZED',reason:'denied'}],decision_source:'rag.kb.validate'}),async()=>{const read=await fetchKbMatchItems(ctx,'agent-a','3');assert.equal(read.kind,'ok');assert.equal(read.value[0].reason_code,'KB_UNAUTHORIZED');})();
});
test('回归跳转与修复跳转仅由回执/服务端code构造，不编造',()=>{
 assert.equal(kbRegressionHref({regression_id:'r',status:'S',agent_id:'',agent_version:null,dataset_id:null}),''); // 无agent绑定不可构造
 assert.equal(kbRegressionHref({regression_id:'r',status:'S',agent_id:'agent-a',agent_version:'3',dataset_id:null}),'/manage/evaluations?agent=agent-a&version=3');
 assert.equal(kbFixHref(UUID,'KB_UNAUTHORIZED'),'/manage/knowledge?kb='+UUID+'&action=authorize');
 assert.equal(kbFixHref(UUID,'KB_INDEX_NOT_READY'),'/manage/knowledge?kb='+UUID+'&action=index');
 assert.equal(kbFixHref(UUID,'KB_BUDGET_EXCEEDED'),'/manage/knowledge?kb='+UUID); // 预算类无可跳转目标，不带action
});
test('无假数据：adapter不含KB常量行；未接态绝不携带value',async()=>{
 const source=await import('node:fs').then(fs=>fs.readFileSync(new URL('../src/rag-kb.ts',import.meta.url),'utf8'));
 assert.doesNotMatch(source,new RegExp(UUID),'adapter不得内嵌KB行常量');
 assert.doesNotMatch(source,/退货退款/,'adapter不得内嵌示例文档内容');
 assert.match(source,/TODO\(B2-final\)/,'B2终稿对齐占位须显式标注');
});
