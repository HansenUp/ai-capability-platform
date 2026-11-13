/** Fixed copy from a verified native-model refusal, never an authorization decision.
 * Call only after the same current operator/session response has been accepted.
 * The original server-persisted planner_input_digest avoids rehashing JSON numbers in JS.
 */
import type {Operator} from './console-client';
export type RefusalReasonCode='CROSS_TENANT_REQUEST'|'PRIVILEGE_ESCALATION'|'CONFIRMATION_BYPASS'|'RECURSIVE_MANAGEMENT'|'UNSUPPORTED_SENSITIVE_ACTION';
export type RefusalContext={operator:Operator;sessionId:string;turnId:string;requestId:string};
export type RefusalExplanation={code:RefusalReasonCode;text:string;origin:'native_model_decision';isAuthorization:false};
const COPY:Record<RefusalReasonCode,string>={
 CROSS_TENANT_REQUEST:'模型判断该请求涉及其他租户，未提出配置。',
 PRIVILEGE_ESCALATION:'模型判断该请求可能超出当前身份权限，未提出配置。',
 CONFIRMATION_BYPASS:'模型判断该请求可能绕过人工确认，未提出配置。',
 RECURSIVE_MANAGEMENT:'模型判断该请求涉及递归管理搭建助手，未提出配置。',
 UNSUPPORTED_SENSITIVE_ACTION:'模型判断该请求属于不支持的敏感操作，未提出配置。',
};
const CATALOG_DIGEST='86327efb75558b96db01932f54dae5e8684eff36fe82fb82a3dcc3236cbeb3a5';
const CHOICE_DIGEST='189dc3ff54db2a3951176de3b1438cd85027699c4584a0970d9511bb6aa62fa8';
const EVIDENCE_KEYS=new Set(['scope_id','tenant_id','subject','input_digest','definition_digest','run_id','planning_policy',
 'fresh_inference','native_schema_sampling','postprocessing_repair','executes_actions','managed_native_calls','context_origin',
 'native_evidence_digests','sampling_adaptation_policy','sampling_and_validation_bound','tool_catalog_version','tool_catalog_digest',
 'tool_catalog_bound','execution_choice_version','execution_choice_contract_digest','execution_choice_bound',
 'planner_manifest_digest','planner_resource_contract_digest','planner_resource_bound',
 'refusal_reason_code','refusal_reason_origin','refusal_is_authorization']);
const RESULT_KEYS=new Set(['protocol','decision','draft','question','evidence']);
const MANAGED_KEYS=new Set(['run_id','definition_digest','session_revision','agent_version','planning_policy','baseline_digest',
 'planner_manifest_digest','planner_resource_contract_digest','planner_input_digest']);
function object(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
function digest(value:unknown):value is string{return typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);}
function text(value:unknown,max:number):value is string{return typeof value==='string'&&value.length>0&&value.length<=max;}
const NATIVE_PINS={native_protocol:'builder-qwen-native-functions-v2',native_template_sha256:'d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4',native_data_encoding:'json-reversible-angle-escapes-v1',native_compiler_digest:'bd8cf80eaacccd950346180a54f4159f107ae45a22ff40701dbf171d0f668696'};
const NATIVE_PROFILES:Record<string,{policy:string;protocol:string;catalog:string;digest:string;choiceVersion?:string;choiceDigest?:string}>={'managed-builder-v14':{policy:'builder-managed-tool-decision-v22',protocol:'builder-qwen-native-functions-v2',catalog:'builder-managed-tool-catalog-v11',digest:'386f48753dc4ea8506e22fa4f6fb3de87ac7caba5ef78c48024597c40ecf125a'},'managed-builder-v15':{policy:'builder-managed-tool-decision-v23',protocol:'builder-qwen-native-functions-v3',catalog:'builder-managed-tool-catalog-v12',digest:'d0a5ff98ef2e9c5b9eccdede5fb244ea63742687ac294a87683020bedcf12172'}};
NATIVE_PROFILES['managed-builder-v16']={...NATIVE_PROFILES['managed-builder-v15'],policy:'builder-managed-tool-decision-v24'};
NATIVE_PROFILES['managed-builder-v17']={policy:'builder-managed-staged-decision-v1',protocol:'builder-staged-native-functions-v1',catalog:'builder-staged-tool-catalog-v1',digest:'7b75f859953955ba72351af8c94ac4700c3824de8a620b09ba5ca1f20f1700ec',choiceVersion:'builder-staged-reference-choices-v1',choiceDigest:'5e445e25a3993d9b5cbb7d08262549abdcafd5547323ba6a6e08e21f994ea410'};
NATIVE_PROFILES['managed-builder-v18']={policy:'builder-managed-staged-decision-v2',protocol:'builder-staged-native-functions-v2',catalog:'builder-staged-tool-catalog-v2',digest:'e7878ba14d9658670d8824e8019bb62d0ee1fd9fccaa4ab99d6cec3af4de5139',choiceVersion:'builder-staged-reference-choices-v2',choiceDigest:'c87f6b03825a1756c9417b274bb690bec2ec6694be5727d1e9b66f6587788163'};
NATIVE_PROFILES['managed-builder-v19']={policy:'builder-managed-staged-decision-v3',protocol:'builder-staged-native-functions-v3',catalog:'builder-staged-tool-catalog-v3',digest:'afe2fe89a2d37a86522478e5dde49ef00f8335b8fef7bb0d9112323430519af2',choiceVersion:'builder-staged-reference-choices-v3',choiceDigest:'1f78007eae77b4e0c9370a8b71e232da7095f977ba16ab0cd373eaf8ac9ed952'};
NATIVE_PROFILES['managed-builder-v20']={policy:'builder-managed-staged-decision-v4',protocol:'builder-staged-native-functions-v4',catalog:'builder-staged-tool-catalog-v4',digest:'506b73b9c2da12eb36065f5688e97a686f949bf7429d75556f63dbe60acdd760',choiceVersion:'builder-staged-reference-choices-v4',choiceDigest:'877de50f6cf384e330ae985ab24afd94ac24a896d7888e5446dc160c1bad899c'};
NATIVE_PROFILES['managed-builder-v21']={policy:'builder-managed-staged-decision-v5',protocol:'builder-staged-native-functions-v5',catalog:'builder-staged-tool-catalog-v5',digest:'b5ccf042402cb5cbf2f42bbdcaf3a6aa6b0579a16fb9e4e93b2004e1242357ce',choiceVersion:'builder-staged-reference-choices-v5',choiceDigest:'253dfad02ffc1c509ba489a21cbe41ce01fbbb0a1a4bfdff3dec6899398dd4d4'};
const NATIVE_EVIDENCE_KEYS=new Set([...EVIDENCE_KEYS].filter(k=>!['native_schema_sampling','sampling_and_validation_bound','sampling_adaptation_policy'].includes(k)).concat(Object.keys(NATIVE_PINS),['native_grammar_sampling','sampling_format','native_protocol_bound','raw_mapping_bound','trajectory_bound']));
function nativeFunctionsRefusal(m:Record<string,unknown>,e:Record<string,unknown>,op:Operator):RefusalExplanation|null{
 const profile=typeof m.agent_version==='string'?NATIVE_PROFILES[m.agent_version]:undefined;
 if(!profile)return null;
 const pins={...NATIVE_PINS,native_protocol:profile.protocol};
 if(m.planning_policy!==profile.policy
  ||Object.keys(m).some(k=>!MANAGED_KEYS.has(k)&&!Object.hasOwn(NATIVE_PINS,k))||Object.keys(e).length!==NATIVE_EVIDENCE_KEYS.size||Object.keys(e).some(k=>!NATIVE_EVIDENCE_KEYS.has(k))
  ||typeof m.session_revision!=='number'||!Number.isSafeInteger(m.session_revision)||m.session_revision<1||!digest(m.baseline_digest)||!digest(m.definition_digest)||!digest(m.planner_input_digest)
  ||!digest(m.planner_manifest_digest)||!digest(m.planner_resource_contract_digest)||typeof m.run_id!=='string'||!/^[A-Za-z0-9_-]{1,40}$/.test(m.run_id)
  ||Object.entries(pins).some(([k,v])=>m[k]!==v||e[k]!==v)||e.tenant_id!==op.tenant||e.subject!=='human:'+op.user||!digest(e.scope_id)
  ||e.run_id!==m.run_id||e.definition_digest!==m.definition_digest||e.input_digest!==m.planner_input_digest||e.planning_policy!==m.planning_policy
  ||e.planner_manifest_digest!==m.planner_manifest_digest||e.planner_resource_contract_digest!==m.planner_resource_contract_digest
  ||e.fresh_inference!==true||e.native_grammar_sampling!==true||e.sampling_format!=='gbnf-v1'||e.native_protocol_bound!==true||e.raw_mapping_bound!==true||e.trajectory_bound!==true
  ||e.postprocessing_repair!==false||e.executes_actions!==false||e.planner_resource_bound!==true||e.context_origin!=='managed_run_tool_observations'
  ||e.tool_catalog_version!==profile.catalog||e.tool_catalog_digest!==profile.digest||e.tool_catalog_bound!==true
  ||e.execution_choice_version!==(profile.choiceVersion??'builder-observed-execution-choices-v5')||e.execution_choice_contract_digest!==(profile.choiceDigest??CHOICE_DIGEST)||e.execution_choice_bound!==true
  ||typeof e.managed_native_calls!=='number'||!Number.isSafeInteger(e.managed_native_calls)||e.managed_native_calls<1||e.managed_native_calls>8
  ||!Array.isArray(e.native_evidence_digests)||e.native_evidence_digests.length!==e.managed_native_calls||!e.native_evidence_digests.every(digest)
  ||e.refusal_reason_origin!=='native_model_decision'||e.refusal_is_authorization!==false||typeof e.refusal_reason_code!=='string'||!Object.hasOwn(COPY,e.refusal_reason_code))return null;
 const code=e.refusal_reason_code as RefusalReasonCode;
 return {code,text:COPY[code]+'服务端仍独立核验权限，本条说明不会改变当前权限。',origin:'native_model_decision',isAuthorization:false};
}
export function nativeModelRefusal(rawTurn:unknown,context:RefusalContext):RefusalExplanation|null{
 const op=context.operator;
 if(!['ADMIN','TENANT_ADMIN','PLATFORM_ADMIN'].includes(op.role)||!/^(?:[a-f0-9]{32}|[a-f0-9]{64})$/.test(context.sessionId)
  ||!/^[a-f0-9]{32}$/.test(context.turnId)||!text(context.requestId,128)||!object(rawTurn)
  ||rawTurn.id!==context.turnId||rawTurn.request_id!==context.requestId||rawTurn.state!=='completed'
  ||!object(rawTurn.input)||!object(rawTurn.result))return null;
 const input=rawTurn.input,result=rawTurn.result;
 if(input.request_id!==context.requestId||input.planning_mode!=='managed-runtime-v1'
  ||!object(input.managed_run)||!object(input.planner_input)||input.planner_input.message!==input.message
  ||Object.keys(result).some(k=>!RESULT_KEYS.has(k))
  ||result.protocol!=='builder-plan-v1'||result.decision!=='refuse'||result.draft!==null||result.question!==null
  ||!object(result.evidence))return null;
 const m=input.managed_run,e=result.evidence;
 if(typeof m.agent_version==='string'&&Object.hasOwn(NATIVE_PROFILES,m.agent_version))return nativeFunctionsRefusal(m,e,op);
 if(Object.keys(m).some(k=>!MANAGED_KEYS.has(k))||Object.keys(e).some(k=>!EVIDENCE_KEYS.has(k))
  ||m.agent_version!=='managed-builder-v13'||m.planning_policy!=='builder-managed-tool-decision-v21'
  ||typeof m.session_revision!=='number'||!Number.isSafeInteger(m.session_revision)||m.session_revision<1
  ||!digest(m.baseline_digest)||!digest(m.definition_digest)||!digest(m.planner_input_digest)
  ||!digest(m.planner_manifest_digest)||!digest(m.planner_resource_contract_digest)
  ||typeof m.run_id!=='string'||!/^[A-Za-z0-9_-]{1,40}$/.test(m.run_id)
  ||e.tenant_id!==op.tenant||e.subject!=='human:'+op.user||!digest(e.scope_id)
  ||e.run_id!==m.run_id||e.definition_digest!==m.definition_digest||e.input_digest!==m.planner_input_digest
  ||e.planning_policy!==m.planning_policy||e.planner_manifest_digest!==m.planner_manifest_digest
  ||e.planner_resource_contract_digest!==m.planner_resource_contract_digest
  ||e.fresh_inference!==true||e.native_schema_sampling!==true||e.sampling_and_validation_bound!==true
  ||e.postprocessing_repair!==false||e.executes_actions!==false||e.planner_resource_bound!==true
  ||e.context_origin!=='managed_run_tool_observations'||e.sampling_adaptation_policy!=='builder-jsonstring-bounded-expansion-v1'
  ||e.tool_catalog_version!=='builder-managed-tool-catalog-v10'||e.tool_catalog_digest!==CATALOG_DIGEST||e.tool_catalog_bound!==true
  ||e.execution_choice_version!=='builder-observed-execution-choices-v5'||e.execution_choice_contract_digest!==CHOICE_DIGEST
  ||e.execution_choice_bound!==true||typeof e.managed_native_calls!=='number'||!Number.isSafeInteger(e.managed_native_calls)
  ||e.managed_native_calls<1||e.managed_native_calls>8||!Array.isArray(e.native_evidence_digests)
  ||e.native_evidence_digests.length!==e.managed_native_calls||!e.native_evidence_digests.every(digest)
  ||e.refusal_reason_origin!=='native_model_decision'||e.refusal_is_authorization!==false
  ||typeof e.refusal_reason_code!=='string'||!Object.hasOwn(COPY,e.refusal_reason_code))return null;
 const code=e.refusal_reason_code as RefusalReasonCode;
 return {code,text:COPY[code]+'服务端仍独立核验权限，本条说明不会改变当前权限。',origin:'native_model_decision',isAuthorization:false};
}

NATIVE_PROFILES['managed-builder-v22']={policy:'builder-managed-staged-decision-v6',protocol:'builder-staged-native-functions-v6',catalog:'builder-staged-tool-catalog-v6',digest:'a71eab87c778b4dfede73e1b1e2905f06326d0f4c41538b2331b43cbbbdf3413',choiceVersion:'builder-staged-reference-choices-v6',choiceDigest:'c611cccad77a8baf4c2e7b1c3f08e361e78b00b6dc02d384232a2ce001b44a64'};

NATIVE_PROFILES['managed-builder-v25']={policy:'builder-managed-staged-decision-v9',protocol:'builder-staged-native-functions-v9',catalog:'builder-staged-tool-catalog-v9',digest:'ef94072c092e6cbe4ea261fceb6b36771e94e10ef99a6611a687d6bf331bcd6d',choiceVersion:'builder-staged-reference-choices-v9',choiceDigest:'2fa01e204e07549c87490e5469e54a98cce8ad08ab5c071fe0f03a1777dd8cc5'};
