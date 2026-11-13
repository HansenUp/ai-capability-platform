import type {Operator} from './console-client';
export const SEMANTIC_PROTOCOL='builder-semantic-service-v1';
export type SemanticDraft={system_prompt:string;model_alias:string;harness:string|null;config:Record<string,unknown>};
export type SemanticTarget={sessionId:string;agentId:string;version:string;expectedRevision:number;operator:Operator};
export type SemanticPreview={preview_digest:string;candidate_digest:string;raw_candidate:SemanticDraft|null;candidate:SemanticDraft|null;template_additions:{path:string[];value:unknown;source:'fresh_verified_local_profile'}[];template_profile_digest:string|null;next_step:'clarify'|'explicit_human_intent_confirmation';source_bundle:Record<string,unknown>;[key:string]:unknown};
export type SemanticRevisionEvidence={field:'system_prompt'|'model_alias'|'harness'|'config';path:string[];change_kind:'set'|'replace'|'keep'|'select_resource'|'template_pending';baseline_digest:string;supersedes:string|null;turn_id:string;turn_input_digest:string;source_ref:string;source_span:{start:number;end:number};original_quote:string;pointer:string|null;derived_typed_value:unknown;model_claimed_scope:'configuration_value'|'example_data'|'unresolved';semantic_truth_verified:false;authorizes_actions:false;record_digest:string;value_origin?:'current_catalog_selection'|'pending_explicit_template_application';resource_ref?:string;current_context_digest?:string};
export type SemanticTurn={id:string;request_id:string;state:string;input_digest:string;input:Record<string,unknown>;result:Record<string,unknown>|null;semantic_preview:SemanticPreview|null};
export function object(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
export function semanticDigest(value:unknown):value is string{return typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);}
function requireValue(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
export function semanticDraft(value:unknown):SemanticDraft{requireValue(object(value)&&typeof value.system_prompt==='string'&&typeof value.model_alias==='string'&&value.model_alias.length>0&&(value.harness===null||typeof value.harness==='string')&&object(value.config),'完整配置格式不可核验。');requireValue(Object.keys(value).sort().join(',')==='config,harness,model_alias,system_prompt','配置字段集合不可核验。');return value as SemanticDraft;}
const SEMANTIC_V5='builder-semantic-extract-v5';
const SEMANTIC_V6='builder-semantic-extract-v6';
const SEMANTIC_V7='builder-semantic-extract-v7';
const SEMANTIC_V8='builder-semantic-extract-v8';
const SEMANTIC_V9='builder-semantic-extract-v9';
const isManagedSemantic=(protocol:unknown)=>protocol===SEMANTIC_V5||protocol===SEMANTIC_V6||protocol===SEMANTIC_V7||protocol===SEMANTIC_V8||protocol===SEMANTIC_V9;
const FOUR_FIELDS=['system_prompt','model_alias','harness','config'];
const shortRef=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{16}$/.test(value);
function exactKeys(value:Record<string,unknown>,keys:string[]){return Object.keys(value).sort().join(',')===[...keys].sort().join(',');}
function canonical(value:unknown):string{if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(object(value))return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';return JSON.stringify(value);}
function same(a:unknown,b:unknown){return canonical(a)===canonical(b);}
function parseV5(p:Record<string,unknown>,raw:Record<string,unknown>){
 const b=p.binding,e=p.extraction,input=raw.input;
 requireValue(object(input)&&object(b)&&object(e)&&e.protocol===SEMANTIC_V5&&p.extract_protocol===SEMANTIC_V5&&semanticDigest(p.semantic_contract_digest)&&b.protocol===SEMANTIC_V5,'更正解析版本不可核验。');
 requireValue(object(b.original_wire)&&same(b.original_wire,e)&&exactKeys(e,['protocol','operation','decision','question','clarification_reason','fields']),'原始更正合同不可核验。');
 requireValue(['create','update'].includes(String(e.operation))&&['extract','clarify'].includes(String(e.decision))&&Array.isArray(e.fields)&&e.fields.length<=4,'更正操作或字段不可核验。');
 requireValue(b.derived_values_are_model_output===false&&b.postprocessing_repair===false&&b.saveable===false&&b.confirmable===false&&b.authorizes_actions===false&&b.semantic_truth_verified===false&&semanticDigest(b.source_wire_digest)&&semanticDigest(b.source_bundle_digest),'更正证据不能授予保存或执行权限。');
 requireValue(object(p.source_bundle)&&object(p.source_bundle.scope)&&b.source_bundle_digest===p.source_bundle.bundle_digest&&semanticDigest(p.source_bundle.scope.baseline_digest)&&Array.isArray(p.source_bundle.turns),'更正原文与基线来源不可核验。');
 const scope=p.source_bundle.scope,turns=p.source_bundle.turns;
 requireValue(Number.isSafeInteger(scope.agent_revision)&&Number(scope.agent_revision)>=0&&(e.operation==='create'?scope.agent_revision===0: Number(scope.agent_revision)>0),'更正操作与原草稿版本不一致。');
 requireValue((e.decision==='extract'&&e.question===null&&e.clarification_reason===null)||(e.decision==='clarify'&&typeof e.question==='string'&&!!e.question.trim()&&e.question.length<=1000&&['missing_field','ambiguous_role','conflicting_sources'].includes(String(e.clarification_reason))),'更正澄清问题不可核验。');
 requireValue(b.decision===e.decision&&b.question===e.question&&b.clarification_reason===e.clarification_reason,'更正绑定与原始决策不一致。');
 requireValue(Array.isArray(b.revision_evidence)&&b.revision_evidence.length===e.fields.length,'更正证据不完整。');
 const seen=new Set<string>();
 for(let i=0;i<e.fields.length;i++){
  const item=e.fields[i],record=b.revision_evidence[i];
  requireValue(object(item)&&exactKeys(item,['field','mode','source','supersedes','role_scope'])&&typeof item.field==='string'&&FOUR_FIELDS.includes(item.field)&&!seen.has(item.field)&&['set','keep'].includes(String(item.mode))&&['configuration_value','example_data','unresolved'].includes(String(item.role_scope)),'更正字段重复或合同形状错误。');seen.add(item.field);
  requireValue(object(item.source)&&exactKeys(item.source,['ref','start','end','pointer'])&&shortRef(item.source.ref)&&Number.isSafeInteger(item.source.start)&&Number.isSafeInteger(item.source.end)&&Number(item.source.start)>=0&&Number(item.source.end)>Number(item.source.start)&&(item.source.pointer===null||typeof item.source.pointer==='string'),'更正原文位置不可核验。');
  requireValue(object(record)&&exactKeys(record,['field','path','change_kind','baseline_digest','supersedes','turn_id','turn_input_digest','source_ref','source_span','original_quote','pointer','derived_typed_value','model_claimed_scope','semantic_truth_verified','authorizes_actions','record_digest']),'更正证据字段集合不可核验。');
  requireValue(record.field===item.field&&Array.isArray(record.path)&&record.path.length===1&&record.path[0]===item.field&&record.change_kind===(item.mode==='keep'?'keep':e.operation==='update'?'replace':'set')&&record.baseline_digest===scope.baseline_digest&&semanticDigest(record.baseline_digest)&&record.supersedes===item.supersedes&&(e.operation==='create'?item.mode==='set'&&item.supersedes===null:shortRef(item.supersedes)),'更正或保留与原基线不一致。');
  requireValue(typeof record.turn_id==='string'&&semanticDigest(record.turn_input_digest)&&record.source_ref===item.source.ref&&object(record.source_span)&&exactKeys(record.source_span,['start','end'])&&record.source_span.start===item.source.start&&record.source_span.end===item.source.end&&typeof record.original_quote==='string'&&record.pointer===item.source.pointer&&record.model_claimed_scope===item.role_scope&&record.semantic_truth_verified===false&&record.authorizes_actions===false&&semanticDigest(record.record_digest),'更正原文证据不可核验。');
  const source=turns.find(t=>object(t)&&t.turn_id===record.turn_id);
  requireValue(object(source)&&typeof source.message==='string'&&source.turn_input_digest===record.turn_input_digest&&Array.from(source.message).slice(Number(item.source.start),Number(item.source.end)).join('')===record.original_quote&&Number(item.source.end)<=Array.from(source.message).length,'更正原文与完整历史不一致。');
  requireValue(Array.isArray(p.source_bundle.eligible_human_turn_ids)&&p.source_bundle.eligible_human_turn_ids.includes(record.turn_id),'更正来源不属于当前可选人类历史。');
  if(item.mode==='keep')requireValue(item.source.pointer===null&&object(input.baseline)&&same(record.derived_typed_value,input.baseline[item.field]),'基线保留值不可核验。');
  if(e.decision==='extract')requireValue(record.model_claimed_scope==='configuration_value'&&object(b.candidate_preview)&&same(record.derived_typed_value,b.candidate_preview[item.field]),'更正候选与原文字段不一致。');
 }
 requireValue(e.decision!=='extract'||seen.size===4,'完整更正必须明确覆盖四项配置。');
 requireValue(same(b.candidate_preview,p.raw_candidate)&&object(p.resource_preview)&&same(p.resource_preview.bound_extraction,b),'更正预览与服务端绑定不一致。');
 if(e.decision==='clarify')requireValue(b.candidate_preview===null&&p.candidate===null,'澄清不能生成可确认配置。');
}
function parseV6(p:Record<string,unknown>,raw:Record<string,unknown>){
 const b=p.binding,e=p.extraction;
 requireValue(object(b)&&object(e)&&e.protocol===SEMANTIC_V6&&p.extract_protocol===SEMANTIC_V6&&semanticDigest(p.semantic_contract_digest)&&b.protocol===SEMANTIC_V6&&object(b.original_wire)&&same(b.original_wire,e),'原文引用更正版本不可核验。');
 requireValue(b.span_origin==='server_exact_unique_original_quote'&&b.derived_spans_are_model_output===false&&object(b.derived_v5_wire)&&b.derived_v5_wire.protocol===SEMANTIC_V5,'原文坐标必须来自明确服务器定位合同，不能标为模型输出。');
 const derived=b.derived_v5_wire;
 requireValue(exactKeys(e,['protocol','operation','decision','question','clarification_reason','fields'])&&exactKeys(derived,['protocol','operation','decision','question','clarification_reason','fields'])&&['operation','decision','question','clarification_reason'].every(k=>same(e[k],derived[k]))&&Array.isArray(e.fields)&&Array.isArray(derived.fields)&&e.fields.length===derived.fields.length&&Array.isArray(b.revision_evidence)&&b.revision_evidence.length===e.fields.length&&object(p.source_bundle)&&Array.isArray(p.source_bundle.turns),'原文引用与服务器派生字段不一致。');
 for(let i=0;i<e.fields.length;i++){
  const item=e.fields[i],located=derived.fields[i],record=b.revision_evidence[i];
  requireValue(object(item)&&object(located)&&exactKeys(item,['field','mode','source','supersedes','role_scope'])&&exactKeys(located,['field','mode','source','supersedes','role_scope'])&&['field','mode','supersedes','role_scope'].every(k=>same(item[k],located[k]))&&object(item.source)&&exactKeys(item.source,['ref','quote','pointer'])&&shortRef(item.source.ref)&&typeof item.source.quote==='string'&&!!item.source.quote&&(item.source.pointer===null||typeof item.source.pointer==='string')&&object(located.source)&&exactKeys(located.source,['ref','start','end','pointer'])&&located.source.ref===item.source.ref&&located.source.pointer===item.source.pointer&&object(record)&&record.original_quote===item.source.quote,'原始引用或派生位置形状错误。');
  const source=p.source_bundle.turns.find(row=>object(row)&&row.turn_id===record.turn_id);
  requireValue(object(source)&&typeof source.message==='string','完整原始人类历史缺失。');
  const index=source.message.indexOf(item.source.quote);
  requireValue(index>=0&&source.message.indexOf(item.source.quote,index+1)===-1,'原人类引用必须精确且唯一。');
  const start=Array.from(source.message.slice(0,index)).length,end=start+Array.from(item.source.quote).length;
  requireValue(located.source.start===start&&located.source.end===end,'服务器派生坐标与原文引用不一致。');
 }
 requireValue(object(p.resource_preview)&&same(p.resource_preview.bound_extraction,b),'原文引用预览与完整绑定不一致。');
 // Validate the server's explicitly declared derived contract without changing stored/model wire.
 const locatedBinding={...b,protocol:SEMANTIC_V5,original_wire:derived};
 parseV5({...p,extract_protocol:SEMANTIC_V5,extraction:derived,binding:locatedBinding,resource_preview:{...p.resource_preview,bound_extraction:locatedBinding}},raw);
}
function parseV7(p:Record<string,unknown>,raw:Record<string,unknown>){
 const b=p.binding,e=p.extraction;
 requireValue(object(b)&&object(e)&&p.extract_protocol===SEMANTIC_V7&&e.protocol===SEMANTIC_V7&&b.protocol===SEMANTIC_V7&&semanticDigest(p.semantic_contract_digest)&&same(b.original_wire,e)&&b.value_origins_separate===true&&b.span_origin==='server_exact_unique_original_quote'&&b.derived_spans_are_model_output===false,'当前资源来源协议不可核验。');
 requireValue(exactKeys(e,['protocol','operation','decision','question','clarification_reason','fields'])&&Array.isArray(e.fields)&&e.fields.length<=4&&['create','update'].includes(String(e.operation))&&object(b.current_resource),'资源选择原始合同不可核验。');
 const resource=b.current_resource;
 requireValue(exactKeys(resource,['ref','profile','context_digest','selection_is_authorization'])&&semanticDigest(resource.ref)&&semanticDigest(resource.context_digest)&&resource.selection_is_authorization===false&&object(resource.profile),'当前目录来源不能授予动作权限。');
 const profile=resource.profile;
 requireValue(profile.profile_id==='local-standalone-generation-v1'&&profile.model_alias==='local-qwen'&&profile.harness==='mock'&&object(profile.config)&&typeof profile.model_id==='string'&&!!profile.model_id&&typeof profile.revision==='string'&&/^[a-f0-9]{40}$/.test(profile.revision)&&semanticDigest(profile.manifest_digest)&&object(profile.config.local_generation)&&profile.config.local_generation.model_digest===profile.manifest_digest&&profile.config.local_generation.policy==='locked-local-chat-v1'&&profile.config.data_class==='public'&&Array.isArray(profile.config.tools)&&profile.config.tools.length===0,'资源模板与已核验本地模型不一致。');
 requireValue(b.derived_values_are_model_output===false&&b.postprocessing_repair===false&&b.saveable===false&&b.confirmable===false&&b.authorizes_actions===false&&b.semantic_truth_verified===false&&semanticDigest(b.source_wire_digest)&&object(p.source_bundle)&&object(p.source_bundle.scope)&&Array.isArray(p.source_bundle.turns)&&b.source_bundle_digest===p.source_bundle.bundle_digest&&object(p.resource_preview)&&same(p.resource_preview.bound_extraction,b)&&p.resource_preview.current_context_digest===resource.context_digest&&same(p.resource_preview.current_profile,profile),'当前目录或预览来源已变化。');
 const scope=p.source_bundle.scope,turns=p.source_bundle.turns;
 requireValue(Number.isSafeInteger(scope.agent_revision)&&(e.operation==='create'?scope.agent_revision===0:Number(scope.agent_revision)>0)&&semanticDigest(scope.baseline_digest)&&b.decision===e.decision&&b.question===e.question&&b.clarification_reason===e.clarification_reason&&Array.isArray(b.revision_evidence)&&b.revision_evidence.length===e.fields.length,'资源提案基线或决策不一致。');
 requireValue((e.decision==='extract'&&e.question===null&&e.clarification_reason===null)||(e.decision==='clarify'&&typeof e.question==='string'&&!!e.question.trim()&&e.question.length<=1000&&['missing_field','ambiguous_role','conflicting_sources'].includes(String(e.clarification_reason))),'资源澄清问题不可核验。');
 const seen=new Set<string>(),literal:Record<string,unknown>[]=[],literalRecords:unknown[]=[];
 for(const item of e.fields){
  requireValue(object(item)&&exactKeys(item,['field','mode','source','supersedes','role_scope','resource_ref'])&&typeof item.field==='string'&&FOUR_FIELDS.includes(item.field)&&!seen.has(item.field)&&['configuration_value','example_data','unresolved'].includes(String(item.role_scope)),'资源字段重复或形状错误。');seen.add(item.field);
  const matches=b.revision_evidence.filter(r=>object(r)&&r.field===item.field);requireValue(matches.length===1,'资源证据字段不唯一。');const record=matches[0];
  if(item.mode==='set'||item.mode==='keep'){
   requireValue(item.resource_ref===null,'原文或保留字段不能伪称目录值。');const {resource_ref,...original}=item;literal.push(original);literalRecords.push(record);continue;
  }
  requireValue((item.mode==='select_resource'&&['model_alias','harness'].includes(item.field))||(item.mode==='template_pending'&&item.field==='config'&&e.operation==='create'),'此字段不支持目录或模板来源。');
  requireValue(item.resource_ref===resource.ref&&object(item.source)&&exactKeys(item.source,['ref','quote','pointer'])&&shortRef(item.source.ref)&&typeof item.source.quote==='string'&&!!item.source.quote.trim()&&item.source.pointer===null,'原人类资源选择意图不可核验。');
  requireValue(object(record)&&exactKeys(record,['field','path','change_kind','baseline_digest','supersedes','turn_id','turn_input_digest','source_ref','source_span','original_quote','pointer','derived_typed_value','value_origin','resource_ref','current_context_digest','model_claimed_scope','semantic_truth_verified','authorizes_actions','record_digest'])&&same(record.path,[item.field])&&record.change_kind===item.mode&&record.baseline_digest===scope.baseline_digest&&record.supersedes===item.supersedes&&(e.operation==='create'?item.supersedes===null:shortRef(item.supersedes))&&record.resource_ref===resource.ref&&record.current_context_digest===resource.context_digest&&record.value_origin===(item.mode==='template_pending'?'pending_explicit_template_application':'current_catalog_selection')&&record.source_ref===item.source.ref&&record.original_quote===item.source.quote&&record.pointer===null&&record.model_claimed_scope===item.role_scope&&record.semantic_truth_verified===false&&record.authorizes_actions===false&&semanticDigest(record.record_digest)&&semanticDigest(record.turn_input_digest),'目录值与原人类意图来源不可混淆。');
  const source=turns.find(row=>object(row)&&row.turn_id===record.turn_id);requireValue(object(source)&&typeof source.message==='string'&&source.turn_input_digest===record.turn_input_digest&&Array.isArray(p.source_bundle.eligible_human_turn_ids)&&p.source_bundle.eligible_human_turn_ids.includes(record.turn_id),'资源选择不属于当前原人类来源。');
  const index=source.message.indexOf(item.source.quote),start=Array.from(source.message.slice(0,index)).length,end=start+Array.from(item.source.quote).length;
  requireValue(index>=0&&source.message.indexOf(item.source.quote,index+1)===-1&&object(record.source_span)&&exactKeys(record.source_span,['start','end'])&&record.source_span.start===start&&record.source_span.end===end,'资源选择原文必须唯一且坐标一致。');
  const value=item.mode==='template_pending'?{}:profile[item.field];requireValue(same(record.derived_typed_value,value),'目录或待采用模板值不可核验。');
  if(e.decision==='extract')requireValue(record.model_claimed_scope==='configuration_value'&&object(b.candidate_preview)&&same(b.candidate_preview[item.field],value),'资源候选与目录派生值不一致。');
 }
 // Reuse the prior strict literal/keep contract only for original literal claims.
 const partial={...e,protocol:SEMANTIC_V6,fields:literal,decision:'clarify',question:'Private literal validation only',clarification_reason:'conflicting_sources'};
 const derived={...partial,protocol:SEMANTIC_V5,fields:literal.map((item,index)=>{const record=literalRecords[index];requireValue(object(item.source)&&object(record)&&object(record.source_span),'原文字段来源缺失。');return {...item,source:{ref:item.source.ref,start:record.source_span.start,end:record.source_span.end,pointer:item.source.pointer}};})};
 const literalBinding={...b,protocol:SEMANTIC_V6,original_wire:partial,derived_v5_wire:derived,revision_evidence:literalRecords,candidate_preview:null,decision:'clarify',question:partial.question,clarification_reason:partial.clarification_reason};
 parseV6({...p,extract_protocol:SEMANTIC_V6,extraction:partial,binding:literalBinding,raw_candidate:null,candidate:null,resource_preview:{...p.resource_preview,bound_extraction:literalBinding}},raw);
 requireValue(e.decision!=='extract'||seen.size===4,'资源提案缺少明确字段，不自动补齐。');
 requireValue(same(b.candidate_preview,p.raw_candidate),'资源原始候选不一致。');
 if(p.candidate!==null){const originalCandidate=p.raw_candidate,finalCandidate=p.candidate;requireValue(object(originalCandidate)&&object(originalCandidate.config)&&object(finalCandidate)&&['system_prompt','model_alias','harness'].every(k=>same(originalCandidate[k],finalCandidate[k]))&&Array.isArray(p.template_additions),'资源完整候选缺少可核验原始字段。');const finalConfig={...originalCandidate.config};for(const addition of p.template_additions){requireValue(object(addition)&&Array.isArray(addition.path)&&addition.path.length===2&&addition.path[0]==='config'&&typeof addition.path[1]==='string'&&!(addition.path[1] in finalConfig)&&addition.source==='fresh_verified_local_profile','模板新增不能覆盖原配置。');finalConfig[addition.path[1]]=addition.value;}requireValue(same(finalConfig,finalCandidate.config),'最终配置只能新增明确列示的模板项。');}
 if(e.decision==='clarify')requireValue(p.candidate===null&&p.raw_candidate===null,'资源澄清不能生成可确认候选。');
 const pending=e.fields.some(item=>object(item)&&item.mode==='template_pending'),additions=p.template_additions;
 if(pending&&p.candidate!==null){requireValue(object(p.raw_candidate)&&same(p.raw_candidate.config,{})&&object(p.candidate)&&same(p.candidate.config,profile.config)&&p.template_profile_digest===resource.ref&&Array.isArray(additions)&&additions.length===Object.keys(profile.config).length&&Object.entries(profile.config).every(([key,value])=>additions.some(a=>object(a)&&same(a.path,['config',key])&&same(a.value,value)&&a.source==='fresh_verified_local_profile')),'完整模板必须独立列示，不能伪装原人类JSON或静默填充。');}
}
function parseV8(p:Record<string,unknown>,raw:Record<string,unknown>){
 const b=p.binding,e=p.extraction;
 requireValue(object(b)&&object(e)&&p.extract_protocol===SEMANTIC_V8&&e.protocol===SEMANTIC_V8&&b.protocol===SEMANTIC_V8&&semanticDigest(p.semantic_contract_digest)&&same(b.original_wire,e)&&exactKeys(e,['protocol','operation','decision','question','clarification_reason','resource_ref','edits']),'紧凑原文资源协议不可核验。');
 requireValue(object(e.edits)&&Object.keys(e.edits).every(field=>FOUR_FIELDS.includes(field))&&b.wire_mapping_policy==='explicit-compact-field-map-v1'&&b.derived_wire_is_model_output===false&&semanticDigest(b.derived_v7_wire_digest)&&object(b.derived_v7_wire),'紧凑字段映射必须来自明确服务器合同，不能冒模型直接输出。');
 let hasResource=false;
 const fields=Object.entries(e.edits).map(([field,edit])=>{
  requireValue(object(edit)&&exactKeys(edit,['m','q','p','s','r','h'])&&['set','keep','select_resource','template_pending'].includes(String(edit.m))&&typeof edit.q==='string'&&!!edit.q&&(edit.p===null||typeof edit.p==='string')&&(edit.s===null||shortRef(edit.s))&&['configuration_value','example_data','unresolved'].includes(String(edit.r))&&shortRef(edit.h),'原命名字段缺少明确模式或逐字段人类来源。');
  const resource=edit.m==='select_resource'||edit.m==='template_pending';hasResource ||= resource;
  return {field,mode:edit.m,source:{ref:edit.h,quote:edit.q,pointer:edit.p},supersedes:edit.s,role_scope:edit.r,resource_ref:resource?e.resource_ref:null};
 });
 requireValue(hasResource?semanticDigest(e.resource_ref):e.resource_ref===null,'共享资源引用仅适用于明确资源或模板模式。');
 const expanded={protocol:SEMANTIC_V7,operation:e.operation,decision:e.decision,question:e.question,clarification_reason:e.clarification_reason,fields};
 requireValue(same(expanded,b.derived_v7_wire)&&object(p.resource_preview)&&same(p.resource_preview.bound_extraction,b),'服务器派生长字段与原始紧凑编辑不一致。');
 // Validate the explicitly mapped v7 provenance without replacing the original v8 wire.
 const mappedBinding={...b,protocol:SEMANTIC_V7,original_wire:expanded};
 parseV7({...p,extract_protocol:SEMANTIC_V7,extraction:expanded,binding:mappedBinding,resource_preview:{...p.resource_preview,bound_extraction:mappedBinding}},raw);
}
function parseV9(p:Record<string,unknown>,raw:Record<string,unknown>){
 const b=p.binding,e=p.extraction;
 requireValue(object(b)&&object(e)&&p.extract_protocol===SEMANTIC_V9&&e.protocol===SEMANTIC_V9&&b.protocol===SEMANTIC_V9&&semanticDigest(p.semantic_contract_digest)&&same(b.original_wire,e)&&b.role_policy==='configuration-request-is-unverified-role-claim-v1'&&b.object_key_policy==='canonical-json-object-keys-before-expansion-v1'&&b.contract_revision===2&&b.derived_v8_is_model_output===false&&semanticDigest(b.derived_v8_wire_digest),'配置请求语义角色版本或派生来源不可核验。');
 const derived=JSON.parse(canonical({...e,protocol:SEMANTIC_V8})) as Record<string,unknown>;
 requireValue(same(derived,b.derived_v8_wire)&&object(p.resource_preview)&&same(p.resource_preview.bound_extraction,b),'配置语义派生不得改写模式、角色、原文或授权。');
 const mappedBinding={...b,protocol:SEMANTIC_V8,original_wire:derived};
 parseV8({...p,extract_protocol:SEMANTIC_V8,extraction:derived,binding:mappedBinding,resource_preview:{...p.resource_preview,bound_extraction:mappedBinding}},raw);
}
export function semanticCurrentResource(preview:SemanticPreview|null){return preview&&[SEMANTIC_V7,SEMANTIC_V8,SEMANTIC_V9].includes(String(preview.extract_protocol))&&object(preview.binding)&&object(preview.binding.current_resource)?preview.binding.current_resource:null;}
export function semanticRevisionLabel(item:SemanticRevisionEvidence){return item.change_kind==='select_resource'?'选择当前授权资源':item.change_kind==='template_pending'?'建议采用运行模板（待单独确认）':item.change_kind==='keep'?'明确保留当前基线':item.change_kind==='replace'?'明确更正已有字段':'原文设置';}
export function semanticRevisionEvidence(preview:SemanticPreview|null):SemanticRevisionEvidence[]{return isManagedSemantic(preview?.extract_protocol)&&object(preview.binding)&&Array.isArray(preview.binding.revision_evidence)?preview.binding.revision_evidence as SemanticRevisionEvidence[]:[];}
export function parseSemanticTurn(raw:unknown,target:SemanticTarget):SemanticTurn{
 requireValue(object(raw)&&typeof raw.id==='string'&&!!raw.id&&typeof raw.request_id==='string'&&!!raw.request_id&&typeof raw.state==='string'&&['planning','completed','unknown','cancelled','failed'].includes(raw.state)&&object(raw.input)&&(raw.result===null||object(raw.result)),'原语义请求回执不可核验。');
 requireValue(semanticDigest(raw.input_digest)&&raw.input.request_id===raw.request_id&&typeof raw.input.message==='string'&&raw.input.semantic_protocol===SEMANTIC_PROTOCOL,'原语义请求来源不可核验。');
 let preview:SemanticPreview|null=null;
 if(raw.semantic_preview!==null&&raw.semantic_preview!==undefined){
  const p=raw.semantic_preview;requireValue(object(p)&&p.protocol===SEMANTIC_PROTOCOL&&semanticDigest(p.preview_digest)&&semanticDigest(p.candidate_digest)&&object(p.source_bundle)&&object(p.source_bundle.scope)&&p.source_bundle.current_turn_id===raw.id,'原语义预览来源不可核验。');
  const s=p.source_bundle.scope;requireValue(s.session_id===target.sessionId&&s.agent_id===target.agentId&&s.version===target.version&&s.tenant_id===target.operator.tenant&&s.user_id===target.operator.user&&(raw.state!=='planning'||s.agent_revision===target.expectedRevision),'语义预览身份、目标或草稿版本已变化。');
  requireValue(p.human_intent_confirmed===false&&p.saveable===false&&p.authorizes_actions===false,'未确认语义预览被错误标为可保存。');
  const extractionProtocol=object(p.extraction)?p.extraction.protocol:undefined;
  if(raw.input.semantic_extract_protocol!==undefined)requireValue(raw.input.semantic_extract_protocol===extractionProtocol,'持久语义版本与原提取结果不一致。');
  if(extractionProtocol===SEMANTIC_V9){parseV9(p,raw);
  }else if(extractionProtocol===SEMANTIC_V8){parseV8(p,raw);
  }else if(extractionProtocol===SEMANTIC_V7){parseV7(p,raw);
  }else if(extractionProtocol===SEMANTIC_V6){parseV6(p,raw);
  }else if(extractionProtocol===SEMANTIC_V5){parseV5(p,raw);
  }else if(extractionProtocol==='builder-semantic-extract-v4'){
   requireValue(p.extract_protocol==='builder-semantic-extract-v4'&&semanticDigest(p.semantic_contract_digest)&&object(p.binding)&&p.binding.protocol==='builder-semantic-extract-v4'&&p.binding.derived_values_are_model_output===false&&p.binding.postprocessing_repair===false&&semanticDigest(p.binding.lowering_contract_digest)&&object(p.binding.original_wire)&&p.binding.original_wire.protocol==='builder-semantic-extract-v4'&&Array.isArray(p.binding.original_wire.fields),'原文引用解析版本或派生来源不可核验。');
  }else requireValue((extractionProtocol===undefined||extractionProtocol==='builder-semantic-extract-v3')&&(p.extract_protocol===undefined||p.extract_protocol==='builder-semantic-extract-v3'),'语义解析版本不支持。');
  if(p.raw_candidate!==null)semanticDraft(p.raw_candidate);if(p.candidate!==null)semanticDraft(p.candidate);
  requireValue(Array.isArray(p.template_additions)&&p.template_additions.every(a=>object(a)&&Array.isArray(a.path)&&a.path.length===2&&a.path[0]==='config'&&typeof a.path[1]==='string'&&a.source==='fresh_verified_local_profile'&&'value'in a),'模板新增项来源不可核验。');
  requireValue(p.template_additions.length?semanticDigest(p.template_profile_digest):p.template_profile_digest===null,'模板来源摘要不可核验。');
  requireValue(p.next_step==='clarify'||p.next_step==='explicit_human_intent_confirmation','语义下一步不支持。');
  requireValue(p.candidate===null||p.next_step==='explicit_human_intent_confirmation','配置与人工确认状态不一致。');preview=p as SemanticPreview;
 }
 const parsed={...raw,semantic_preview:preview} as SemanticTurn;
 if(parsed.state==='cancelled'&&isManagedSemantic(parsed.input.semantic_extract_protocol)){if(parsed.input.startup_zero_dispatch_v1!==undefined)semanticStartupZeroDispatchInfo(parsed,target);semanticLogicalCancelInfo(parsed);}
 return parsed;
}
export function parseSemanticHistory(raw:unknown,target:SemanticTarget){
 requireValue(object(raw)&&raw.protocol===SEMANTIC_PROTOCOL&&raw.complete===true&&object(raw.session)&&raw.session.id===target.sessionId&&raw.session.agent_id===target.agentId&&raw.session.version===target.version&&Number.isSafeInteger(raw.session.revision)&&Number(raw.session.revision)>=1&&(raw.session.pending_action_id===null||typeof raw.session.pending_action_id==='string'&&!!raw.session.pending_action_id)&&Array.isArray(raw.turns)&&raw.turns.length<=64,'会话语义历史不可核验。');
 const rows=raw.turns as unknown[];requireValue(rows.every(r=>object(r)&&object(r.input)&&typeof r.state==='string'),'会话历史记录不完整。');
 const turns=rows.filter(r=>object(r)&&object(r.input)&&r.input.semantic_protocol===SEMANTIC_PROTOCOL).map(r=>parseSemanticTurn(r,target));
 requireValue(new Set(turns.map(r=>r.id)).size===turns.length&&new Set(turns.map(r=>r.request_id)).size===turns.length,'原语义请求标识重复。');
 const otherActive=rows.some(r=>object(r)&&object(r.input)&&r.input.semantic_protocol!==SEMANTIC_PROTOCOL&&['planning','unknown'].includes(String(r.state)));
 return {turns,otherActive,pendingActionId:raw.session.pending_action_id,sessionRevision:raw.session.revision as number};
}

// These labels classify persisted evidence; a server fallback is never a model question.
export function semanticClarification(turn:SemanticTurn){
 const extraction=turn.semantic_preview?.extraction;
 const modelQuestion=object(extraction)&&extraction.decision==='clarify'&&typeof extraction.question==='string'&&!!extraction.question.trim()&&extraction.question.length<=1000?extraction.question:null;
 const resource=turn.semantic_preview?.resource_preview;
 const reason=object(resource)&&typeof resource.clarification_reason==='string'?resource.clarification_reason:null;
 const reasons:Record<string,string>={
  explicit_execution_template_configuration_required:'当前执行模板缺少必要配置，请核对单独列出的模板新增项。',
  selected_local_profile_incompatible_configuration:'当前选择与本地文本执行模式不兼容，请明确调整所需能力或执行方式。',
  existing_configuration_requires_explicit_change_confirmation:'已有配置存在变更，需要明确变更范围；当前版本不会自动覆盖原配置。',
 };
 const serviceQuestion=turn.result?.decision==='clarify'&&typeof turn.result.question==='string'&&!!turn.result.question.trim()&&turn.result.question.length<=1000&&turn.result.question!==modelQuestion?turn.result.question:null;
 return {modelQuestion,serviceBlock:reason?(reasons[reason]??'当前资源或配置未通过兼容检查，请重新核对。'):null,serviceQuestion};
}
export function semanticReplyContext(turn:SemanticTurn|null){
 if(!turn||turn.state!=='completed'||turn.result?.decision!=='clarify')return null;
 const clarification=semanticClarification(turn);
 return {turnId:turn.id,requestId:turn.request_id,...clarification};
}

export type SemanticConfirmationResult={protocol:'builder-semantic-managed-result-v1';run_id:string;agent_version:string;phase:'confirmation';session_id:string;turn_id:string;tenant_id:string;subject:string;state:'completed';authorizes_actions:false;result:{protocol:'builder-confirmation-result-consumed-v1';run_id:string;parent_run_id:string;action_id:string;observation_digest:string;saved_revision:number;same_run_resume:false;authorizes_actions:false;executes_actions:false}};
const semanticRunId=(value:unknown):value is string=>typeof value==='string'&&/^run_[a-f0-9]{20,32}$/.test(value);
export function semanticConfirmationTarget(turn:SemanticTurn|null){
 if(!turn||!isManagedSemantic(turn.input.semantic_extract_protocol)||turn.state!=='completed'||turn.result?.decision!=='propose'||typeof turn.result.action_id!=='string'||!turn.result.action_id)return null;
 const original=turn.input.semantic_managed_request_v1;
 if(!object(original)||original.protocol!=='builder-semantic-managed-start-v1'||!semanticRunId(original.run_id))return null;
 return {turnId:turn.id,parentRunId:original.run_id,actionId:turn.result.action_id};
}
export function parseSemanticConfirmationResult(raw:unknown,turn:SemanticTurn,target:SemanticTarget):SemanticConfirmationResult{
 const expected=semanticConfirmationTarget(turn);requireValue(expected&&object(raw)&&raw.protocol==='builder-semantic-managed-result-v1'&&semanticRunId(raw.run_id)&&raw.run_id!==expected.parentRunId&&raw.agent_version===(turn.input.semantic_extract_protocol===SEMANTIC_V9?'semantic-builder-v9-confirmation':turn.input.semantic_extract_protocol===SEMANTIC_V8?'semantic-builder-v8-confirmation':turn.input.semantic_extract_protocol===SEMANTIC_V7?'semantic-builder-v7-confirmation':turn.input.semantic_extract_protocol===SEMANTIC_V6?'semantic-builder-v6-confirmation':'semantic-builder-v5-confirmation')&&raw.phase==='confirmation'&&raw.session_id===target.sessionId&&raw.turn_id===turn.id&&raw.tenant_id===target.operator.tenant&&raw.subject==='human:'+target.operator.user&&semanticDigest(raw.input_digest)&&raw.state==='completed'&&raw.creates_run===true&&raw.authorizes_actions===false&&object(raw.result),'原保存结果读取回执不可核验。');
 const result=raw.result;requireValue(result.protocol==='builder-confirmation-result-consumed-v1'&&result.run_id===raw.run_id&&result.parent_run_id===expected.parentRunId&&result.action_id===expected.actionId&&semanticDigest(result.observation_digest)&&Number.isSafeInteger(result.saved_revision)&&Number(result.saved_revision)>0&&result.same_run_resume===false&&result.authorizes_actions===false&&result.executes_actions===false,'原保存结果与父子Run或人工动作不一致。');
 return raw as SemanticConfirmationResult;
}
export type SemanticConfirmationRead={protocol:'builder-semantic-confirmation-consumer-read-v1';session_id:string;turn_id:string;state:'not_started'|'unknown'|'completed';result:SemanticConfirmationResult|null;request_issued:boolean;retry_automatically:false};
export function parseSemanticConfirmationRead(raw:unknown,turn:SemanticTurn,target:SemanticTarget):SemanticConfirmationRead{
 requireValue(semanticConfirmationTarget(turn)&&object(raw)&&raw.protocol==='builder-semantic-confirmation-consumer-read-v1'&&raw.session_id===target.sessionId&&raw.turn_id===turn.id&&raw.retry_automatically===false&&['not_started','unknown','completed'].includes(String(raw.state)),'原保存读取状态不可核验。');
 if(raw.state==='not_started')requireValue(raw.request_issued===false&&raw.result===null,'未派发状态不能覆盖已有请求。');
 else if(raw.state==='unknown')requireValue(raw.request_issued===true&&raw.result===null,'原读取未知状态不可核验。');
 else {requireValue(raw.request_issued===true,'完成读取缺少原请求记录。');parseSemanticConfirmationResult(raw.result,turn,target);}
 return raw as SemanticConfirmationRead;
}
export function reconcileSemanticConfirmationRead(previous:{state:string;request_issued:boolean}|undefined,next:SemanticConfirmationRead):SemanticConfirmationRead{
 // A local dispatch/timeout cannot become retryable just because a later read says absent.
 if(previous?.request_issued&&next.state==='not_started')return {...next,state:'unknown',request_issued:true};
 return next;
}
function semanticStartupZeroDispatchInfo(turn:SemanticTurn,target?:SemanticTarget){
 const input=turn.input,result=turn.result,marker=input.startup_zero_dispatch_v1,scope=input.source_scope;
 requireValue(isManagedSemantic(input.semantic_extract_protocol)&&turn.state==='cancelled'&&object(marker)&&exactKeys(marker,['protocol','request_id','source_input_digest'])&&marker.protocol==='builder-semantic-startup-zero-dispatch-v1'&&typeof marker.request_id==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(marker.request_id)&&turn.request_id==='start-'+marker.request_id&&input.request_id===turn.request_id&&marker.source_input_digest===turn.input_digest&&semanticDigest(turn.input_digest),'派发前取消缺少原启动专属证明。');
 requireValue(input.baseline===null&&input.expected_revision===0&&input.semantic_managed_request_v1===undefined&&input.semantic_managed_parent_v1===undefined&&input.semantic_preview_v1===undefined&&turn.semantic_preview===null&&object(scope)&&typeof scope.tenant_id==='string'&&typeof scope.user_id==='string'&&typeof scope.session_id==='string'&&/^[a-f0-9]{64}$/.test(scope.session_id)&&scope.agent_id==='agent-'+scope.session_id.slice(0,32)&&scope.version==='1'&&scope.agent_revision===0&&Number.isSafeInteger(scope.session_revision)&&Number(scope.session_revision)>0&&scope.baseline_digest==='74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b','派发前取消原始来源或目标不可核验。');
 if(target)requireValue(scope.tenant_id===target.operator.tenant&&scope.user_id===target.operator.user&&scope.session_id===target.sessionId&&scope.agent_id===target.agentId&&scope.version===target.version,'派发前取消来源不属于当前会话。');
 requireValue(object(result)&&result.decision==='cancelled'&&result.logical_only===true&&result.physical_stop_verified===false&&result.creates_run===false&&result.runtime_run_id===null&&result.runtime_admission_status==='not_dispatched','派发前取消范围不可核验。');
 return {isV5:true,runtimeRunId:null,runtimeAdmissionStatus:'not_dispatched' as const};
}
export function semanticLogicalCancelInfo(turn:SemanticTurn){
 requireValue(turn.state==='cancelled'&&turn.result?.logical_only===true&&turn.result.physical_stop_verified===false,'原请求逻辑取消范围不可核验。');
 const result=turn.result,isV5=isManagedSemantic(turn.input.semantic_extract_protocol);
 if(isV5&&turn.input.startup_zero_dispatch_v1!==undefined)return semanticStartupZeroDispatchInfo(turn);
 if(isV5){
  const original=turn.input.semantic_managed_request_v1;
  if(original!==undefined&&original!==null)requireValue(object(original)&&original.protocol==='builder-semantic-managed-start-v1'&&semanticRunId(original.run_id),'原受管Runtime请求标识不可核验。');
  const recorded=object(original)?original.run_id:null;
  requireValue(result.creates_run===true&&result.runtime_admission_status==='unknown'&&(result.runtime_run_id===null||semanticRunId(result.runtime_run_id))&&result.runtime_run_id===(recorded??null),'原受管Runtime取消范围不可核验。');
  return {isV5:true,runtimeRunId:result.runtime_run_id as string|null,runtimeAdmissionStatus:'unknown' as const};
 }
 requireValue(result.creates_run===false,'旧语义请求不能声称取消了受管Run。');
 return {isV5:false,runtimeRunId:null,runtimeAdmissionStatus:null};
}
export function parseSemanticLogicalCancel(raw:unknown,original:SemanticTurn,target:SemanticTarget){
 const cancelled=parseSemanticTurn(raw,target);
 requireValue(cancelled.id===original.id&&cancelled.request_id===original.request_id&&cancelled.input_digest===original.input_digest&&cancelled.input.semantic_extract_protocol===original.input.semantic_extract_protocol,'原逻辑取消与请求版本不一致。');
 semanticLogicalCancelInfo(cancelled);return cancelled;
}
// End only the browser's wait. Original request ownership/sequence and server state stay intact.
export function abortSemanticLocalWait(controller:AbortController|null,busy:boolean){
 if(!busy||!controller||controller.signal.aborted)return false;
 controller.abort();return true;
}
