/** Owned loopback fixture: real migrations and signed synthetic identities; no paid models. */
import {spawn} from 'node:child_process';
import {mkdtemp,readFile,writeFile,rm,mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {setTimeout as sleep} from 'node:timers/promises';
const root=resolve(fileURLToPath(new URL('..',import.meta.url))),temporary=await mkdtemp(join(tmpdir(),'r2-governed-draft-'));
const metadata=join(temporary,'fixture.json'),output=resolve(process.env.R2_GOVERNED_DRAFT_INFO||join(temporary,'ready.json'));
const require=createRequire(join(root,'apps/console-web/package.json'));
const {createServer}=await import(require.resolve('vite'));const {default:vue}=await import(require.resolve('@vitejs/plugin-vue'));
let fixture,server,stopped=false,log='',resolveStop;
const stop=new Promise(resolve=>resolveStop=resolve);
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>{stopped=true;resolveStop();});
try{
 await rm(output,{force:true});
 fixture=spawn(join(root,'.venv/bin/python'),['scripts/verify_s12_workbench.py','--serve','--browser-info',metadata,'--r2-console','--r2-next','--console-closeout','--r2-mainline','--r2-rag','--r2-rag-neural','--r2-rag-generative','--r2-rag-faithfulness','--r2-isolated-quality','--r2-governed-draft'],{cwd:root,env:{PATH:process.env.PATH,HOME:process.env.HOME,TMPDIR:process.env.TMPDIR,LANG:'en_US.UTF-8',RUNTIME_RAG_MODEL_ROOT:resolve(process.env.RUNTIME_RAG_MODEL_ROOT||join(root,'.local/rag-models')),RUNTIME_RAG_GENERATIVE_ROOT:resolve(process.env.RUNTIME_RAG_GENERATIVE_ROOT||join(root,'.local/rag-models/generator')),RUNTIME_RAG_SEMANTIC_ROOT:resolve(process.env.RUNTIME_RAG_SEMANTIC_ROOT||join(root,'.local/rag-models/semantic'))},stdio:['ignore','pipe','pipe']});
 for(const stream of [fixture.stdout,fixture.stderr])stream.on('data',data=>{log+=data.toString();});
 const deadline=Date.now()+60000;let info;
 while(Date.now()<deadline&&!stopped){if(fixture.exitCode!==null)throw new Error('fixture failed: '+log);try{info=JSON.parse(await readFile(metadata,'utf8'));break;}catch{}await sleep(100);}
 if(!info)throw new Error('fixture startup unavailable: '+log);
 if(info.mainline_profile?.gate!=='formal'||info.mainline_profile?.enabled!==true||info.mainline_profile?.synthetic_rag!==true||info.mainline_profile?.pretrained_rag!==true||info.mainline_profile?.generative_rag!==true||info.mainline_profile?.faithfulness_rag!==true||info.mainline_profile?.isolated_quality!==true||info.mainline_profile?.governed_draft!==true)throw new Error('formal mainline profile was not activated');
 for(const key of ['runtime','console'])if(new URL(info[key]).hostname!=='127.0.0.1')throw new Error('non-loopback target refused');
 server=await createServer({configFile:false,envDir:temporary,cacheDir:join(temporary,'vite-cache'),root:join(root,'apps/console-web'),plugins:[vue()],server:{host:'127.0.0.1',port:0,proxy:{'/v1':info.runtime,'/admin':info.runtime,'/console':{target:info.console,rewrite:path=>path.replace(/^\/console/,'')}}}});
 await new Promise((resolve,reject)=>{server.httpServer.once('error',reject);server.httpServer.listen(0,'127.0.0.1',resolve);});
 const url='http://127.0.0.1:'+server.httpServer.address().port;
 await mkdir(resolve(output,'..'),{recursive:true});
 await writeFile(output,JSON.stringify({...info,url,owner_pid:process.pid,temporary},null,2)+'\n',{mode:0o600});
 console.log('R2_GOVERNED_DRAFT_READY '+url+' metadata='+output);
 fixture.once('exit',()=>{if(!stopped){console.error('fixture stopped unexpectedly');process.exitCode=1;resolveStop();}});
 const lifetime=setTimeout(()=>{console.log('fixture lifetime expired');resolveStop();},25*60*1000);
 await stop;clearTimeout(lifetime);
} catch(error){console.error(error.message);process.exitCode=1;}
finally{
 await server?.close();
 if(fixture&&fixture.exitCode===null){fixture.kill('SIGINT');const deadline=Date.now()+15000;while(fixture.exitCode===null&&fixture.signalCode===null&&Date.now()<deadline)await sleep(100);if(fixture.exitCode===null&&fixture.signalCode===null)fixture.kill('SIGTERM');}
 await rm(output,{force:true});
 await rm(temporary,{recursive:true,force:true});console.log('R2_GOVERNED_DRAFT_CLEANUP owned services stopped');
}
