/** Owned loopback fixture: real migrations and signed synthetic identities; no paid models. */
import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {mkdtemp,readFile,writeFile,rm,mkdir,realpath} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,dirname,basename} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {setTimeout as sleep} from 'node:timers/promises';
const requestedLifetime=process.env.R2_FIXTURE_LIFETIME_SECONDS??'1500';
if(!/^[0-9]+$/.test(requestedLifetime)||Number(requestedLifetime)<300||Number(requestedLifetime)>7200)throw new Error('private fixture lifetime must be300..7200 seconds');
const requestedStop=process.env.R2_FIXTURE_STOP_AT;
if(process.env.R2_SECTION48_TOOLS_PROFILE&&!['0','1'].includes(process.env.R2_SECTION48_TOOLS_PROFILE))throw new Error('invalid section48 profile');
if(process.env.R2_SECTION48_TOOLS_PROFILE==='1'&&(process.env.R2_BUILDER_TOOLS_PROFILE!=='1'||!/^section48-[a-z0-9-]{1,54}$/.test(process.env.R2_SECTION48_AGENT_ID??'')))throw new Error('section48 requires signed tools profile and fixed synthetic target');
if(process.env.R2_BUILDER_TOOLS_PROFILE&&!['0','1'].includes(process.env.R2_BUILDER_TOOLS_PROFILE))throw new Error('invalid Builder tools fixture profile');
if(process.env.R2_BUILDER_SKILLS_PROFILE&&!['0','1'].includes(process.env.R2_BUILDER_SKILLS_PROFILE))throw new Error('invalid Builder skills fixture profile');
if(process.env.R2_BUILDER_SKILLS_PROFILE==='1'&&process.env.R2_BUILDER_TOOLS_PROFILE!=='1')throw new Error('Builder skills fixture requires tools profile');
if(process.env.R2_BUILDER_CANCEL_FAULT&&!['0','1'].includes(process.env.R2_BUILDER_CANCEL_FAULT))throw new Error('invalid Builder cancel fault fixture flag');
if(process.env.R2_BUILDER_CANCEL_FAULT==='1'&&(process.env.RUNTIME_BUILDER_MANAGED!=='1'||process.env.BUILDER_MANAGED_RUNTIME!=='1'||process.env.R2_BUILDER_CONVERSATION!=='1'))throw new Error('cancel fault fixture requires explicit managed conversation profile');
const stopAt=requestedStop?Date.parse(requestedStop):Infinity;
if(requestedStop&&!Number.isFinite(stopAt))throw new Error('invalid private fixture stop time');
const expiresAt=Math.min(Date.now()+Number(requestedLifetime)*1000,stopAt);
const leaseSeconds=Math.floor((expiresAt-Date.now())/1000);
if(leaseSeconds<60)throw new Error('private fixture deadline too near');
const syntheticTokenSeconds=Math.max(1800,leaseSeconds+300);
const root=resolve(fileURLToPath(new URL('..',import.meta.url))),temporary=await mkdtemp(join(tmpdir(),'r2-governed-replay-'));
const diagnosticRoot=process.env.RUNTIME_BUILDER_LOCAL_DIAGNOSTICS==='1'?join(await realpath(temporary),'builder-private-diagnostics'):undefined;
if(diagnosticRoot)await mkdir(diagnosticRoot,{mode:0o700});
const metadata=join(temporary,'fixture.json'),output=resolve(process.env.R2_GOVERNED_REPLAY_INFO||join(temporary,'ready.json'));
const require=createRequire(join(root,'apps/console-web/package.json'));
const {createServer}=await import(require.resolve('vite'));const {default:vue}=await import(require.resolve('@vitejs/plugin-vue'));
let fixture,server,info,stopped=false,log='',resolveStop;
const stop=new Promise(resolve=>resolveStop=resolve);
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>{stopped=true;resolveStop();});
try{
 await rm(output,{force:true});
 fixture=spawn(join(root,'.venv/bin/python'),['scripts/verify_s12_workbench.py','--serve','--serve-seconds',String(leaseSeconds+60),'--token-ttl-seconds',String(syntheticTokenSeconds),'--browser-info',metadata,'--r2-console','--r2-next',...(process.env.R2_DISABLE_CONSOLE_CLOSEOUT==='1'?[]:['--console-closeout']),'--r2-mainline','--r2-rag','--r2-rag-neural','--r2-rag-generative','--r2-rag-faithfulness','--r2-isolated-quality','--r2-governed-draft','--r2-governed-replay',...(process.env.R2_BUILDER_CONVERSATION==='1'?['--builder-conversation']:[]),...(process.env.R2_BUILDER_TOOLS_PROFILE==='1'?['--builder-tools-profile']:[]),...(process.env.R2_SECTION48_TOOLS_PROFILE==='1'?['--section48-tools-profile','--section48-tools-agent',process.env.R2_SECTION48_AGENT_ID]:[]),...(process.env.R2_BUILDER_SKILLS_PROFILE==='1'?['--builder-skills-profile']:[])],{cwd:root,env:{PATH:process.env.PATH,HOME:process.env.HOME,TMPDIR:process.env.TMPDIR,LANG:'en_US.UTF-8',...Object.fromEntries(Object.entries(process.env).filter(([key])=>key.startsWith('RUNTIME_EXTERNAL_')||key==='EGRESS_ALLOWLIST')),BUILDER_CONTEXT_PROOF_SECRET:randomBytes(32).toString('hex'),...Object.fromEntries(['CONSOLE_BUILDER_SEMANTIC_VERSION','RUNTIME_BUILDER_SEMANTIC_PROTOCOL','R2_BUILDER_CANCEL_FAULT','BUILDER_MANAGED_RUNTIME','RUNTIME_BUILDER_MANAGED','RUNTIME_BUILDER_MANAGED_DECISION_POLICY','BUILDER_MANAGED_MAX_WALL_SECONDS','RUNTIME_BUILDER_LOCAL_DIAGNOSTICS','RUNTIME_BUILDER_DIAGNOSTIC_DIR','RUNTIME_SELECTED_ADMISSION','CONSOLE_GATEWAY_ADMIN_TOKEN','GATEWAY_ADMIN_TOKEN','SKILL_FS_DIR','CONSOLE_GATEWAY_URL','R2_EGRESS_EXTRA'].filter(key=>process.env[key]!==undefined).map(key=>[key,process.env[key]])),...(process.env.BUILDER_PLANNER_RPC_TIMEOUT_SECONDS?{BUILDER_PLANNER_RPC_TIMEOUT_SECONDS:process.env.BUILDER_PLANNER_RPC_TIMEOUT_SECONDS}:{}),...(process.env.BUILDER_PLANNING_RAG_CONTEXT?{BUILDER_PLANNING_RAG_CONTEXT:process.env.BUILDER_PLANNING_RAG_CONTEXT}:{}),...(process.env.RUNTIME_BUILDER_PLANNING_POLICY?{RUNTIME_BUILDER_PLANNING_POLICY:process.env.RUNTIME_BUILDER_PLANNING_POLICY}:{}),...(process.env.RUNTIME_BUILDER_MODEL?{RUNTIME_BUILDER_MODEL:process.env.RUNTIME_BUILDER_MODEL}:{}),...(process.env.RUNTIME_BUILDER_MODEL_ROOT?{RUNTIME_BUILDER_MODEL_ROOT:process.env.RUNTIME_BUILDER_MODEL_ROOT}:{}),...(diagnosticRoot?{RUNTIME_BUILDER_DIAGNOSTIC_DIR:diagnosticRoot}:{}),RUNTIME_RAG_MODEL_ROOT:resolve(process.env.RUNTIME_RAG_MODEL_ROOT||join(root,'.local/rag-models')),RUNTIME_RAG_GENERATIVE_ROOT:resolve(process.env.RUNTIME_RAG_GENERATIVE_ROOT||join(root,'.local/rag-models/generator')),RUNTIME_RAG_SEMANTIC_ROOT:resolve(process.env.RUNTIME_RAG_SEMANTIC_ROOT||join(root,'.local/rag-models/semantic'))},stdio:['ignore','pipe','pipe']});
 for(const stream of [fixture.stdout,fixture.stderr])stream.on('data',data=>{log+=data.toString();});
 const deadline=Date.now()+60000;
 while(Date.now()<deadline&&!stopped){if(fixture.exitCode!==null)throw new Error('fixture failed: '+log);try{info=JSON.parse(await readFile(metadata,'utf8'));break;}catch{}await sleep(100);}
 if(!info)throw new Error('fixture startup unavailable: '+log);
 if(info.mainline_profile?.gate!=='formal'||info.mainline_profile?.enabled!==true||info.mainline_profile?.synthetic_rag!==true||info.mainline_profile?.pretrained_rag!==true||info.mainline_profile?.generative_rag!==true||info.mainline_profile?.faithfulness_rag!==true||info.mainline_profile?.isolated_quality!==true||info.mainline_profile?.governed_draft!==true||info.mainline_profile?.governed_replay!==true)throw new Error('formal mainline profile was not activated');
 for(const key of ['runtime','console'])if(new URL(info[key]).hostname!=='127.0.0.1')throw new Error('non-loopback target refused');
 const demoInfo={name:'isolated-demo-information',configureServer(vite){vite.middlewares.use(async(request,response,next)=>{
  if((request.url||'').split('?')[0]!=='/__demo/info')return next();
  if(request.method!=='GET'){response.statusCode=405;response.end();return;}
  const origin=request.headers.origin;if(origin&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)){response.statusCode=403;response.end();return;}
  try{const tokens=JSON.parse(await readFile(info.tokens,'utf8'));
   // 演示身份窗口固定 ≤30 分钟（前端按此上限校验）：取令牌到期与 30 分钟两者的较早者。
   const expiry=Math.min(Date.now()+29*60000,(JSON.parse(Buffer.from(String(tokens.alice).split('.')[1],'base64url').toString()).exp||0)*1000);
   response.setHeader('Cache-Control','no-store');response.setHeader('Referrer-Policy','no-referrer');response.setHeader('Content-Type','application/json');
   response.end(JSON.stringify({tokens:{alice:tokens.alice,bob:tokens.bob},expires_at:new Date(expiry).toISOString(),agent:'s12-workbench'}));
  }catch{response.statusCode=503;response.end();}
 });}};
 server=await createServer({configFile:false,envDir:temporary,cacheDir:join(temporary,'vite-cache'),root:join(root,'apps/console-web'),define:{'import.meta.env.VITE_ISOLATED_DEMO':JSON.stringify('1')},plugins:[vue(),demoInfo],server:{host:'127.0.0.1',port:0,proxy:{'/v1':info.runtime,'/admin':info.runtime,'/console':{target:info.console,rewrite:path=>path.replace(/^\/console/,'')}}}});
 await new Promise((resolve,reject)=>{server.httpServer.once('error',reject);server.httpServer.listen(0,'127.0.0.1',resolve);});
 const url='http://127.0.0.1:'+server.httpServer.address().port;
 await mkdir(resolve(output,'..'),{recursive:true});
 await writeFile(output,JSON.stringify({...info,url,...(diagnosticRoot?{private_diagnostics_dir:diagnosticRoot}:{}),owner_pid:process.pid,temporary,lifetime_seconds:leaseSeconds,expires_at:new Date(expiresAt).toISOString()},null,2)+'\n',{mode:0o600});
 console.log('R2_GOVERNED_REPLAY_READY '+url+' metadata='+output);
 fixture.once('exit',()=>{if(!stopped){console.error('fixture stopped unexpectedly');process.exitCode=1;resolveStop();}});
 const lifetime=setTimeout(()=>{console.log('fixture lifetime expired');resolveStop();},Math.max(0,expiresAt-Date.now()));
 await stop;clearTimeout(lifetime);
} catch(error){console.error(error.message);process.exitCode=1;}
finally{
 await server?.close();
 if(fixture&&fixture.exitCode===null){fixture.kill('SIGINT');const deadline=Date.now()+15000;while(fixture.exitCode===null&&fixture.signalCode===null&&Date.now()<deadline)await sleep(100);if(fixture.exitCode===null&&fixture.signalCode===null)fixture.kill('SIGTERM');}
 if(info?.tokens){const owned=dirname(info.tokens);if(basename(owned).startsWith('s12-workbench-')&&owned.startsWith(tmpdir()+'/'))await rm(owned,{recursive:true,force:true});}
 await rm(output,{force:true});
 await rm(temporary,{recursive:true,force:true});console.log('R2_GOVERNED_REPLAY_CLEANUP owned services stopped');
}
