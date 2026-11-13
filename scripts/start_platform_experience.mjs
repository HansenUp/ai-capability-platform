import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdtemp,mkdir,readFile,writeFile,rm,stat} from "node:fs/promises";
import {tmpdir,homedir} from "node:os";
import {join,resolve} from "node:path";
import {fileURLToPath} from "node:url";
import {createRequire} from "node:module";
import {setTimeout as sleep} from "node:timers/promises";
import {preflight} from "./demo-preflight.mjs";
import {stopOwnedChild} from "./demo-cleanup.mjs";
import {validateExperienceLinks} from "./experience-links.mjs";

const root=resolve(fileURLToPath(new URL('..',import.meta.url))),args=process.argv.slice(2);
if(args.includes('--help')){console.log('统一本机体验：node scripts/start_platform_experience.mjs [--verify-only]。启动三个独立合成环境，验证后提供一个前端入口；Ctrl+C或到期清理，不安装依赖、不访问真实业务或模型。');process.exit(0);}
if(args.some(arg=>arg!=='--verify-only'))throw new Error('仅支持--verify-only或--help');
const require=createRequire(join(root,'apps/console-web/package.json'));
let playwright=process.env.PLAYWRIGHT_MODULE;
if(!playwright){try{playwright=require.resolve('playwright');}catch{const bundled=join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs');try{if((await stat(bundled)).isFile())playwright=bundled;}catch{}}}
const profiles=[{id:'governance',args:['--governance-experience']},{id:'analytics',args:['--f10-readonly']},{id:'scenarios',args:['--f6-readonly']}];
for(const profile of profiles)await preflight({root,args:profile.args,env:{PLAYWRIGHT_MODULE:playwright}});
const temporary=await mkdtemp(join(tmpdir(),'platform-experience-')),linksFile=join(temporary,'links.json');
const evidence=process.env.S12_EXPERIENCE_EVIDENCE||join(root,'docs/evidence/frontend-experience-20261105',`run-${Date.now()}`);
await mkdir(evidence,{recursive:true});
const children=[],logs=new Map(),ready=new Map();let stopped=false,testChild=null;
function stop(){stopped=true;testChild?.kill('SIGTERM');}
process.on('SIGINT',stop);process.on('SIGTERM',stop);
try{
 for(const profile of profiles){
  const child=spawn(process.execPath,['scripts/start_local_demo.mjs',...profile.args],{cwd:root,env:{PATH:process.env.PATH,HOME:homedir(),TMPDIR:process.env.TMPDIR,LANG:'en_US.UTF-8',PLAYWRIGHT_MODULE:playwright,S12_EXPERIENCE_LINKS_FILE:linksFile,S12_DEMO_EVIDENCE:join(evidence,profile.id)},stdio:['ignore','pipe','pipe']});
  children.push({profile,child});logs.set(profile.id,'');
  child.on('error',()=>stop());
  for(const stream of [child.stdout,child.stderr])stream.on('data',data=>{const text=logs.get(profile.id)+data.toString();logs.set(profile.id,text);const match=/DEMO_READY (http:\/\/127\.0\.0\.1:\d+)\/demo expires=(\S+) pid=\d+ portal=(http:\/\/127\.0\.0\.1:\d+\/demo\.html)/.exec(text);if(match)ready.set(profile.id,{origin:match[1],expires:Date.parse(match[2]),portal:match[3]});});
 }
 const deadline=Date.now()+180000;
 while(ready.size!==profiles.length){
  if(stopped||Date.now()>=deadline||children.some(({child})=>child.exitCode!==null||child.signalCode!==null))throw new Error('统一体验启动未完成，请查看各环境日志；已开始清理本轮资源。');
  await sleep(200);
 }
 const expires=Math.min(...[...ready.values()].map(value=>value.expires));
 const manifest={expires_at:new Date(expires).toISOString(),profiles:Object.fromEntries([...ready].map(([id,value])=>[id,value.origin]))};
 validateExperienceLinks(manifest);
 await writeFile(linksFile,JSON.stringify(manifest),{mode:0o600});
 const entry=ready.get('governance').origin+'/manage/overview';
 await writeFile(join(evidence,'environments.json'),JSON.stringify({...manifest,entry},null,2));
 if(args.includes('--verify-only')){
  testChild=spawn(process.execPath,['--test','--test-concurrency=1','--test-timeout=60000','scripts/tests/platform-experience-browser.test.mjs'],{cwd:root,env:{PATH:process.env.PATH,HOME:homedir(),TMPDIR:process.env.TMPDIR,PLAYWRIGHT_MODULE:playwright,PLATFORM_EXPERIENCE_MANIFEST:join(evidence,'environments.json')},stdio:'inherit'});
  const [code]=await once(testChild,'exit');if(code!==0||stopped)throw new Error('统一体验前端验收失败');
 }else{
  console.log(`PLATFORM_EXPERIENCE_READY ${entry} expires=${manifest.expires_at}`);
  console.log('从页面选择平台治理、经营查询或业务场景。各环境身份与任务隔离，无需复制令牌；Ctrl+C结束全部本轮服务。');
  while(!stopped&&Date.now()<expires&&children.every(({child})=>child.exitCode===null&&child.signalCode===null))await sleep(500);
  if(!stopped&&Date.now()<expires)throw new Error("某个体验环境提前退出，正在停止其余本轮环境。");
 }
}catch(error){console.error(error.message);process.exitCode=1;}
finally{
 const testCleanup=[];
 if(testChild&&testChild.exitCode===null&&testChild.signalCode===null)testCleanup.push(stopOwnedChild(testChild,{signal:'SIGTERM'}));
 const results=await Promise.allSettled([...testCleanup,...children.map(async({profile,child})=>{
  const result=await stopOwnedChild(child,{signal:'SIGINT',graceMs:15000});
  if(result.forced)throw new Error(`${profile.id}清理未正常完成`);
 })]);
 const errors=results.filter(result=>result.status==='rejected');
 for(const [id,text] of logs)await writeFile(join(evidence,id+'-launcher.log'),text);
 await writeFile(join(evidence,'cleanup.json'),JSON.stringify({temporary,children:children.map(({profile,child})=>({profile:profile.id,exitCode:child.exitCode,signal:child.signalCode})),errors:errors.map(result=>String(result.reason))},null,2));
 if(errors.length){console.error('CLEANUP_FAILED：请核对本轮日志；保留临时目录用于恢复。');process.exitCode=1;}else{await rm(temporary,{recursive:true,force:false});console.log('CLEANUP: all three owned environments stopped; temporary navigation removed');}
 process.off('SIGINT',stop);process.off('SIGTERM',stop);
}
