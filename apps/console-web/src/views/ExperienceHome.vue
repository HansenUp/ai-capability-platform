<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from "vue";
import {experienceCatalog,parseExperienceEnvironment,profileNames,type ExperienceEnvironment} from "../experience-catalog";
const search=ref(""),group=ref("全部"),environment=ref<ExperienceEnvironment|null>(null),message=ref("尚未读取本机环境"),busy=ref(false);
const groups=["全部",...new Set(experienceCatalog.map(item=>item.group))];
const visible=computed(()=>experienceCatalog.filter(item=>(group.value==="全部"||item.group===group.value)&&`${item.name}${item.description}`.includes(search.value.trim())));
let generation=0,controller:AbortController|null=null,timer:ReturnType<typeof setTimeout>|undefined;
async function load(){
 const current=++generation;controller?.abort();controller=new AbortController();clearTimeout(timer);environment.value=null;busy.value=true;
 try{
  if(location.hostname!=="127.0.0.1"||import.meta.env.VITE_ISOLATED_DEMO!=="1")throw new Error("请在本机统一体验环境使用；页面目录不代表已启用所有功能。");
  const response=await fetch("/__demo/info",{cache:"no-store",credentials:"omit",redirect:"error",signal:controller.signal});
  if(!response.ok)throw new Error("本机环境信息不可用");
  const value=parseExperienceEnvironment(await response.json());if(current!==generation)return;
  environment.value=value;message.value=`当前：${profileNames[value.profile]}；有效至 ${new Date(value.expiresAt).toLocaleTimeString()}。`;
  timer=setTimeout(()=>{environment.value=null;message.value="本轮环境已到期，请在启动终端核对清理后重新启动。";},value.expiresAt-Date.now());
 }catch(error){if(current===generation)message.value=error instanceof Error?error.message:"环境不可用";}
 finally{if(current===generation)busy.value=false;}
}
onMounted(load);onBeforeUnmount(()=>{generation++;controller?.abort();clearTimeout(timer);});
function target(item:typeof experienceCatalog[number]){return environment.value?.links[item.profile]?environment.value.links[item.profile]+item.route:null;}
</script>
<template>
 <div class="workbench-head"><div class="page-kicker">PLATFORM WORKSPACE</div><h2>平台功能工作台</h2><p>从业务任务进入已实现的功能，完成配置、执行、结果查看与治理。</p><p>当前为本机合成体验。各环境独立保存身份和任务；跨环境跳转不携带令牌、任务正文或操作许可。</p></div>
 <section aria-label="当前体验环境"><p role="status">{{message}}</p><button :disabled="busy" @click="load">刷新环境状态</button><a v-if="environment?.portal" :href="environment.portal" rel="noreferrer">打开当前环境业务门户</a><p v-if="!environment">仍可浏览功能页面；执行前须核对服务配置与本人权限。真实数据、真实账单、正式通知及桌面分发不在此体验范围。</p></section>
 <nav class="workbench-nav" aria-label="功能分类"><button v-for="name in groups" :key="name" :aria-pressed="group===name" @click="group=name">{{name}}</button></nav>
 <label>搜索平台功能<input v-model="search" type="search" placeholder="例如：金额、评测、审批" /></label>
 <p v-if="!visible.length" class="empty-state">没有匹配功能，请调整搜索或分类。</p>
 <div class="experience-grid"><article v-for="item in visible" :key="item.id" class="experience-card">
  <span class="page-kicker">{{item.group}}</span><h3>{{item.name}}</h3><p>{{item.description}}</p><p class="experience-steps">{{item.steps}}</p>
  <span class="badge">{{item.id==='skills'?'需能力网关来源':environment?.profile===item.profile?'当前环境可体验':`需${profileNames[item.profile]}环境`}}</span>
  <a v-if="target(item)" :href="target(item)!" rel="noreferrer">进入{{item.name}}</a><router-link v-else :to="item.route">打开{{item.name}}页面</router-link>
 </article></div>
 <p>功能可见不等于获得权限；未知结果先只读恢复，确认终结回执后由本人收口，不自动重试业务操作。</p>
</template>
