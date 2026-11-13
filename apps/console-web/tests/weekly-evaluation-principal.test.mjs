import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
const source=await readFile(new URL('../src/views/AgentLifecycle.vue',import.meta.url),'utf8');
const pureSource=source.slice(source.indexOf('function parseEvaluationPrincipal('),source.indexOf('const gate ='));
const compiled=ts.transpileModule(pureSource,{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
const {parseEvaluationPrincipal,addEvaluationSubject}=Function(compiled+';return {parseEvaluationPrincipal,addEvaluationSubject};')();
const operator={user:'alice',tenant:'default',role:'ADMIN'},row={agent_id:'agent-one',version:'1',revision:2};
const value={protocol:'builder-evaluation-principal-v1',agent_id:row.agent_id,version:row.version,tenant_id:operator.tenant,user_id:operator.user,subject:'human:verified-runtime-subject',verified:true,source:'runtime-workbench-identity',selection_is_authorization:false};
test('本人候选仅采用当前Runtime已核身份/目标，不从op字符串拼主体',()=>{
 assert.deepEqual(parseEvaluationPrincipal(value,row,operator),value);assert.notEqual(value.subject,'human:'+operator.user);
 for(const change of [{subject:'human:bad\nother'},{subject:'human:bad,other'},{tenant_id:'other'},{user_id:'bob'},{agent_id:'other'},{version:'2'},{verified:false},{source:'browser-op'},{selection_is_authorization:true},{extra:'unsupported'}])assert.throws(()=>parseEvaluationPrincipal({...value,...change},row,operator));
 assert.equal(addEvaluationSubject('human:existing',value.subject),'human:existing\n'+value.subject);assert.equal(addEvaluationSubject(value.subject,value.subject),value.subject);
});
test('实际显式加入handler只填当前页，不调用发布接口',()=>{
 const start=source.indexOf('function applyEvaluationPrincipal()'),end=source.indexOf('async function request<T>',start),method=ts.transpileModule(source.slice(start,end),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
 const selected={value:row},candidate={value:structuredClone(value)},release={allowlist:'human:existing'},notice={value:''},locked={value:false};
 const apply=Function('selected','evaluationPrincipal','release','evaluationPrincipalNotice','locked','evaluationPrincipalIdentityCurrent','parseEvaluationPrincipal','addEvaluationSubject','op',method+';return applyEvaluationPrincipal;')(selected,candidate,release,notice,locked,()=>true,parseEvaluationPrincipal,addEvaluationSubject,operator);
 assert.equal(release.allowlist,'human:existing');apply();assert.equal(release.allowlist,'human:existing\n'+value.subject);assert.match(notice.value,/没有发送发布变更/);
 locked.value=true;release.allowlist='unchanged';apply();assert.equal(release.allowlist,'unchanged');candidate.value={...value,agent_id:'other'};locked.value=false;assert.throws(()=>apply());
});
test('实际读取handler是一次带原令牌GET，立即清令牌、当前scope核验后才显示候选',async()=>{
 const start=source.indexOf('async function readEvaluationPrincipal()'),end=source.indexOf('function applyEvaluationPrincipal()',start),method=ts.transpileModule(source.slice(start,end),{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
 const token={value:'synthetic-once-token'},candidate={value:null},notice={value:''},error={value:''},selected={value:row},network=[];
 const body=`let generation=1,evaluationPrincipalSequence=0,evaluationPrincipalController=null;function clearEvaluationPrincipal(){evaluationPrincipalSequence++;evaluationPrincipalController?.abort();evaluationPrincipalToken.value='';evaluationPrincipal.value=null;evaluationPrincipalError.value='';evaluationPrincipalNotice.value='';}${method};return readEvaluationPrincipal;`;
 const read=Function('selected','locked','evaluationPrincipalToken','evaluationPrincipal','evaluationPrincipalNotice','evaluationPrincipalError','evaluationPrincipalIdentityCurrent','parseEvaluationPrincipal','perform','fetch','window','op',body)(selected,{value:false},token,candidate,notice,error,()=>true,parseEvaluationPrincipal,async action=>action(1),async(url,options)=>{network.push({url,method:options.method,body:options.body,token:options.headers['X-AI-User-Token']});assert.equal(token.value,'');return {ok:true,json:async()=>value};},{setTimeout,clearTimeout},operator);
 await read();assert.equal(network.length,1);assert.equal(network[0].method,'GET');assert.equal(network[0].body,undefined);assert.equal(network[0].token,'synthetic-once-token');assert.match(network[0].url,/evaluation-principal\?agent_id=agent-one&version=1/);assert.equal(candidate.value.subject,value.subject);assert.equal(token.value,'');assert.match(notice.value,/尚未加入白名单/);
});
