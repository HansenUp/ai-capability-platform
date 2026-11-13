<script setup lang="ts">
import {AgentConfigurationError,agentManagementRole,agentReadFailure,parseAgentRows,type AgentReadFailure} from '../agent-list-state';
import {freezeDraftSaveIntent,reconcileDraftSave,type DraftSaveIntent,type DraftSaveRecovery} from '../draft-save-recovery';
import {toolSelectionMode,setToolSelection,readToolSelection,type ToolSelectionMode,type ToolSelectionState} from '../tool-selection';
import {fetchSelectableCatalogTools,selectedToolsChoice,type SelectableToolsRead} from '../selected-admission';
import {validateToolQualityConfig} from '../source-quality';
import BuilderModelProfiles from '../components/BuilderModelProfiles.vue';
import BuilderToolCompatibility from '../components/BuilderToolCompatibility.vue';
import {applyBuilderMetadata,type BuilderMetadata} from '../builder-metadata';
import ExecutionConstraints from '../components/ExecutionConstraints.vue';
import ModelVersionConfig from '../components/ModelVersionConfig.vue';
import GovernedDraftConfig from '../components/GovernedDraftConfig.vue';
import {governedMode} from '../governed-draft';
import {applyRag,ragDocument,ragHint,ragReference,type RagDocument,type RagReference} from '../rag-agent-flow';
import {parseRagEvaluationCatalog,type RagEvaluationCatalog,type RagEvaluationBinding,parseRagGenerativeCatalog,type RagGenerativeCatalog} from '../rag-knowledge';
import {draftRoute} from '../draft-entry-flow';
import {computed,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue';
import {mergeResourceMounts,parseResourceCatalog,readResourceMounts,resourceKey,saveMountedDraft,type ResourceMount,type ResourceCatalog} from '../resource-mounts';
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute} from 'vue-router';
import {ConsoleRequestError,consoleRequest,presentation,savedOperator,type AgentVersion} from '../console-client';
import {configObject,stringList} from '../agent-config';
import {applyBuilderOptions,builderOptions,outputInstruction,type BuilderOptions} from '../builder-options';
import {capabilityLimit,mergeCapabilityEdits,parseCapabilityCatalog,readCapabilityFields,type CapabilityFields,type CapabilityCatalog,parseSkillCatalog,type SkillCatalog} from '../capability-catalog';
import {fetchKbMatchItems,kbFixHref,preflightKbMount,type KbMatchItem} from '../rag-kb';
const route=useRoute(),op=reactive(savedOperator());
let editRevision:number|undefined,editRevisionKey='';
let pendingSave:{intent:DraftSaveIntent;ui:string;configText:string;capabilities:CapabilityFields;options:BuilderOptions;mounts:ResourceMount[]}|null=null;
const saveRecovery=ref<DraftSaveRecovery|null>(null);
const unknownSaveTarget=ref<{agent:string;version:string}|null>(null);
const reconciledDraft=ref<{agent:string;version:string}|null>(null);
const reconciledDraftUrl=computed(()=>reconciledDraft.value?'/manage/builder?'+new URLSearchParams({agent:reconciledDraft.value.agent,version:reconciledDraft.value.version}):'');
const governedBusy=ref(false),localModelBusy=ref(false),saveMetadata=ref(true);
let metadataNew=true;
function selectSyntheticWriteTool(){if(form.tools.length)return;form.tools=['ticket.close_batch'];changed();}
const constraintsValid=ref(true),modelPinsValid=ref(true),constraintsEpoch=ref(0),modelPinsEpoch=ref(0);
const constraintsConfig=computed(()=>{try{return configObject(form.config);}catch{return {};}});
function executionSignature(config:Record<string,unknown>){return JSON.stringify(['execution_limits','context_metering','output_schema'].map(key=>[Object.prototype.hasOwnProperty.call(config,key),config[key]]));}
let lastExecutionSignature=executionSignature({});
function setConstraints(value:Record<string,unknown>){lastExecutionSignature=executionSignature(value);form.config=JSON.stringify(value,null,2);changed();}
const step=ref(1),busy=ref(false),loaded=ref(false),error=ref(''),message=ref(''),dirty=ref(false),uncertain=ref(false);
const options=reactive(builderOptions({}));let originalOptions:BuilderOptions=builderOptions({});
const promptTemplate=ref('custom'),outputKind=ref('structured');
function applyTemplate(){const templates:Record<string,string>={service:'你是客户服务助理。根据已授权的服务资料回答问题，先总结诉求，再列出依据与建议。缺失事实明确说明未知；需要业务变更时先确认并遵守审批。',analyst:'你是经营分析助理。仅使用已授权的数据和指标口径，分别说明统计窗口、币种、完整性及限制；不得将缺失值当作零或编造结论。',assistant:'你是企业工作助理。围绕用户目标给出简洁、可执行的帮助，区分事实与建议，遵守权限、红线和数据范围。'};if(templates[promptTemplate.value]){form.system_prompt=templates[promptTemplate.value]!;changed();}}
function applyOutput(){form.system_prompt=outputInstruction(form.system_prompt,outputKind.value);changed();}
const savingAllowed=computed(()=>agentManagementRole(op.role));
const loadFailure=ref<AgentReadFailure|null>(null);
const emptyForm=()=>({agent_id:'',version:'1',name:'',icon:'',department:'',owner:op.user,system_prompt:'',model_alias:'default-chat',harness:'mock',redlines:'',tools:[] as string[],skills:[] as {name:string;version:string}[],groups:'',roles:'',allowlist:'',config:'{"tools":[]}'});
const form=reactive(emptyForm());
const metadataOf=(value= form):BuilderMetadata=>({name:value.name,icon:value.icon,department:value.department,owner:value.owner,groups:stringList(value.groups),roles:stringList(value.roles),allowlist:stringList(value.allowlist)});
let originalMetadata=metadataOf();
const toolQualityEnabled=computed(()=>{try{return 'quality_tools' in configObject(form.config);}catch{return false;}});
const toolQualityIssue=computed(()=>{try{validateToolQualityConfig({...configObject(form.config),quality_tools:{policy:'local-readonly-tools-v1'},tools:form.tools,skills:form.skills,resource_mounts:mounts.value});return '';}catch(e){return String(e);}});
function toggleToolQuality(enabled:boolean){try{const cfg=configObject(form.config);if(enabled){const next={...cfg,quality_tools:{policy:'local-readonly-tools-v1'},tools:form.tools,skills:form.skills,resource_mounts:mounts.value};validateToolQualityConfig(next);cfg.quality_tools={policy:'local-readonly-tools-v1'};}else delete cfg.quality_tools;form.config=JSON.stringify(cfg,null,2);changed();error.value='';}catch(e){error.value=String(e);}}

const mounts=ref<ResourceMount[]>([]),resourceCatalog=ref<ResourceCatalog|null>(null),resourceError=ref(''),resourceBusy=ref(false);let originalMounts:ResourceMount[]=[];let resourceController:AbortController|null=null,resourceSequence=0;
function clearResources(){resourceSequence++;resourceController?.abort();resourceController=null;resourceCatalog.value=null;resourceError.value='';resourceBusy.value=false;}
const ragAnswer=ref<'extractive'|'generative'>('extractive'),ragGenerator=ref<RagGenerativeCatalog|null>(null);
const ragEvaluation=ref<'legacy'|'faithfulness'>('legacy'),ragEvaluator=ref<RagEvaluationCatalog|null>(null);
const ragProvider=ref<'synthetic'|'pretrained'>('synthetic');
const ragMode=ref<'keyword'|'vector'|'hybrid'>('keyword'),ragRerank=ref(false);
const ragDocuments=ref<RagDocument[]>([]),ragSelected=ref(''),ragChecked=ref<RagDocument|null>(null),ragError=ref(''),ragBusy=ref(false);
let ragSequence=0,ragController:AbortController|null=null;
const ragConfigured=computed(()=>{try{const cfg=configObject(form.config);return cfg.synthetic_rag?ragReference(cfg.synthetic_rag):null;}catch{return null;}});
function syncRagMode(){ragEvaluation.value=ragConfigured.value?.generation?.evaluation?'faithfulness':'legacy';ragAnswer.value=ragConfigured.value?.generation?'generative':'extractive';ragProvider.value=ragConfigured.value?.search?.neural?'pretrained':'synthetic';ragMode.value=ragConfigured.value?.search?.mode??'keyword';ragRerank.value=ragConfigured.value?.search?.rerank??false;}
const ragIncoming=computed(()=>{try{return ragHint(route.query);}catch{return null;}});
function clearRag(){ragGenerator.value=null;ragEvaluator.value=null;ragSequence++;ragController?.abort();ragController=null;ragDocuments.value=[];ragSelected.value='';ragChecked.value=null;ragBusy.value=false;ragError.value='';}
async function readRag(hint=false){
 if(hint){ragEvaluation.value=ragIncoming.value?.generation?.evaluation?'faithfulness':'legacy';ragAnswer.value=ragIncoming.value?.generation?'generative':'extractive';ragProvider.value=ragIncoming.value?.search?.neural?'pretrained':'synthetic';ragMode.value=ragIncoming.value?.search?.mode??'keyword';ragRerank.value=ragIncoming.value?.search?.rerank??false;}
 clearRag();if(!catalogToken.value.trim()){ragError.value='请先填写目录用户访问令牌；未读取或绑定知识。';return;}
 const seq=ragSequence,active=new AbortController();ragController=active;ragBusy.value=true;
 const read=async(path:string)=>{const response=await fetch(path,{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!response.ok)throw new Error('RAG HTTP '+response.status+'：当前授权读取失败');return response.json();};
 try{const identity=await read('/v1/workbench/identity');if(identity.auth_method!=='user'||identity.subject!=='human:'+op.user||identity.tenant_id!==op.tenant)throw new Error('知识令牌与当前Console工作身份不一致');
 if(hint){const reference=ragIncoming.value;if(!reference)throw new Error('知识页传入引用无效；未自动绑定');const item=ragDocument(await read('/v1/rag/documents/'+reference.document_id));if(item.sha256!==reference.sha256||item.version!==reference.version||(reference.search&&(reference.search.neural?(item.neural_index_digest!==reference.search.vector_index_digest||item.embedding_manifest_digest!==reference.search.neural.embedding_digest||item.reranker_manifest_digest!==reference.search.neural.reranker_digest):item.vector_index_digest!==reference.search.vector_index_digest)))throw new Error('传入知识版本已变化');if(reference.generation){const model=parseRagGenerativeCatalog(await read('/v1/rag/generative-model'));if(!model.available||model.manifest_digest!==reference.generation.model_digest)throw new Error('传入生成模型不可用或版本已变化');if(seq===ragSequence)ragGenerator.value=model;if(reference.generation.evaluation){const evaluator=parseRagEvaluationCatalog(await read('/v1/rag/evaluation-model'));if(!evaluator.available||evaluator.manifest_digest!==reference.generation.evaluation.model_digest)throw new Error('传入事实评测模型不可用或政策已变化');if(seq===ragSequence)ragEvaluator.value=evaluator;}}if(seq===ragSequence){ragDocuments.value=[item];ragSelected.value=item.document_id;ragChecked.value=item;}}
 else{const result=await read('/v1/rag/documents');if(!Array.isArray(result.items)||result.items.length>20||result.complete!==false)throw new Error('RAG目录来源无效');const items=result.items.map(ragDocument);if(seq===ragSequence)ragDocuments.value=items;}
 }catch(e){if(seq===ragSequence&&!active.signal.aborted)ragError.value=String(e)+'；未推断为空目录，也未自动重试。';}finally{if(seq===ragSequence){ragBusy.value=false;ragController=null;}}
}
function invalidateRagChoice(){ragGenerator.value=null;ragEvaluator.value=null;if(ragAnswer.value!=='generative')ragEvaluation.value='legacy';if(ragAnswer.value==='generative'){ragProvider.value='pretrained';ragMode.value='hybrid';ragRerank.value=true;}if(ragProvider.value==='pretrained'&&ragMode.value==='keyword')ragMode.value='vector';ragSequence++;ragController?.abort();ragController=null;ragBusy.value=false;ragChecked.value=null;ragError.value='';}
function invalidateRagEvaluationChoice(){ragEvaluator.value=null;ragSequence++;ragController?.abort();ragController=null;ragBusy.value=false;ragChecked.value=null;ragError.value='';}
async function readRagEvaluator(){
 if(ragBusy.value||!catalogToken.value.trim())return;const seq=ragSequence,active=new AbortController();ragController=active;ragBusy.value=true;ragEvaluator.value=null;ragError.value='';
 try{const read=async(path:string)=>{const r=await fetch(path,{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!r.ok)throw new Error('RAG HTTP '+r.status);return r.json();};const identity=await read('/v1/workbench/identity');if(identity.auth_method!=='user'||identity.subject!=='human:'+op.user||identity.tenant_id!==op.tenant)throw new Error('知识令牌与当前Console工作身份不一致');const evaluator=parseRagEvaluationCatalog(await read('/v1/rag/evaluation-model'));if(!evaluator.available)throw new Error('事实评测模型不可用，禁止降级为旧数字规则');if(seq===ragSequence)ragEvaluator.value=evaluator;}catch(e){if(seq===ragSequence&&!active.signal.aborted)ragError.value=String(e);}finally{if(seq===ragSequence){ragBusy.value=false;ragController=null;}}
}
async function readRagGenerator(){
 if(ragBusy.value||!catalogToken.value.trim())return;
 const seq=ragSequence,active=new AbortController();ragController=active;ragBusy.value=true;ragGenerator.value=null;ragError.value='';
 try{const read=async(path:string)=>{const r=await fetch(path,{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!r.ok)throw new Error('RAG HTTP '+r.status);return r.json();};const identity=await read('/v1/workbench/identity');if(identity.auth_method!=='user'||identity.subject!=='human:'+op.user||identity.tenant_id!==op.tenant)throw new Error('知识令牌与当前Console工作身份不一致');const model=parseRagGenerativeCatalog(await read('/v1/rag/generative-model'));if(!model.available)throw new Error('本地生成模型尚不可用，请先完成模型准备；不会回退摘录');if(seq===ragSequence)ragGenerator.value=model;}catch(e){if(seq===ragSequence&&!active.signal.aborted)ragError.value=String(e);}finally{if(seq===ragSequence){ragBusy.value=false;ragController=null;}}
}
watch(()=>JSON.stringify(route.query),clearRag);
function removeRag(){const config=configObject(form.config);delete config.synthetic_rag;form.config=JSON.stringify(config,null,2);ragChecked.value=null;changed();}
async function bindRag(){
 if(!ragSelected.value||!catalogToken.value.trim()||ragBusy.value)return;
 const choice=JSON.stringify([ragSelected.value,ragProvider.value,ragMode.value,ragRerank.value,ragAnswer.value,ragGenerator.value?.manifest_digest,ragEvaluation.value,ragEvaluator.value?.manifest_digest]);
 const id=ragSelected.value,seq=ragSequence,active=new AbortController();ragController=active;ragBusy.value=true;ragChecked.value=null;ragError.value='';
 try{const response=await fetch('/v1/rag/documents/'+encodeURIComponent(id),{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!response.ok)throw new Error('RAG HTTP '+response.status+'：索引未获当前授权');const item=ragDocument(await response.json());if(seq!==ragSequence||choice!==JSON.stringify([ragSelected.value,ragProvider.value,ragMode.value,ragRerank.value,ragAnswer.value,ragGenerator.value?.manifest_digest,ragEvaluation.value,ragEvaluator.value?.manifest_digest]))return;const original=ragDocuments.value.find(v=>v.document_id===id);if(!original||original.sha256!==item.sha256)throw new Error('索引已变化，请重新读取目录');const pretrained=ragProvider.value==='pretrained';if(pretrained&&ragMode.value==='keyword')throw new Error('预训练模型须显式选择向量或混合检索');const indexDigest=pretrained?item.neural_index_digest:item.vector_index_digest,originalDigest=pretrained?original.neural_index_digest:original.vector_index_digest;if(ragMode.value!=='keyword'&&(!indexDigest||indexDigest!==originalDigest))throw new Error('固定向量索引未获核验，请返回知识库显式建索引或重新读取');if(pretrained&&(!item.embedding_manifest_digest||!item.reranker_manifest_digest||item.embedding_manifest_digest!==original.embedding_manifest_digest||item.reranker_manifest_digest!==original.reranker_manifest_digest))throw new Error('预训练模型摘要已变化，请重新读取');let generation:{model_digest:string;evaluation?:RagEvaluationBinding}|undefined;if(ragAnswer.value==='generative'){if(!pretrained||ragMode.value!=='hybrid'||!ragRerank.value||!ragGenerator.value?.available)throw new Error('请显式读取本地生成模型，并选择预训练混合检索与神经重排');const response=await fetch('/v1/rag/generative-model',{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!response.ok)throw new Error('生成模型授权核验失败');const current=parseRagGenerativeCatalog(await response.json());if(!current.available||current.manifest_digest!==ragGenerator.value.manifest_digest)throw new Error('生成模型已变化，请重新读取');generation={model_digest:current.manifest_digest};if(ragEvaluation.value==='faithfulness'){if(!ragEvaluator.value?.available)throw new Error('请显式读取本地事实评测模型与政策');const r=await fetch('/v1/rag/evaluation-model',{signal:active.signal,cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+catalogToken.value.trim()}});if(!r.ok)throw new Error('事实评测模型授权核验失败');const evaluator=parseRagEvaluationCatalog(await r.json());if(!evaluator.available||evaluator.manifest_digest!==ragEvaluator.value.manifest_digest||evaluator.policy.policy_digest!==ragEvaluator.value.policy.policy_digest)throw new Error('事实评测模型或政策已变化，请重新核验');generation.evaluation={model_digest:evaluator.manifest_digest,policy_version:'cited-claims-nli-v1'};}}if(seq!==ragSequence||choice!==JSON.stringify([ragSelected.value,ragProvider.value,ragMode.value,ragRerank.value,ragAnswer.value,ragGenerator.value?.manifest_digest,ragEvaluation.value,ragEvaluator.value?.manifest_digest]))return;const config=applyRag(configObject(form.config),{document_id:id,version:'1',sha256:item.sha256,top_k:ragIncoming.value?.top_k??3,...(generation?{generation}:{}),...(ragMode.value==='keyword'?{}:{search:{mode:ragMode.value,vector_index_digest:indexDigest!,rerank:ragRerank.value,...(pretrained?{neural:{embedding_digest:item.embedding_manifest_digest!,reranker_digest:item.reranker_manifest_digest!}}:{})}})});form.config=JSON.stringify(config,null,2);form.tools=[];form.skills=[];form.harness='mock';originalCapabilities=capabilityFields();ragChecked.value=item;changed();message.value='已在表单绑定固定RAG索引并显式关闭工具/Skill；请保存草稿。';}
 catch(e){if(seq===ragSequence&&!active.signal.aborted)ragError.value=String(e);}finally{if(seq===ragSequence){ragBusy.value=false;ragController=null;}}
}
const versions=ref<AgentVersion[]>([]),catalog=ref<CapabilityCatalog|null>(null),catalogError=ref(''),catalogToken=ref(''),catalogQuery=ref(''),catalogBusy=ref(false),savedKey=ref('');
const skillCatalog=ref<SkillCatalog|null>(null),skillError=ref(''),skillBusy=ref(false);let skillController:AbortController|null=null,skillSequence=0;
function clearSkills(){skillSequence++;skillController?.abort();skillController=null;skillCatalog.value=null;skillError.value='';skillBusy.value=false;}
const capabilityGroups=computed(()=>{const map=new Map<string,CapabilityCatalog['tools']>();for(const tool of catalog.value?.tools??[]){const name=tool.system||'工具引用';map.set(name,[...(map.get(name)??[]),tool]);}return [...map].map(([system,tools])=>({system,tools}));});
const key=()=>JSON.stringify([form.agent_id.trim(),form.version.trim()]);
const entryScope=()=>JSON.stringify([op.user,op.tenant,op.role]);
const savedEntryScope=ref('');
const savedToolTarget=computed(()=>versions.value.find(row=>row.agent_id===form.agent_id&&row.version===form.version)??null);
const savedDraftRoute=computed(()=>loaded.value&&!busy.value&&!dirty.value&&!uncertain.value&&savedKey.value===key()&&savedEntryScope.value===entryScope()?draftRoute('/manage/draft-debug',{agent_id:form.agent_id.trim(),version:form.version.trim()}):null);
let originalCapabilities:CapabilityFields={tools:[],skills:[],redlines:[]};
const capabilityFields=():CapabilityFields=>({tools:[...form.tools],skills:JSON.parse(JSON.stringify(form.skills)),redlines:stringList(form.redlines)});
const declaredToolMode=computed(()=>{try{return toolSelectionMode(mergeCapabilityEdits(configObject(form.config),originalCapabilities,capabilityFields()));}catch{return 'invalid';}});
type PendingToolConfirm={mode:ToolSelectionMode;tools:string[];revision:number;next:'save'|'catalog'|'skills'|'resources'};
const explicitMode=ref<ToolSelectionMode|null>(null);
const pendingToolConfirm=ref<PendingToolConfirm|null>(null);
const savedToolState=ref<(ToolSelectionState&{revision:number})|null>(null);
const toolModeLabels:Record<string,string>={none:'不使用业务工具（显式空列表）',default:'继承 Runtime 默认业务工具（兼容旧配置）',selected:'显式选择具体工具（selected）',invalid:'配置无效'};
function modeLabel(mode:string){return toolModeLabels[mode]??mode;}
const canonical=(value:unknown):string=>JSON.stringify(value,(key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?Object.fromEntries(Object.entries(item as Record<string,unknown>).sort()):item);
async function confirmToolSave(){
 const request=pendingToolConfirm.value;
 if(!request||busy.value||!workIdentityCurrent())return;
 if(request.mode!==(explicitMode.value??declaredToolMode.value)||JSON.stringify(request.tools)!==JSON.stringify(form.tools)){pendingToolConfirm.value=null;error.value='三态或工具清单在确认前已变化；未保存。请重新核对后再次保存。';return;}
 if(await save(request.next)){if(request.next==='catalog')await loadCatalog();else if(request.next==='skills')await loadSkills();else if(request.next==='resources')await loadResources();}
}
function cancelToolSave(){if(!pendingToolConfirm.value)return;pendingToolConfirm.value=null;message.value='已取消本次保存确认；未发出保存请求。';}
/** The card value is the user's explicit choice; it never silently becomes selected from a non-empty list. */
const uiToolMode=computed<ToolSelectionMode|'invalid'>(()=>explicitMode.value??declaredToolMode.value);
const toolModeConflict=computed(()=>uiToolMode.value!=='selected'&&form.tools.length>0);
function changeToolMode(event:Event){
 const mode=(event.target as HTMLSelectElement).value;
 if((mode!=='none'&&mode!=='default'&&mode!=='selected')||configurationBusy.value||uncertain.value||!workIdentityCurrent())return;
 try{
  if(mode==='selected'){
   explicitMode.value='selected';pendingToolConfirm.value=null;savedToolState.value=null;clearCatalog();error.value='';
   message.value=form.tools.length?'已显式选择 selected；保存前会显示三态与工具清单确认。':'已显式选择 selected：请至少勾选一个具体工具后才能保存；空列表不会自动改为 none 或 inherit。';
   changed();return;
  }
  const cfg=mergeCapabilityEdits(configObject(form.config),originalCapabilities,capabilityFields());form.config=JSON.stringify(setToolSelection(cfg,mode),null,2);form.tools=[];originalCapabilities={...originalCapabilities,tools:[]};explicitMode.value=mode;pendingToolConfirm.value=null;savedToolState.value=null;clearCatalog();changed();error.value='';
 }catch(e){error.value=String(e);}
}
function toggleSelectedTool(name:string,checked:boolean){
 if(configurationBusy.value||uncertain.value||!workIdentityCurrent())return;
 form.tools=checked?(form.tools.includes(name)?form.tools:[...form.tools,name]):form.tools.filter(tool=>tool!==name);
 explicitMode.value='selected';pendingToolConfirm.value=null;changed();
}
const effectiveLimit=computed(()=>{try{return capabilityLimit(configObject(form.config));}catch{return null;}});
let catalogController:AbortController|null=null, catalogSequence=0;
function clearCatalog(){clearSkills();clearResources();clearRag();kbMatches.value=null;kbMatchError.value='';kbPreflight.value='';catalogSequence++;catalogController?.abort();catalogController=null;catalog.value=null;catalogError.value='';catalogBusy.value=false;selectedCatalog.value=null;selectedCatalogBusy.value=false;}
watch(()=>[form.agent_id,form.version,op.user,op.tenant,op.role],()=>{clearCatalog();catalogToken.value='';});
watch(catalogQuery,clearCatalog);
watch(catalogToken,clearCatalog);
watch(()=>JSON.stringify(form.tools),clearSkills);
function syncAdvancedConfig(){
 clearCatalog();syncRagMode();
 try{const signature=executionSignature(configObject(form.config));if(signature!==lastExecutionSignature){constraintsEpoch.value++;lastExecutionSignature=signature;}mounts.value=readResourceMounts(configObject(form.config));originalMounts=mounts.value.map(v=>({...v}));const value=readCapabilityFields(configObject(form.config));form.tools=value.tools;form.skills=value.skills as typeof form.skills;form.redlines=value.redlines.join('\n');originalCapabilities=capabilityFields();Object.assign(options,builderOptions(configObject(form.config)));originalOptions={...options};error.value='';
 }catch(e){error.value='高级配置未获同步，保存前请修正：'+String(e);}changed();
}
async function loadCatalog(){
 clearCatalog();
 if(!catalogToken.value.trim()||!catalogQuery.value.trim()){catalogError.value='请填写当前用户令牌和能力搜索词。令牌只保存在当前页面内存。';return;}
 if(savedKey.value!==key()){catalogError.value='此Agent版本尚无本页已确认的草稿；请先显式保存底稿，再读取目录。';return;}
 const scope={agent_id:form.agent_id.trim(),version:form.version.trim(),tenant_id:op.tenant,subject:'human:'+op.user,query:catalogQuery.value.trim()};
 const sequence=catalogSequence,active=new AbortController();catalogController=active;catalogBusy.value=true;
 try{const params=new URLSearchParams({query:scope.query,limit:'20'});const response=await fetch(`/console/agents/${encodeURIComponent(scope.agent_id)}/versions/${encodeURIComponent(scope.version)}/capability-catalog?${params}`,{method:'GET',signal:active.signal,cache:'no-store',redirect:'error',headers:{'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,'X-AI-User-Token':catalogToken.value.trim()}});if(!response.ok)throw new Error(`HTTP ${response.status}：目录未取得可信读取结果，请核对身份、归属与来源。`);const value=parseCapabilityCatalog(await response.json(),scope);if(sequence===catalogSequence)catalog.value=value;
 }catch(e){if(sequence===catalogSequence&&!active.signal.aborted)catalogError.value=String(e)+' 未推断为空目录，也未自动重试。';}
 finally{if(sequence===catalogSequence){catalogBusy.value=false;catalogController=null;}}
}
async function loadSkills(){
 clearSkills();
 if(!catalogToken.value.trim()){skillError.value='请填写当前用户令牌；令牌仅当前页面内存。';return;}
 if(savedKey.value!==key()||dirty.value){skillError.value='工具与草稿修改尚未保存，请先显式保存底稿，再读取可选Skill。';return;}
 const scope={agent_id:form.agent_id.trim(),version:form.version.trim(),tenant_id:op.tenant,subject:'human:'+op.user};const sequence=skillSequence,active=new AbortController();skillController=active;skillBusy.value=true;
 try{const snapshot=await consoleRequest<{agent_id:string;version:string;config_digest:string}>(op,`/agents/${encodeURIComponent(scope.agent_id)}/versions/${encodeURIComponent(scope.version)}/debug-readiness`,'GET',undefined,active.signal);if(snapshot.agent_id!==scope.agent_id||snapshot.version!==scope.version||!/^[a-f0-9]{64}$/.test(snapshot.config_digest))throw new Error('保存版本摘要不可核验');const response=await fetch(`/console/agents/${encodeURIComponent(scope.agent_id)}/versions/${encodeURIComponent(scope.version)}/skill-catalog?limit=20`,{method:'GET',signal:active.signal,cache:'no-store',redirect:'error',headers:{'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,'X-AI-User-Token':catalogToken.value.trim()}});if(!response.ok)throw new Error(`HTTP ${response.status}：Skill目录未取得可信结果`);const value=parseSkillCatalog(await response.json(),scope,snapshot.config_digest);if(sequence===skillSequence)skillCatalog.value=value;
 }catch(e){if(sequence===skillSequence&&!active.signal.aborted)skillError.value=String(e)+'；不推断为空目录，不自动重试。';}
 finally{if(sequence===skillSequence){skillBusy.value=false;skillController=null;}}
}
/** C2（C-CAP-05）：selected 可选工具集目录化——从统一能力目录拉取；目录不可达时显式降级为首版白名单fallback并标注原因。 */
const selectedCatalog=ref<SelectableToolsRead|null>(null),selectedCatalogBusy=ref(false);
const selectedChoice=computed(()=>selectedToolsChoice(selectedCatalog.value));
/** D8（R-KB-08/09）：知识库挂载契约匹配展示——✅/❌原因全部由服务端契约/预检同源产生；修复跳转为前端路由映射。 */
const kbMatches=ref<KbMatchItem[]|null>(null),kbMatchBusy=ref(false),kbMatchError=ref(''),kbPreflight=ref(''),kbPreflightBusy=ref(false);
const KB_FIXABLE_CODES=['KB_UNAUTHORIZED','KB_INDEX_NOT_READY','KB_FINGERPRINT_DRIFT'];
async function loadKbMatches(){
 if(kbMatchBusy.value||configurationBusy.value||uncertain.value)return;
 if(!catalogToken.value.trim()){kbMatchError.value='请先填写目录用户访问令牌；未读取知识库挂载契约。';return;}
 if(!form.agent_id.trim()||!form.version.trim()){kbMatchError.value='匹配须绑定Agent标识与版本；请先填写并保存底稿。';return;}
 kbMatchBusy.value=true;kbMatches.value=null;kbMatchError.value='';
 const read=await fetchKbMatchItems({token:catalogToken.value.trim()},form.agent_id,form.version);
 kbMatchBusy.value=false;
 if(read.kind!=='ok'){kbMatchError.value=read.message;return;}
 kbMatches.value=read.value;
}
function applyKbMount(item:KbMatchItem){
 if(!item.mountable||!item.contract||configurationBusy.value||uncertain.value)return;
 const config=configObject(form.config);
 config.synthetic_rag_kb={kb_id:item.contract.kb_id,version:item.contract.version,index_digest:item.contract.version_fingerprint,top_k:item.contract.top_k};
 form.config=JSON.stringify(config,null,2);changed();
 message.value='已按契约绑定KB挂载引用（kb@version+索引指纹）；保存时由服务端预检强制校验引用/权限/预算/漂移，前端不可绕过。';
}
async function runKbPreflight(){
 if(kbPreflightBusy.value)return;
 let config:Record<string,unknown>;try{config=configObject(form.config);}catch(e){kbMatchError.value=String(e);return;}
 if(!config.synthetic_rag_kb||typeof config.synthetic_rag_kb!=='object'){kbMatchError.value='当前配置无 synthetic_rag_kb 挂载引用，无预检对象。';return;}
 kbPreflightBusy.value=true;kbMatchError.value='';kbPreflight.value='';
 const read=await preflightKbMount(config,{token:catalogToken.value.trim()});
 kbPreflightBusy.value=false;
 if(read.kind!=='ok'){kbPreflight.value='';kbMatchError.value=read.message+'（预检拒绝含稳定code与数值摘要；保存路径同样强制，不可绕过）';return;}
 kbPreflight.value='预检通过：指纹 '+read.value.contract.version_fingerprint.slice(0,12)+'… · 成本预估 '+read.value.contract.context_cost_estimate_tokens+' token（'+read.value.contract.cost_basis+'）';
}
async function loadSelectedCatalog(){
 if(selectedCatalogBusy.value||configurationBusy.value||uncertain.value)return;
 if(!catalogToken.value.trim()){catalogError.value='请先填写目录用户访问令牌；未读取可选工具集。';return;}
 if(savedKey.value!==key()||dirty.value){catalogError.value='请先显式保存底稿，再从能力目录读取可选工具集。';return;}
 selectedCatalogBusy.value=true;selectedCatalog.value=null;catalogError.value='';
 const scopeUser=op.user,scopeTenant=op.tenant;
 try{const read=await fetchSelectableCatalogTools({user:scopeUser,role:op.role,tenant:scopeTenant},catalogToken.value.trim());
  if(scopeUser!==op.user||scopeTenant!==op.tenant)return;
  selectedCatalog.value=read;
 }finally{selectedCatalogBusy.value=false;}
}
async function loadResources(){
 clearResources();
 if(!catalogToken.value.trim()){resourceError.value='请填写当前用户令牌；未发起资源查询。';return;}
 if(savedKey.value!==key()||dirty.value){resourceError.value='请先显式保存底稿，再读取资源版本。';return;}
 const scope={agent_id:form.agent_id.trim(),agent_version:form.version.trim(),tenant_id:op.tenant,subject:'human:'+op.user};const sequence=resourceSequence,active=new AbortController();resourceController=active;resourceBusy.value=true;
 try{const snapshot=await consoleRequest<{agent_id:string;version:string;config_digest:string}>(op,`/agents/${encodeURIComponent(scope.agent_id)}/versions/${encodeURIComponent(scope.agent_version)}/debug-readiness`,'GET',undefined,active.signal);if(snapshot.agent_id!==scope.agent_id||snapshot.version!==scope.agent_version||!/^[a-f0-9]{64}$/.test(snapshot.config_digest))throw new Error('保存版本摘要不可核验');const response=await fetch(`/console/agents/${encodeURIComponent(scope.agent_id)}/versions/${encodeURIComponent(scope.agent_version)}/resource-catalog?limit=20`,{signal:active.signal,cache:'no-store',redirect:'error',headers:{'X-Console-User':op.user,'X-Console-Role':op.role,'X-Console-Tenant':op.tenant,'X-AI-User-Token':catalogToken.value.trim()}});if(!response.ok)throw new Error(`HTTP ${response.status}：资源目录未取得可信读取结果`);const value=parseResourceCatalog(await response.json(),scope,snapshot.config_digest);if(sequence===resourceSequence)resourceCatalog.value=value;
 }catch(e){if(sequence===resourceSequence&&!active.signal.aborted)resourceError.value=String(e)+'；未推断为空目录，未自动重试。';}
 finally{if(sequence===resourceSequence){resourceBusy.value=false;resourceController=null;}}
}
async function saveForResources(){if(!catalogToken.value.trim()){resourceError.value='请先填写当前用户令牌；未保存底稿。';return;}if(await save('resources'))await loadResources();}
function toggleResource(item:ResourceMount,checked:boolean){mounts.value=checked?[...mounts.value,{kind:item.kind,resource_id:item.resource_id,version:item.version,sha256:item.sha256}]:mounts.value.filter(v=>resourceKey(v)!==resourceKey(item));changed();}
async function saveForSkills(){if(!catalogToken.value.trim()){skillError.value='请先填写用户令牌；未保存任何底稿。';return;}if(await save('skills'))await loadSkills();}
async function saveForCatalog(){if(!catalogToken.value.trim()||!catalogQuery.value.trim()){catalogError.value='先填写当前用户令牌与能力搜索词；未保存任何底稿。';return;}if(await save('catalog'))await loadCatalog();}
function removeTool(name:string){form.tools=form.tools.filter(t=>t!==name);changed();}
const models=computed(()=>[...new Set(['default-chat',form.model_alias,...versions.value.map(r=>r.model_alias)])]);
const modelPickerConfig=computed(()=>{try{return JSON.stringify(mergeResourceMounts(applyBuilderOptions(mergeCapabilityEdits(configObject(form.config),originalCapabilities,capabilityFields()),originalOptions,options),originalMounts,mounts.value));}catch{return form.config;}});
function applyModelProfile(value:{model_alias:string;harness:string;config:Record<string,unknown>}){if(configurationBusy.value||uncertain.value||!loaded.value)return;form.model_alias=value.model_alias;form.harness=value.harness;form.config=JSON.stringify(value.config,null,2);syncAdvancedConfig();message.value='已采用已核模板供本次编辑，尚未保存或执行。';}
function modelAuthorizationLost(){clearCatalog();catalogToken.value='';Object.assign(op,savedOperator());Object.assign(form,emptyForm());versions.value=[];loaded.value=false;dirty.value=false;uncertain.value=false;pendingSave=null;saveRecovery.value=null;unknownSaveTarget.value=null;reconciledDraft.value=null;editRevision=undefined;editRevisionKey='';savedKey.value='';savedEntryScope.value='';Object.assign(options,builderOptions({}));mounts.value=[];originalMounts=[];originalCapabilities={tools:[],skills:[],redlines:[]};originalOptions=builderOptions({});originalMetadata=metadataOf();metadataNew=true;saveMetadata.value=true;step.value=1;localModelBusy.value=false;explicitMode.value=null;pendingToolConfirm.value=null;savedToolState.value=null;error.value='模型目录身份或授权已变化，旧配置与令牌已清空，请重新读取配置。';}
function workIdentityCurrent(){const actual=savedOperator();if(JSON.stringify([actual.tenant,actual.user,actual.role])!==JSON.stringify([op.tenant,op.user,op.role])){modelAuthorizationLost();return false;}return true;}
const steps=['基础信息','人设与模型','能力配置','发布范围'];
const count=computed(()=>form.tools.length+form.skills.length);
const preview=computed(()=>({name:form.name||'未命名 Agent',department:form.department||'未设置部门',model:form.model_alias,tools:form.tools.length,skills:form.skills.length}));
let baseline='';
const snapshot=()=>JSON.stringify({form,options,mounts:mounts.value,saveMetadata:saveMetadata.value});
function changed(){pendingToolConfirm.value=null;savedToolState.value=null;dirty.value=snapshot()!==baseline;message.value='';}
function validate(index:number){
 if(index===2&&!modelPinsValid.value)throw new Error('请修正模型版本锁定中的无效输入，未保存旧配置。');
 if(index===2&&!constraintsValid.value)throw new Error('请修正执行约束中的无效输入，未保存旧配置。');
 if(index===1&&(!form.agent_id.trim()||!form.version.trim()||!form.name.trim()||!form.department.trim()||!form.owner.trim()))throw new Error('请填写 Agent ID、版本、名称、部门与 Owner。');
 if(index===2&&(!form.system_prompt.trim()||!form.model_alias.trim()))throw new Error('请填写系统提示词并选择模型别名。');
 if(index===3){toolSelectionMode(mergeCapabilityEdits(configObject(form.config),originalCapabilities,capabilityFields()));if(toolModeConflict.value)throw new Error('已勾选具体工具，但工具使用方式不是 selected；请显式选择“显式选择具体工具”，或清空工具引用；不会自动推断。');if(explicitMode.value==='selected'&&!form.tools.length)throw new Error('已显式选择 selected，请至少勾选一个具体工具；未自动保存为 none 或 inherit。');applyBuilderMetadata(configObject(form.config),originalMetadata,metadataOf(),saveMetadata.value,metadataNew);governedMode(configObject(form.config));validateToolQualityConfig({...configObject(form.config),tools:form.tools,skills:form.skills,resource_mounts:mounts.value});readResourceMounts({resource_mounts:mounts.value});const config=configObject(form.config);applyBuilderOptions(config,originalOptions,options);readCapabilityFields(config);const limit=capabilityLimit(config);const edits=JSON.stringify(originalCapabilities)!==JSON.stringify(capabilityFields());if(edits&&count.value>limit)throw new Error(`核心能力预装不得超过 ${limit} 项（保留现有更小上限）。`);}
}
const configurationBusy=computed(()=>busy.value||localModelBusy.value||governedBusy.value||ragBusy.value||catalogBusy.value||skillBusy.value||resourceBusy.value);
function go(index:number){
 if(!workIdentityCurrent())return;error.value='';
 if(configurationBusy.value){error.value='能力核验或挂载尚未完成，请等待后再切换步骤或保存。';return;}
 // Viewing an unchanged server draft does not add missing presentation metadata.
 // Saving or editing still uses the complete original validation below/in save().
 const inspectSaved=!!savedDraftRoute.value&&savingAllowed.value
  &&typeof editRevision==='number'&&Number.isInteger(editRevision)&&editRevision>=1
  &&editRevisionKey===JSON.stringify([entryScope(),key()])
  &&versions.value.some(row=>row.agent_id===form.agent_id.trim()
   &&row.version===form.version.trim()&&row.status==='draft'&&row.revision===editRevision);
 try{if(index>step.value&&!inspectSaved)for(let i=1;i<index;i++)validate(i);step.value=index;}
 catch(e){error.value=String(e);}
}
function toggleSkill(s:{name:string;version:string},checked:boolean){form.skills=checked?[...form.skills,{name:s.name,version:s.version}]:form.skills.filter(v=>v.name!==s.name||v.version!==s.version);changed();}
const controller=new AbortController();
async function load(){
 Object.assign(op,savedOperator());const readingScope=entryScope(),readingTarget=JSON.stringify([route.query.agent,route.query.version]);
 pendingSave=null;saveRecovery.value=null;
 busy.value=true;loaded.value=false;loadFailure.value=null;error.value='';message.value='';versions.value=[];editRevision=undefined;editRevisionKey='';savedKey.value='';savedEntryScope.value='';clearCatalog();catalogToken.value='';
 metadataNew=true;saveMetadata.value=true;localModelBusy.value=false;Object.assign(form,emptyForm());Object.assign(options,builderOptions({}));mounts.value=[];originalMounts=[];originalCapabilities={tools:[],skills:[],redlines:[]};originalOptions=builderOptions({});step.value=1;promptTemplate.value='custom';outputKind.value='structured';constraintsValid.value=true;modelPinsValid.value=true;dirty.value=false;uncertain.value=false;unknownSaveTarget.value=null;reconciledDraft.value=null;explicitMode.value=null;pendingToolConfirm.value=null;savedToolState.value=null;baseline=snapshot();
 try{
  const rawRows=await consoleRequest<unknown>(op,'/agents','GET',undefined,AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]));if(readingScope!==entryScope()||readingTarget!==JSON.stringify([route.query.agent,route.query.version])||!workIdentityCurrent())return;versions.value=parseAgentRows(rawRows);
  const agent=typeof route.query.agent==='string'?route.query.agent:'';
  const version=typeof route.query.version==='string'?route.query.version:'';
  if(agent){const source=versions.value.find(r=>r.agent_id===agent&&r.version===version);if(!source)throw new AgentConfigurationError('source-missing');for(const key of ['tools','skills','redlines'] as const){const value=source.config[key];if(value===undefined)continue;if(key==='tools'&&(!Array.isArray(value)||value.some(v=>typeof v!=='string')))throw new AgentConfigurationError('tools-shape');if(key==='skills'&&(!Array.isArray(value)||value.some(v=>!v||typeof v!=='object'||typeof v.name!=='string'||typeof v.version!=='string')))throw new AgentConfigurationError('skills-shape');if(key==='redlines'&&(!value||typeof value!=='object'||Array.isArray(value)))throw new AgentConfigurationError('redlines-shape');}
   metadataNew=false;const meta=presentation(source);const ui=source.config.release_scope as Record<string,unknown>|undefined;
   Object.assign(form,{agent_id:source.agent_id,version:source.status==='draft'?source.version:'',system_prompt:source.system_prompt,model_alias:source.model_alias,harness:source.harness??'',config:JSON.stringify(source.config,null,2),name:meta.name??'',icon:meta.icon??'',department:meta.department??'',owner:meta.owner??op.user,tools:Array.isArray(source.config.tools)?[...source.config.tools]:[],skills:Array.isArray(source.config.skills)?JSON.parse(JSON.stringify(source.config.skills)):[],redlines:((source.config.redlines as {deny_tools?:string[]})?.deny_tools??[]).join('\n'),groups:Array.isArray(ui?.groups)?ui.groups.join('\n'):'',roles:Array.isArray(ui?.roles)?ui.roles.join('\n'):'',allowlist:Array.isArray(ui?.allowlist)?ui.allowlist.join('\n'):''});
   if(source.status==='draft'){editRevision=source.revision;editRevisionKey=JSON.stringify([entryScope(),key()]);savedKey.value=key();savedEntryScope.value=entryScope();}
   if(source.status!=='draft')message.value='已复制发布快照，请填写新版本。原发布版本不会修改。';
  }
  originalMetadata=metadataOf();syncRagMode();mounts.value=readResourceMounts(configObject(form.config));originalMounts=mounts.value.map(v=>({...v}));Object.assign(options,builderOptions(configObject(form.config)));originalOptions={...options};originalCapabilities=capabilityFields();loaded.value=true;lastExecutionSignature=executionSignature(configObject(form.config));constraintsEpoch.value++;modelPinsEpoch.value++;baseline=snapshot();dirty.value=false;
 }catch(e){if(!controller.signal.aborted){loadFailure.value=agentReadFailure(e);error.value=loadFailure.value.detail;}}
 finally{busy.value=false;}
}
async function save(next:PendingToolConfirm['next']='save'):Promise<boolean>{
 if(!workIdentityCurrent())return false;
 if(configurationBusy.value||!savingAllowed.value||uncertain.value||!loaded.value)return false;
 error.value='';message.value='';try{for(let i=1;i<=3;i++)validate(i);}catch(e){error.value=String(e);return false;}
 if(explicitMode.value!==null&&!pendingToolConfirm.value){
  pendingToolConfirm.value={mode:explicitMode.value,tools:[...form.tools],revision:editRevision??0,next};
  message.value='已显式修改工具三态：请在“保存前确认工具三态”卡核对后再确认保存；尚未发出保存请求。';
  return false;
 }
 pendingToolConfirm.value=null;
 const config=configObject(form.config);
 const merged=mergeResourceMounts(applyBuilderOptions(mergeCapabilityEdits(config,originalCapabilities,capabilityFields()),originalOptions,options),originalMounts,mounts.value);
 const payload={expected_revision:editRevisionKey===JSON.stringify([entryScope(),key()])?editRevision:0,agent_id:form.agent_id.trim(),version:form.version.trim(),system_prompt:form.system_prompt,model_alias:form.model_alias,harness:form.harness||null,config:applyBuilderMetadata(merged,originalMetadata,metadataOf(),saveMetadata.value,metadataNew)};
 if((mounts.value.length||merged.synthetic_rag||merged.synthetic_rag_kb)&&!catalogToken.value.trim()){error.value='保存资源挂载或KB挂载需要当前用户令牌；未发送保存请求。';return false;}
 const savingScope=entryScope();
 const context={intent:freezeDraftSaveIntent(op,payload),ui:snapshot(),configText:form.config,capabilities:JSON.parse(JSON.stringify(capabilityFields())) as CapabilityFields,options:{...options},mounts:mounts.value.map(v=>({...v}))};
 busy.value=true;const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(45000)]);
 try{const saved=mounts.value.length||merged.synthetic_rag||merged.synthetic_rag_kb?await saveMountedDraft<AgentVersion>(op,payload,catalogToken.value,signal):await consoleRequest<AgentVersion>(op,'/agents','POST',payload,signal);if(savingScope!==entryScope()||!workIdentityCurrent())return false;const observed=parseAgentRows([saved])[0]!,verified=reconcileDraftSave(context.intent,op,[saved]);if(verified.status!=='matched')throw new Error('保存回执与原草稿内容或版本基线不一致，请只读核对。');if(canonical(observed.config)!==canonical(payload.config))throw new Error('服务端保存回读与本次提交三态/配置不一致，请只读核对；未采用回执覆盖页面。');versions.value=[observed,...versions.value.filter(row=>row.agent_id!==observed.agent_id||row.version!==observed.version)];editRevision=verified.revision;editRevisionKey=JSON.stringify([entryScope(),key()]);originalMounts=mounts.value.map(v=>({...v}));savedKey.value=key();savedEntryScope.value=entryScope();clearCatalog();form.config=JSON.stringify(observed.config,null,2);savedToolState.value={...readToolSelection(observed.config),revision:verified.revision};explicitMode.value=null;pendingToolConfirm.value=null;originalCapabilities=capabilityFields();originalOptions={...options};originalMetadata=metadataOf();metadataNew=false;baseline=snapshot();dirty.value=false;message.value=next==='catalog'?'底稿已保存，未发布；接下来只读查询授权能力目录。':next==='skills'?'底稿已保存，未发布；接下来只读查询可选Skill。':next==='resources'?'底稿已保存，未发布；接下来只读查询授权资源版本。':'草稿已保存；未发布，发布范围尚未应用。';return true;}
 catch(e){if(savingScope!==entryScope()||!workIdentityCurrent())return false;if(e instanceof ConsoleRequestError&&e.status===409){error.value='草稿版本冲突，未覆盖服务端。当前编辑已保留；请复制需要的修改，再点击“放弃改动并重新读取”核对最新版本。';return false;}if(e instanceof ConsoleRequestError&&e.status===422){error.value=String(e)+' 本次配置未保存，请修正后重新显式保存。';return false;}pendingSave=context;saveRecovery.value=null;uncertain.value=true;reconciledDraft.value=null;unknownSaveTarget.value={agent:payload.agent_id,version:payload.version};error.value=String(e)+' 请先读取服务端草稿核对；未自动重试。';return false;}
 finally{busy.value=false;}
}
async function reconcile(){
 if(busy.value||!workIdentityCurrent()||!pendingSave)return;
 busy.value=true;error.value='';reconciledDraft.value=null;saveRecovery.value=null;
 try{
  const context=pendingSave,rows=await consoleRequest<unknown>(op,'/agents','GET',undefined,controller.signal);
  if(!workIdentityCurrent()||pendingSave!==context)return;
  const result=reconcileDraftSave(context.intent,op,rows);saveRecovery.value=result;
  message.value=result.status==='matched'?'当前授权草稿与原保存内容一致。请显式确认后继续编辑；这不证明原请求历史只执行一次。':result.reason+'；继续保持写入锁，未自动重试。';
 }catch(e){if(workIdentityCurrent())error.value=String(e)+'；读取未获确认，继续保留编辑及写入锁。';}finally{busy.value=false;}
}
async function confirmSaveRecovery(){
 if(busy.value||!workIdentityCurrent()||!pendingSave||saveRecovery.value?.status!=='matched')return;
 busy.value=true;error.value='';
 try{
  const context=pendingSave,rows=await consoleRequest<unknown>(op,'/agents','GET',undefined,controller.signal);
  if(!workIdentityCurrent()||pendingSave!==context)return;
  const result=reconcileDraftSave(context.intent,op,rows);saveRecovery.value=result;
  if(result.status!=='matched'){message.value=result.reason+'；继续保持写入锁。';return;}
  const recoveredKey=JSON.stringify([result.snapshot.agent_id,result.snapshot.version]);
  versions.value=parseAgentRows(rows);
  editRevision=result.revision;editRevisionKey=JSON.stringify([entryScope(),recoveredKey]);savedKey.value=recoveredKey;savedEntryScope.value=entryScope();
  const savedUi=JSON.parse(context.ui);savedUi.form.config=JSON.stringify(result.snapshot.config,null,2);
  if(form.config===context.configText)form.config=savedUi.form.config;
  originalCapabilities=context.capabilities;originalOptions=context.options;originalMounts=context.mounts;originalMetadata=metadataOf(savedUi.form);metadataNew=false;
  baseline=JSON.stringify(savedUi);clearCatalog();dirty.value=snapshot()!==baseline;
  uncertain.value=false;unknownSaveTarget.value=null;pendingSave=null;saveRecovery.value=null;explicitMode.value=null;pendingToolConfirm.value=null;savedToolState.value=null;
  message.value=dirty.value?'已采用核对后的草稿版本基线；后续编辑仍未保存，原请求未重发。':'已采用核对后的草稿版本基线，可以继续编辑；原请求未重发。';
 }catch(e){if(workIdentityCurrent()){saveRecovery.value=null;error.value=String(e)+'；确认前读取失败，继续保留写入锁。';}}finally{busy.value=false;}
}
async function reloadSaved(){if(busy.value||uncertain.value)return;if(dirty.value&&!window.confirm('放弃未保存改动，并重新读取当前服务端草稿？'))return;await load();}
const routeTarget=()=>JSON.stringify([route.query.agent,route.query.version]);
watch(routeTarget,()=>{void load();});
onBeforeRouteUpdate(to=>{if(JSON.stringify([to.query.agent,to.query.version])===routeTarget())return true;return !busy.value&&(!(dirty.value||uncertain.value)||window.confirm(uncertain.value?'保存结果尚未确认，确定切换版本并稍后核对服务端与审计？':'存在未保存改动，确定放弃并切换Agent版本？'));});
function leave(event:BeforeUnloadEvent){if(dirty.value||uncertain.value){event.preventDefault();event.returnValue='';}}
onBeforeRouteLeave(()=>!busy.value&&(!(dirty.value||uncertain.value)||window.confirm(uncertain.value?'保存结果尚未确认，确定离开并稍后核对服务端与审计？':'存在未保存改动，确定离开？')));
onMounted(()=>{window.addEventListener('storage',workIdentityCurrent);window.addEventListener('focus',workIdentityCurrent);window.addEventListener('beforeunload',leave);void load();});
onBeforeUnmount(()=>{window.removeEventListener('storage',workIdentityCurrent);window.removeEventListener('focus',workIdentityCurrent);controller.abort();clearCatalog();catalogToken.value='';window.removeEventListener('beforeunload',leave);});
</script>
<template>
 <div class="page-heading"><div><h1>零代码搭建</h1><p class="muted">通过四步配置人设与能力，保存版本草稿，再进入调试和发布。</p></div><router-link class="button" to="/manage/agents">返回列表</router-link><router-link class="button" :to="{path:'/manage/builder-assistant',query:form.agent_id&&form.version?{agent:form.agent_id,version:form.version}:undefined}">辅助搭建</router-link><span v-if="dirty" class="badge warning">有未保存改动</span><button v-if="loaded&&dirty&&!uncertain" type="button" :disabled="busy" @click="reloadSaved">放弃改动并重新读取</button></div>
 <details class="identity-settings"><summary>工作身份：{{op.tenant}} / {{op.user}} / {{op.role}}</summary><p>沿用当前管理身份。业务 Owner 字段仅描述业务负责人，不授予管理权限。切换身份请返回 Agent 列表。</p></details>
 <p v-if="!savingAllowed" class="muted">当前管理身份没有配置写入权限。读取仍须通过服务端角色、租户和归属校验；业务 Owner 描述不会授予管理权限。</p>
 <p v-if="busy&&!loaded" role="status">正在读取当前身份可见的搭建配置…</p>
 <section v-if="error" role="alert" class="builder-read-state"><h2>{{loadFailure?.title||'请核对当前配置'}}</h2><p>{{error}}</p><button v-if="!loaded" type="button" :disabled="busy" @click="load">重新读取配置</button></section><p v-if="message" role="status">{{message}}</p><section v-if="uncertain" aria-label="草稿保存只读核对"><p v-if="saveRecovery?.status==='mismatch'">差异字段：{{saveRecovery.fields.join('、')}}。当前编辑保留，未重新保存。</p><button v-if="saveRecovery?.status==='matched'" type="button" :disabled="busy" @click="confirmSaveRecovery">确认采用已核对草稿并继续编辑</button></section><a v-if="reconciledDraft" class="button" :href="reconciledDraftUrl">打开服务端草稿核对</a>
 <div class="builder-layout"><section class="panel builder-form" aria-label="四步 Agent 搭建" :aria-busy="busy"><nav class="builder-steps" aria-label="搭建步骤"><button v-for="(s,i) in steps" :key="s" :aria-current="step===i+1?'step':undefined" :disabled="configurationBusy||!loaded" @click="go(i+1)"><span>{{i+1}}</span>{{s}}</button></nav>
 <form @submit.prevent="step<4?go(step+1):save()" @input="changed" @change="changed"><fieldset :disabled="busy||!loaded||!savingAllowed">
 <template v-if="step===1"><h2>基础信息</h2><div class="form-grid"><label>Agent 名称<input v-model="form.name" required maxlength="80" placeholder="例如：客户服务助理" /></label><label>Agent ID<input v-model="form.agent_id" required maxlength="64" placeholder="唯一标识" /></label><label>版本<input v-model="form.version" required maxlength="32" /></label><label>图标标识<input v-model="form.icon" maxlength="40" placeholder="例如：service" /></label><label>所属部门<input v-model="form.department" required maxlength="80" /></label><label>Owner<input v-model="form.owner" required maxlength="128" /></label></div></template>
 <template v-if="step===2"><h2>人设与模型</h2><div class="form-grid"><label>人设模板<select aria-label="人设模板" v-model="promptTemplate"><option value="custom">自定义</option><option value="service">客户服务助理</option><option value="analyst">经营分析助理</option><option value="assistant">企业工作助理</option></select></label><div><p class="muted">应用模板会替换当前系统提示词，保存前可继续编辑。</p><button type="button" :disabled="promptTemplate==='custom'" @click="applyTemplate">应用所选人设模板</button></div></div><label class="block">系统提示词<textarea v-model="form.system_prompt" required rows="7" placeholder="说明角色、任务、输出要求和边界" /></label><div class="form-grid"><label>模型别名<select v-model="form.model_alias" aria-label="模型别名"><option v-for="model in models" :key="model">{{model}}</option></select></label><label>Harness<input v-model="form.harness" maxlength="32" /></label></div><BuilderModelProfiles :operator="op" :agent-id="form.agent_id" :version="form.version" :current-config="modelPickerConfig" :current-model-alias="form.model_alias" apply-label="用于本次编辑" :blocked="busy||governedBusy||ragBusy||catalogBusy||skillBusy||resourceBusy||uncertain||!loaded||!savingAllowed" @busy-change="localModelBusy=$event" @apply-profile="applyModelProfile" @authorization-lost="modelAuthorizationLost" /><div class="form-grid"><label>输出要求<select aria-label="输出要求" v-model="outputKind"><option value="structured">结构化摘要</option><option value="json">JSON对象</option><option value="text">自然语言</option><option value="none">移除平台输出要求</option></select></label><div><button type="button" @click="applyOutput">写入提示词输出要求</button><p class="muted">作为提示词要求保存，不代表强制JSON Schema验证。</p></div></div><details><summary>上下文与执行预算</summary><div class="form-grid"><label>历史上下文预算（Token）<input v-model="options.history" type="number" min="256" step="256" placeholder="沿用Runtime默认" /></label><label>上下文压缩方式<select aria-label="上下文压缩方式" v-model="options.compaction"><option value="">沿用Runtime默认</option><option value="off">关闭压缩</option><option value="truncate">按预算截断历史</option><option v-if="options.compaction==='llm'" value="llm">已有模型摘要配置（本轮不执行）</option></select></label><label>执行总Token上限<input v-model="options.tokens" type="number" min="1" step="1" placeholder="未配置" /></label><label>执行墙钟上限（秒）<input v-model="options.wall" type="number" min="0.001" step="0.1" placeholder="未配置" /></label><label>最大模型轮次<input v-model="options.rounds" type="number" min="1" step="1" placeholder="沿用Runtime默认" /></label></div><p class="muted">映射现有Runtime context/budget契约。Token或墙钟上限至少配置一项；未编辑字段保留。独立Mock调试不证明正式Runtime预算已执行。</p><p>节点并发与Agent准入分别约束；下方配置Agent跨版本上限与实际输入分区预算。</p></details><label class="block">红线禁止工具<textarea v-model="form.redlines" rows="3" placeholder="每行一个工具名称，沿用 Runtime 红线契约" /></label></template>
 <ExecutionConstraints v-show="step===2" :key="constraintsEpoch" :model-value="constraintsConfig" :disabled="busy||!savingAllowed" @update:model-value="setConstraints" @validity="constraintsValid=$event" />
 <GovernedDraftConfig v-show="step===2" :model-value="constraintsConfig" :tools="form.tools" :skills="form.skills" :mounts="mounts" :user="op.user" :tenant="op.tenant" :disabled="busy||!savingAllowed" @update:model-value="setConstraints" @busy="governedBusy=$event" @select-write-tool="selectSyntheticWriteTool" />
 <ModelVersionConfig v-show="step===2" :key="modelPinsEpoch" :model-value="constraintsConfig" :primary-alias="form.model_alias" :disabled="busy||!savingAllowed" @update:model-value="setConstraints" @validity="modelPinsValid=$event" />
 <template v-if="step===3"><h2>能力配置 <small class="muted">{{count}} / {{effectiveLimit??'配置无效'}}</small></h2><section aria-label="本地合成RAG索引挂载"><h3>RAG 索引挂载</h3><p>从知识库已解析索引中选择固定版本。仅本地合成TXT、关键词检索与确定性摘录；应用后使用Mock并关闭工具/Skill。全文资源挂载与检索挂载不同。可选本地预训练ONNX模型，需先在知识库显式建索引；Embedding最多128 token，神经重排最多512 token并明确截断，可显式选择本地生成式问答，固定模型后通过混合检索与神经重排提供引用；未选生成时回答仍摘录。原向量为本地特征哈希与合成概念词表；混合使用BM25与余弦RRF融合，规则重排不是神经模型。</p><router-link to="/manage/knowledge">前往知识库上传文档</router-link><p v-if="ragIncoming">已收到知识页版本提示，尚未授权或绑定：{{ragIncoming.document_id}}</p><button type="button" :disabled="ragBusy" @click="readRag(false)">读取RAG授权文档</button><button v-if="ragIncoming" type="button" :disabled="ragBusy" @click="readRag(true)">核验知识库传入版本</button><p v-if="ragBusy" role="status">正在核验RAG索引…</p><p v-if="ragError" role="alert">{{ragError}}</p><template v-if="ragDocuments.length"><label>RAG文档索引<select v-model="ragSelected" aria-label="RAG文档索引" :disabled="ragBusy" @change="invalidateRagChoice"><option value="">请选择已索引文档</option><option v-for="item in ragDocuments" :key="item.document_id" :value="item.document_id">{{item.filename}} · {{item.chunk_count}}片段 · {{item.sha256}}</option></select></label><label>Agent RAG回答方式<select v-model="ragAnswer" aria-label="Agent RAG回答方式" :disabled="ragBusy||uncertain" @change="invalidateRagChoice"><option value="extractive">来源摘录（兼容旧版本）</option><option value="generative">本地生成式问答</option></select></label><template v-if="ragAnswer==='generative'"><button type="button" :disabled="ragBusy||uncertain||!catalogToken.trim()" @click="readRagGenerator">读取本地生成模型</button><p v-if="ragGenerator">已核验本地生成模型 {{ragGenerator.model_id}} · {{ragGenerator.manifest_digest}}</p><label>事实评测策略<select v-model="ragEvaluation" aria-label="Agent RAG事实评测策略" :disabled="ragBusy||uncertain" @change="invalidateRagEvaluationChoice"><option value="legacy">数字事实与引用（兼容模式）</option><option value="faithfulness">事实忠实度与语义评测</option></select></label><section v-if="ragEvaluation==='faithfulness'" aria-label="Agent固定事实评测模型"><button type="button" :disabled="ragBusy||uncertain||!catalogToken.trim()" @click="readRagEvaluator">读取本地事实评测模型</button><p v-if="ragEvaluator">已核验事实评测模型 {{ragEvaluator.model_id}} · {{ragEvaluator.manifest_digest}} · 政策 {{ragEvaluator.policy.policy_digest}}</p><p>只固定评测配置，未代表评分通过。实际评分在固化/回归/发布重验；矛盾、无支撑和未知不能通过，仅适用有限单主题合成问句。</p></section><p>固定本地CPU生成，2048 token上下文、最多256输出token；只允许预训练混合检索与神经重排。模型缺失、超时、引用无效时失败，不回退摘录。引用合法不代表事实正确。</p></template><label>Agent RAG模型来源<select v-model="ragProvider" aria-label="Agent RAG模型来源" :disabled="ragBusy||uncertain||ragAnswer==='generative'" @change="invalidateRagChoice"><option value="synthetic">本地特征哈希 / 规则</option><option value="pretrained">本地预训练Embedding / 神经重排</option></select></label><label>Agent RAG检索模式<select v-model="ragMode" aria-label="Agent RAG检索模式" :disabled="ragBusy||uncertain||ragAnswer==='generative'" @change="invalidateRagChoice"><option v-if="ragProvider==='synthetic'" value="keyword">关键词（兼容旧版本）</option><option value="vector">{{ragProvider==='pretrained'?'向量（本地预训练Embedding）':'向量（本地特征哈希）'}}</option><option value="hybrid">混合（BM25 + 向量 / RRF）</option></select></label><label v-if="ragMode!=='keyword'"><input v-model="ragRerank" type="checkbox" :aria-label="ragProvider==='pretrained'?'Agent RAG启用神经重排':'Agent RAG启用规则重排'" :disabled="ragBusy||uncertain||ragAnswer==='generative'" @change="invalidateRagChoice" />启用{{ragProvider==='pretrained'?'神经':'规则'}}重排</label><p>选择模式不会修改已保存配置；点击应用后保存才生效。</p><button type="button" :disabled="!ragSelected||ragBusy||uncertain" @click="bindRag">应用所选RAG索引挂载</button></template><p v-if="ragConfigured">表单固定索引 {{ragConfigured.document_id}}@{{ragConfigured.version}} · {{ragConfigured.sha256}} · {{ragConfigured.search?ragConfigured.search.mode+' / 重排 '+(ragConfigured.search.rerank?'开启':'关闭'):'keyword'}} · {{ragConfigured.generation?'本地生成 '+ragConfigured.generation.model_digest:'来源摘录'}} · {{ragConfigured.generation?.evaluation?'固定事实评测 '+ragConfigured.generation.evaluation.model_digest:'兼容评测规则'}} · {{ragChecked?'本次已授权读取，保存与运行继续重验':'当前尚未重新核验'}} <button type="button" :disabled="uncertain" @click="removeRag">移除此RAG索引挂载</button></p></section><section aria-label="知识库挂载契约D8"><h3>知识库挂载契约（D8）</h3><p class="muted">按当前身份与Agent读取服务端挂载契约：✅可挂载（含索引版本指纹/成本预估/风险级）或❌真实原因（未授权/索引未就绪/风险级超出/预算不足，由服务端契约与保存预检同源判定）+一键修复跳转。契约未接（B2落地前）如实呈现，无占位数据。</p><button type="button" :disabled="kbMatchBusy||configurationBusy||uncertain||!catalogToken.trim()" @click="loadKbMatches">读取知识库挂载契约</button><p v-if="kbMatchBusy" role="status">正在读取知识库挂载契约…</p><p v-if="kbMatchError" role="alert">{{kbMatchError}}</p><template v-if="kbMatches"><p v-if="!kbMatches.length" class="muted">当前身份下没有可见知识库契约；不能推断知识库为空。</p><div v-for="item in kbMatches" :key="item.kb_id" class="capability-option"><template v-if="item.mountable&&item.contract"><span aria-label="可挂载">✅ 可挂载</span> · {{item.name}} · {{item.contract.kb_id}} v{{item.contract.version}} · 指纹 {{item.contract.version_fingerprint.slice(0,12)}}… · 成本预估 {{item.contract.context_cost_estimate_tokens}} token（{{item.contract.cost_basis}}） · 风险级 {{item.contract.risk_level}}<small>{{item.contract.top_k}}路检索引用；绑定后保存/运行/回归按冻结指纹复现</small><button type="button" :disabled="configurationBusy||uncertain" @click="applyKbMount(item)">绑定此KB版本挂载</button></template><template v-else><span aria-label="不可挂载">❌ 不可挂载</span> · {{item.name}} · {{item.kb_id}}<p>{{item.reason_code}}：{{item.reason}} <router-link v-if="item.reason_code&&KB_FIXABLE_CODES.includes(item.reason_code)" :to="kbFixHref(item.kb_id,item.reason_code)">去修复</router-link></p></template></div></template><p v-else class="muted">尚未读取契约；不会以猜测原因冒充服务端判定。</p><div class="filter-bar"><button type="button" :disabled="kbPreflightBusy||!catalogToken.trim()" @click="runKbPreflight">对当前配置跑KB保存预检</button><p v-if="kbPreflight" role="status">{{kbPreflight}}</p></div></section><h3>MCP / 工具授权目录</h3><p class="muted">按当前用户、已保存的Agent版本与搜索词向网关核验。未保存修改不参与查询；已有配置引用不是授权证明。目录只是匹配子集，保存和执行时仍须重新验权。</p>
 <label class="block">目录用户访问令牌<input v-model="catalogToken" type="password" autocomplete="off" maxlength="16384" /></label><p class="muted">当前管理用户 {{op.user}} 必须与令牌对应的 human:{{op.user}} 一致；不匹配时返回列表切换工作身份。令牌不写浏览器存储。</p><label class="block">能力搜索词<input v-model="catalogQuery" maxlength="1000" placeholder="输入工具用途或名称" /></label><button v-if="savedKey===key()" type="button" :disabled="catalogBusy" @click="loadCatalog">读取授权能力目录</button><button v-else type="button" :disabled="busy||uncertain" @click="saveForCatalog">保存底稿后读取授权目录</button><p v-if="savedKey!==key()" class="muted">点击上方按钮会显式保存当前底稿，再只读查询目录；不会发布或创建Run。</p><p v-if="catalogError" role="alert">{{catalogError}}</p><p v-if="catalogBusy" role="status">正在核验当前主体的能力目录…</p>
 <section v-if="catalog" aria-label="授权能力查询结果"><p>本次 {{catalog.tools.length}} 条匹配 · {{catalog.checked_at}} · {{catalog.degraded?'来源降级，结果可能不完整':'来源已读取'}}。非全量目录，后续执行仍由服务端重新验权。</p><p v-if="!catalog.tools.length">本次没有已核验的匹配项；不能推断没有其他可用能力。</p><div v-for="group in capabilityGroups" :key="group.system"><h4>{{group.system}}</h4><div class="capability-grid"><label v-for="tool in group.tools" :key="tool.id" class="capability-option"><input v-model="form.tools" type="checkbox" :value="tool.name" />{{tool.name}} · {{tool.decision==='require_approval'?'执行需审批':'本次允许'}}<small>{{tool.description}}</small></label></div></div></section>
 <section aria-label="只读工具质量策略"><h3>只读工具质量策略</h3><label><input type="checkbox" aria-label="启用本地只读工具质量策略" :checked="toolQualityEnabled" :disabled="!toolQualityEnabled&&!!toolQualityIssue" @change="toggleToolQuality(($event.target as HTMLInputElement).checked)" />启用本地只读工具质量策略</label><p>仅支持已显式选择的合成 ticket.get / ticket.search。回归会重新执行工具并核验参数、结果与顺序摘要；不会自动替换工具、授予权限或放量。</p><p v-if="toolQualityEnabled&&toolQualityIssue" class="muted">{{toolQualityIssue}}</p></section><h3>业务工具设置</h3><label>工具使用方式<select aria-label="工具使用方式" :value="uiToolMode" :disabled="configurationBusy||uncertain" @change="changeToolMode" @keydown.enter.prevent.stop><option value="none">不使用业务工具（显式空列表）</option><option value="default">继承 Runtime 默认业务工具（兼容旧配置）</option><option value="selected">显式选择具体工具（selected）</option><option v-if="declaredToolMode==='invalid'" value="invalid" disabled>配置无效，请修正高级配置</option></select></label><p v-if="toolModeConflict" role="alert">已勾选具体工具，但工具使用方式不是 selected；请显式选择“显式选择具体工具”，或清空工具引用；页面不会自动推断。</p><p v-if="uiToolMode==='default'" class="muted">当前继承默认业务工具；普通文本回归不支持此模式。若无需业务工具，请明确选择“不使用业务工具”并保存。旧配置不会自动转换。</p><p v-else-if="uiToolMode==='none'" class="muted">已显式关闭业务工具；平台工件读取等基础工具不在此计数。保存后仍需按实际能力核验质量范围。</p><p v-else-if="uiToolMode==='selected'" class="muted">selected 为显式选择：至少勾选一个具体工具才能保存；空列表不会被自动改为 none 或 inherit。若这些工具已不受支持，请显式改回“不使用业务工具”。</p><section v-if="uiToolMode==='selected'" aria-label="selected 具体工具显式选择"><h4>显式选择工具（selected）</h4><button type="button" :disabled="selectedCatalogBusy||configurationBusy||uncertain||!catalogToken.trim()" @click="loadSelectedCatalog">从能力目录读取可选工具</button><p v-if="selectedCatalogBusy" role="status">正在读取能力目录可选工具…</p><template v-if="selectedChoice"><p v-if="selectedChoice.source==='catalog'" class="muted">可选集来自统一能力目录（{{selectedChoice.tools.length}} 条，按当前身份读取）；勾选不授予权限，保存、发布与执行仍由服务端重新验权。</p><p v-else role="alert">能力目录不可达：{{selectedChoice.fallbackReason}}以下为首版 selected 白名单 fallback，仅作对照展示与回归基线，不代表目录可选集。</p><label v-for="tool in selectedChoice.tools" :key="tool.name" class="capability-option"><input type="checkbox" :checked="form.tools.includes(tool.name)" :disabled="configurationBusy||uncertain||!tool.selectable" @change="toggleSelectedTool(tool.name,($event.target as HTMLInputElement).checked)" />{{tool.name}} · {{tool.statusLabel}}<small>{{tool.description}}</small></label></template><p v-else class="muted">尚未读取能力目录；未读取前不展示可选工具清单（不以首版白名单冒充目录）。目录不可达时会显式降级为白名单 fallback 并标注原因。</p><p v-if="!form.tools.length" role="status">尚未勾选任何具体工具；保存会被阻止，不会自动改为 none。</p></section><h3>已配置工具引用</h3><p v-if="!form.tools.length" class="muted">尚未选择具体工具；是否继承默认工具以上方设置为准。</p><p v-for="tool in form.tools" :key="tool">{{tool}} · {{catalog?.tools.some(t=>t.name===tool)?'本次匹配已核验':'已有引用，当前查询未核验'}} <button type="button" @click="removeTool(tool)">移除此工具引用</button></p>
 <h3>Skill 商店选择</h3><p class="muted">按已保存版本的工具/发现范围、当前用户逐依赖授权和manifest版本核验。本次匹配不是全量目录或永久许可；发布与运行仍会重新验证。</p><button v-if="savedKey===key()&&!dirty" type="button" :disabled="skillBusy" @click="loadSkills">读取可选Skill</button><button v-else type="button" :disabled="busy||uncertain||skillBusy" @click="saveForSkills">保存底稿后读取可选Skill</button><p v-if="skillError" role="alert">{{skillError}}</p><p v-if="skillBusy" role="status">正在核验Skill依赖与当前版本范围…</p><section v-if="skillCatalog" aria-label="可选Skill查询结果"><p>本次 {{skillCatalog.items.length}} 条已核验匹配 · {{skillCatalog.checked_at}} · 非全量目录</p><p v-if="!skillCatalog.items.length">本次没有已核验的可选Skill；不能推断没有其他能力。</p><label v-for="skill in skillCatalog.items" :key="skill.name+'@'+skill.version" class="capability-option"><input type="checkbox" :checked="form.skills.some(s=>s.name===skill.name&&s.version===skill.version)" @change="toggleSkill(skill,($event.target as HTMLInputElement).checked)" />{{skill.name}}@{{skill.version}} · {{skill.requires_approval?'依赖工具执行需审批':'本次依赖授权已核验'}}<small>依赖 {{skill.capabilities.join(' / ')||'无'}} · {{skill.risk_level}}</small></label></section><h4>已配置Skill引用</h4><p v-if="!form.skills.length" class="muted">尚无显式Skill引用。</p><p v-for="skill in form.skills" :key="skill.name+'@'+skill.version">{{skill.name}}@{{skill.version}} · {{skillCatalog?.items.some(s=>s.name===skill.name&&s.version===skill.version)?'本次保存快照匹配已核验':'已有引用，当前未核验'}} <button type="button" @click="toggleSkill(skill,false)">移除此 Skill 引用</button></p><h3>知识与数据集版本挂载</h3><p class="muted">从当前用户有权使用的独立资源版本选择；保存、发布和每轮运行重新校验授权及内容摘要。本机合成版本用于验收，不接真实业务来源。</p><button v-if="savedKey===key()&&!dirty" type="button" :disabled="resourceBusy" @click="loadResources">读取授权知识与数据版本</button><button v-else type="button" :disabled="busy||uncertain||resourceBusy" @click="saveForResources">保存底稿后读取资源版本</button><p v-if="resourceError" role="alert">{{resourceError}}</p><p v-if="resourceBusy" role="status">正在核验当前用户的资源版本…</p><section v-if="resourceCatalog" aria-label="授权资源版本查询结果"><p>本次 {{resourceCatalog.items.length}} 条已核验匹配 · {{resourceCatalog.checked_at}} · 非全量目录</p><p v-if="!resourceCatalog.items.length">本次没有可选资源版本；不能推断没有其他资源。</p><label v-for="item in resourceCatalog.items" :key="resourceKey(item)" class="capability-option"><input type="checkbox" :checked="mounts.some(v=>resourceKey(v)===resourceKey(item))" @change="toggleResource(item,($event.target as HTMLInputElement).checked)" />{{item.kind==='knowledge'?'知识库':'数据集'}} · {{item.title}} · {{item.resource_id}}@{{item.version}}<small>固定内容摘要 {{item.sha256}}</small></label></section><h4>已配置资源版本</h4><p v-if="!mounts.length" class="muted">尚未挂载独立资源版本。</p><p v-for="item in mounts" :key="resourceKey(item)">{{item.kind==='knowledge'?'知识库':'数据集'}} · {{item.resource_id}}@{{item.version}} · {{resourceCatalog?.items.some(v=>resourceKey(v)===resourceKey(item)&&v.sha256===item.sha256)?'本次匹配已核验':'已有引用，当前未核验'}}<small> {{item.sha256}}</small> <button type="button" @click="toggleResource(item,false)">移除此资源版本</button></p></template>
 <template v-if="step===4"><h2>发布范围</h2><p>本步将范围保存为草稿中的发布意向；不会改变门户可见性或直接上线。保存后前往发布页，显式核对并应用范围，再执行评测与发布。</p><div class="form-grid"><label>可见组织 / 部门<textarea v-model="form.groups" rows="3" placeholder="每行或逗号分隔" /></label><label>可见角色<textarea v-model="form.roles" rows="3" /></label><label>指定用户白名单<textarea v-model="form.allowlist" rows="3" /></label></div><div class="form-grid"><label>灰度比例意向（%）<input v-model="options.canary" type="number" min="0" max="100" step="1" placeholder="发布页显式设置" /></label><label>灰度白名单意向<textarea v-model="options.allowlist" rows="3" placeholder="每行或逗号分隔" /></label></div><p class="muted">范围按 Agent 生效；灰度意向保存为release_intent，不会放量，需在发布页显式核对执行。Owner 字段不会自动变更管理归属。</p></template>
 <details><summary>高级配置（保留扩展字段）</summary><label class="check"><input v-model="saveMetadata" type="checkbox" @change="changed" />保存展示与发布范围信息</label><p>新建默认保存基础信息和范围；取消勾选后，完整 JSON 中的 presentation 与 release_scope 原样保留，不自动新增、删除或改写。编辑已有配置时，勾选也只同步明确修改过的展示或范围字段。</p><label class="block">原始扩展配置 JSON<textarea v-model="form.config" rows="8" @input="syncAdvancedConfig" /></label><p>仅覆盖显式修改的工具、Skill与红线字段；缺省字段、自定义核心工具上限和其他扩展字段保留。</p></details>
 </fieldset><section v-if="pendingToolConfirm" class="panel" aria-label="保存前三态与工具清单确认"><h3>保存前确认工具三态</h3><p>工具使用方式：{{modeLabel(pendingToolConfirm.mode)}}</p><p>具体工具：{{pendingToolConfirm.tools.join(' / ')||'无'}}</p><p>绑定 revision {{pendingToolConfirm.revision}}；确认后才发出保存请求，不执行、不发布。</p><button type="button" :disabled="busy||configurationBusy||uncertain" @click="confirmToolSave">确认按此三态保存</button><button type="button" :disabled="busy" @click="cancelToolSave">取消保存确认</button></section><footer class="builder-actions"><button type="button" :disabled="step===1||configurationBusy" @click="go(step-1)">上一步</button><button class="primary" :disabled="configurationBusy||!loaded||!savingAllowed||uncertain||!constraintsValid||!modelPinsValid">{{step<4?'下一步':busy?'正在保存…':'保存草稿'}}</button><button v-if="uncertain" type="button" :disabled="busy" @click="reconcile">只读核对保存状态</button></footer></form></section>
 <aside class="panel preview-panel" aria-label="当前配置预览"><p class="page-kicker">实时配置预览</p><h2>{{preview.name}}</h2><p class="muted">{{preview.department}} · {{form.owner||'未设置 Owner'}}</p><hr /><p>{{form.system_prompt||'填写人设后，在这里查看配置摘要。'}}</p><p v-if="!loaded" class="muted">尚未取得可编辑配置。右侧为表单默认项，不代表已保存的 Agent 或实际运行结果。</p><dl v-if="loaded"><dt>模型</dt><dd>{{preview.model}}</dd><dt>工具 / Skill</dt><dd>{{declaredToolMode==='default'?'继承默认':preview.tools}} / {{preview.skills}}</dd><dt>知识 / 数据挂载</dt><dd>{{mounts.length}} / 8</dd><dt>核心能力预装</dt><dd>{{count}} / {{effectiveLimit??'配置无效'}}</dd><dt>配置状态</dt><dd>{{!loaded?'尚未读取':dirty?'未保存':'已与页面基线同步'}}</dd></dl><section v-if="savedToolState" aria-label="保存后工具三态回读"><p role="status">服务端回读 revision {{savedToolState.revision}}：{{modeLabel(savedToolState.mode)}} · 工具 {{savedToolState.tools.join(' / ')||'无'}}</p><p class="muted">该结果取自保存回执，不以页面推导代替；刷新后仍以服务端读取为准。</p></section><BuilderToolCompatibility v-if="savedToolTarget?.revision" :operator="op" :agent-id="savedToolTarget.agent_id" :version="savedToolTarget.version" :revision="savedToolTarget.revision" :status="savedToolTarget.status" :config="savedToolTarget.config" :blocked="busy||dirty||uncertain||!loaded||!savingAllowed||savedKey!==key()" @authorization-lost="error='当前工具核对权限已失效，请重新应用身份并读取版本。'" /><p class="muted">这是表单预览，不调用模型；静态表单不估算完整上下文；正式 Run 的实际输入占用和拒绝原因可在调试与运行详情查看。</p><p v-if="ragConfigured">RAG草稿请在调试页显式选择真实隔离执行；本机Echo不证明检索或生成。也可进入0%正式候选继续回归与发布。</p><router-link v-if="savedDraftRoute" class="button" :to="savedDraftRoute">调试此已保存草稿</router-link><router-link v-if="savedDraftRoute" class="button primary" :to="{path:'/manage/releases',query:{agent:form.agent_id,version:form.version}}">前往评测与发布</router-link></aside></div>
</template>

<style scoped>
.builder-read-state{margin:16px 0;padding:16px;border:1px solid var(--border);border-radius:8px;background:var(--surface,#f7f9f7)}.builder-read-state h2{font-size:15px;margin:0 0 8px}.builder-read-state p{margin:0 0 12px;overflow-wrap:anywhere}.preview-panel p,.preview-panel dd,.capability-option{overflow-wrap:anywhere}.preview-panel{min-width:0}.builder-steps button{min-height:34px}.builder-steps button:focus-visible{outline:2px solid var(--accent,#315e58);outline-offset:3px}.builder-actions{flex-wrap:wrap}.capability-option small{min-width:0;overflow-wrap:anywhere}@media(max-width:700px){.builder-steps button{flex:1 1 42%;text-align:left}.builder-actions button{flex:1 1 auto}.builder-form input,.builder-form select,.builder-form textarea{max-width:100%;min-width:0}.preview-panel dl{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}}
</style>
