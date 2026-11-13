<script setup lang="ts">
import {onBeforeUnmount,ref,watch} from "vue";
const props=defineProps<{channel:"user"|"node"|"observe"|"owner"|"feedback"}>(),emit=defineEmits<{apply:[token:string];invalidate:[]}>();
const actor=ref("alice"),ready=ref(false),message=ref(""),busy=ref(false);
let tokens:Record<string,string>={},expires=0,epoch=0,controller:AbortController|null=null,timer:ReturnType<typeof setTimeout>|undefined;
watch(actor,()=>emit("invalidate"));
const local=import.meta.env.VITE_ISOLATED_DEMO==='1';
async function load(){emit("invalidate");const current=++epoch;controller?.abort();controller=new AbortController();clearTimeout(timer);tokens={};ready.value=false;busy.value=true;
 try{
  if(location.hostname!=="127.0.0.1"||import.meta.env.VITE_ISOLATED_DEMO!=="1")throw new Error("仅本机合成环境提供测试身份");
  const response=await fetch('/__demo/info',{cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal});if(!response.ok)throw new Error("测试身份不可用");
  const body=await response.json(),source=body[props.channel==='user'?'tokens':props.channel+'_tokens'],until=Date.parse(body.expires_at);
  if(current!==epoch)return;
  if(!Number.isFinite(until)||until<=Date.now()||until-Date.now()>1800000||!source||typeof source.alice!=="string"||!source.alice||source.alice.length>16384)throw new Error("本轮未启用此角色的有效测试身份");
  tokens={alice:source.alice,...(typeof source.bob==='string'&&source.bob?{bob:source.bob}:{})};expires=until;ready.value=true;message.value="已加载本轮测试身份；点击应用才交给当前页面，不自动执行操作。";
  timer=setTimeout(()=>{tokens={};ready.value=false;emit('invalidate');message.value="测试身份已到期，已清空。";},expires-Date.now());
 }catch(error){if(current===epoch)message.value=error instanceof Error?error.message:"身份不可用";}finally{if(current===epoch)busy.value=false;}}
function apply(){if(ready.value&&Date.now()<expires&&tokens[actor.value]){emit('apply',tokens[actor.value]!);message.value="已显式应用所选测试身份；权限仍由服务端核验。";}else message.value="请先加载有效的测试身份。";}
onBeforeUnmount(()=>{epoch++;controller?.abort();tokens={};clearTimeout(timer);});
</script>
<template><section v-if="local" aria-label="本机角色身份"><p>本机合成角色 · {{channel}}（仅当前页面内存）</p><button type="button" :disabled="busy" @click="load">加载本页测试身份</button><label>本页测试主体<select aria-label="本页测试主体" v-model="actor"><option value="alice">Alice</option><option value="bob">Bob</option></select></label><button type="button" :disabled="!ready" @click="apply">应用本页测试身份</button><p role="status">{{message}}</p></section></template>
