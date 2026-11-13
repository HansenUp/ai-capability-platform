import type {Operator} from './console-client';
import {ragDocument,ragReference,type RagDocument,type RagReference} from './rag-agent-flow';
export const RAG_GENERATION_V2='bounded-cited-chat-json-v2' as const;
export const RAG_GENERATION_V3='bounded-cited-chat-json-v3' as const;
export const RAG_EVALUATION_TYPED='typed-record-canonical-nli-v1' as const;
export const RAG_EVALUATION_RECORD='cited-scoped-atomic-nli-v1' as const;
export type RagEvaluationPolicy=typeof RAG_EVALUATION_V2|typeof RAG_EVALUATION_RECORD|typeof RAG_EVALUATION_TYPED;
export const RAG_EVALUATION_V2='cited-claims-nli-v2' as const;
export const RAG_GENERATION_V4='bounded-cited-chat-json-14b-v4' as const;
export type RagGenerationPolicy=typeof RAG_GENERATION_V2|typeof RAG_GENERATION_V3|typeof RAG_GENERATION_V4;
export type RagMode='keyword'|'neural_generation';
export type RagScope={operator:Operator;sessionId:string;agentId:string;version:string};
export type BuilderRagDocument=RagDocument&{content_sha256:string;parser_version:string};
export type BuilderRagProfile={profile_id:string;mode:RagMode;document:BuilderRagDocument;model_alias:'default-chat';harness:'mock';config:{data_class:'public';tools:[];synthetic_rag:RagReference}};
function object(v:unknown):Record<string,unknown>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('RAG模板格式不可核验。');return v as Record<string,unknown>;}
const hash=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
function scoped(raw:unknown,s:RagScope,protocol:string){const v=object(raw);if(v.protocol!==protocol||v.session_id!==s.sessionId||v.agent_id!==s.agentId||v.version!==s.version||v.tenant_id!==s.operator.tenant||v.user_id!==s.operator.user||v.available!==true||v.complete!==false||v.selection_is_authorization!==false)throw new Error('RAG目录身份、会话或目标不符。');return v;}
function document(raw:unknown):BuilderRagDocument{const v=object(raw),doc=ragDocument(v);if(!hash(v.content_sha256)||typeof v.parser_version!=='string'||!v.parser_version||v.parser_version.length>128||doc.filename.length>128||/[\\/\x00-\x1f]/.test(doc.filename))throw new Error('RAG文档来源摘要不可核验。');return JSON.parse(JSON.stringify(v)) as BuilderRagDocument;}
export function parseBuilderRagDocuments(raw:unknown,s:RagScope):BuilderRagDocument[]{const v=scoped(raw,s,'builder-session-rag-documents-v1');if(!Array.isArray(v.items)||v.items.length>5)throw new Error('RAG目录超出当前读取范围。');const items=v.items.map(document);if(new Set(items.map(d=>d.document_id)).size!==items.length)throw new Error('RAG目录重复。');return items;}
export function parseBuilderRagProfile(raw:unknown,s:RagScope,selected:BuilderRagDocument,mode:RagMode,generationPolicy?:RagGenerationPolicy,evaluationPolicy?:RagEvaluationPolicy,evaluationRevision?:2):BuilderRagProfile{
 if(generationPolicy!==undefined&&(![RAG_GENERATION_V2,RAG_GENERATION_V3,RAG_GENERATION_V4].includes(generationPolicy)||mode!=='neural_generation'))throw new Error('结构化引用生成V2必须明确选择神经生成模式。');
 if(evaluationPolicy!==undefined&&(![RAG_EVALUATION_V2,RAG_EVALUATION_RECORD,RAG_EVALUATION_TYPED].includes(evaluationPolicy)||generationPolicy!==RAG_GENERATION_V4||mode!=='neural_generation'))throw new Error('分行资料事实评测须明确选择本地14B短答与评测V2。');
 if(evaluationRevision!==undefined&&(evaluationRevision!==2||evaluationPolicy!==RAG_EVALUATION_V2))throw new Error('事实评测修订2须显式选择V2。');
 const v=scoped(raw,s,'builder-session-rag-profile-v1'),p=object(v.profile),doc=document(p.document),c=object(p.config);
 if(p.mode!==mode||p.profile_id!==(mode==='keyword'?'local-synthetic-keyword-v1':generationPolicy===RAG_GENERATION_V4?'local-neural-generation-14b-json-v4':generationPolicy===RAG_GENERATION_V3?'local-neural-generation-json-v3':generationPolicy?'local-neural-generation-json-v2':'local-neural-generation-v1')+(evaluationPolicy===RAG_EVALUATION_TYPED?'-quality-typed-v1':evaluationPolicy===RAG_EVALUATION_RECORD?'-quality-record-v1':evaluationPolicy?'-quality-v2':'')+(evaluationRevision?'-r2':'')||p.model_alias!=='default-chat'||p.harness!=='mock'||Object.keys(c).sort().join(',')!=='data_class,synthetic_rag,tools'||c.data_class!=='public'||!Array.isArray(c.tools)||c.tools.length)throw new Error('RAG模板模式或执行配置不符。');
 for(const k of ['document_id','version','sha256','content_sha256','parser_version','filename','neural_index_digest','embedding_manifest_digest','reranker_manifest_digest'] as const)if(doc[k]!==selected[k])throw new Error('RAG模板来源已变化，请重新读取目录。');
 const r=ragReference(c.synthetic_rag);if(r.generation?.policy!==generationPolicy)throw new Error('生成模板政策与本次明确选择不符，不会自动升级或降级。');if(r.document_id!==doc.document_id||r.version!==doc.version||r.sha256!==doc.sha256||r.top_k!==3)throw new Error('RAG模板未绑定所选文档。');
 if(mode==='keyword'){if(r.search||r.generation)throw new Error('关键词模板不能包含隐式模型生成。');}
 else{const q=r.search,g=r.generation;if(!q?.neural||q.mode!=='hybrid'||!q.rerank||!g?.evaluation||(g.evaluation.policy_version!==(evaluationPolicy??'cited-claims-nli-v1')||g.evaluation.policy_revision!==evaluationRevision)||q.vector_index_digest!==doc.neural_index_digest||q.neural.embedding_digest!==doc.embedding_manifest_digest||q.neural.reranker_digest!==doc.reranker_manifest_digest)throw new Error('神经索引、生成或事实评测模型绑定不完整。');}
 return {profile_id:String(p.profile_id),mode,document:doc,model_alias:'default-chat',harness:'mock',config:{data_class:'public',tools:[],synthetic_rag:r}};
}
function enabled(v:unknown):boolean{return v!==null&&v!==false&&v!==0&&v!==''&&v!==undefined&&(!Array.isArray(v)||v.length>0)&&(typeof v!=='object'||v===null||Array.isArray(v)||Object.keys(v).length>0);}
export function applyBuilderRagProfile(text:string,p:BuilderRagProfile):{model_alias:string;harness:string;config:Record<string,unknown>}{
 const c=object(JSON.parse(text));if('data_class' in c&&c.data_class!=='public')throw new Error('当前数据级别不是公开，不能自动降低。');
 if('tools' in c&&(!Array.isArray(c.tools)||c.tools.length))throw new Error('当前有工具配置，请先明确处理，不会自动删除。');
 const present=['local_generation','rag','retrieval_config','knowledge','retrieval','draft_tools','quality_tools','draft_lifecycle','quality_governed'].filter(k=>k in c),active=['skills','hooks','discovery','summaries','user_input','resource_mounts','model_versions'].filter(k=>enabled(c[k]));
 if(present.length||active.length)throw new Error('当前存在不兼容能力：'+[...present,...active].join('、')+'。请先显式处理。');
 const s={operator:{tenant:'check',user:'check',role:'ADMIN'} as Operator,sessionId:'check',agentId:'check',version:'1'};
 const verified=parseBuilderRagProfile({protocol:'builder-session-rag-profile-v1',session_id:'check',agent_id:'check',version:'1',tenant_id:'check',user_id:'check',available:true,complete:false,selection_is_authorization:false,profile:p},s,p.document,p.mode,p.config.synthetic_rag.generation?.policy,p.config.synthetic_rag.generation?.evaluation?.policy_version==='cited-claims-nli-v1'?undefined:p.config.synthetic_rag.generation?.evaluation?.policy_version,p.config.synthetic_rag.generation?.evaluation?.policy_revision);
 const copy=JSON.parse(JSON.stringify(c,(_k,v)=>{if(typeof v==='number'&&!Number.isFinite(v))throw new Error('配置数值无效。');return v;}));
 return {model_alias:verified.model_alias,harness:verified.harness,config:{...copy,...structuredClone(verified.config)}};
}
