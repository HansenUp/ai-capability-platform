<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from "vue";
import Chat from "./Chat.vue";
import {parseScenarioPack} from "../scenario-pack";
import ticket from "../scenarios/ticket-readonly.json?raw";
import sales from "../scenarios/sales-readonly.json?raw";
import orders from "../scenarios/order-metrics.json?raw";
const props=defineProps<{portalTokenProvider?:()=>Promise<string>}>();
const packs=[ticket,sales,orders].map(parseScenarioPack);
const names=[{title:"工单总结",description:"读取合成工单，查看摘要及来源失败处理。",agent:"experience-ticket"},{title:"销售助理",description:"分析本人商机，区分事实、建议、空结果与来源失败。",agent:"experience-sales"},{title:"经营摘要",description:"查看创建窗口订单、当前状态及分币种金额完整性。",agent:"experience-orders"}];
const index=ref(0),caseId=ref("success"),selected=ref<{agent:string;text:string;title:string}|null>(null),enabled=ref(false),message=ref("正在核对场景环境…");
const pack=computed(()=>packs[index.value]!),current=computed(()=>names[index.value]!);
const caseLabels:Record<string,string>={success:"正常业务结果",failure:"来源故障",empty:"无匹配结果",incomplete:"金额缺失"};
let controller:AbortController|null=null,timer:ReturnType<typeof setTimeout>|undefined,closed=false;
onMounted(async()=>{
 try{
  if(location.hostname!=="127.0.0.1"||import.meta.env.VITE_ISOLATED_DEMO!=="1")throw new Error("当前不是本机合成场景环境；请通过平台功能工作台进入三大业务场景环境。");
  controller=new AbortController();const response=await fetch('/__demo/info',{cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal});if(!response.ok)throw new Error("场景环境不可用");
  const info=await response.json(),expires=Date.parse(info.expires_at);if(closed)return;
  if(!info.scenarios?.includes('ticket')||!info.scenarios?.includes('sales')||!info.scenarios?.includes('orders')||!Number.isFinite(expires)||expires<=Date.now()||expires-Date.now()>1800000)throw new Error("本轮未启用三场景；从平台功能工作台切换到三大业务场景环境。");
  enabled.value=true;message.value="三场景已启用，使用固定合成样例；实际执行仍须本人认证与授权。";
  timer=setTimeout(()=>{enabled.value=false;selected.value=null;message.value="场景环境已到期，请重新启动。";},expires-Date.now());
 }catch(error){if(!closed)message.value=error instanceof Error?error.message:"场景未启用";}
});
onBeforeUnmount(()=>{closed=true;controller?.abort();clearTimeout(timer);});
function choose(value:number){index.value=value;caseId.value="success";}
function confirm(){const item=pack.value.cases.find(row=>row.id===caseId.value);if(enabled.value&&item)selected.value={agent:current.value.agent,text:item.message,title:`${current.value.title} · ${caseLabels[item.id]??item.id}`};}
</script>
<template>
 <div class="workbench-head"><h2>业务场景工作台</h2><p>选择场景和合成样例，通过本人身份登记并执行，直接查看真实运行结果。无需导入场景包或手写工具命令。</p><div class="workflow-steps"><span>1 选择场景</span><span>2 核对样例</span><span>3 登记与执行</span><span>4 查看结果并收口</span></div></div>
 <p role="status">{{message}}</p>
 <div class="experience-grid"><article v-for="(item,i) in names" :key="item.agent" class="experience-card" :class="{'is-selected':index===i}"><h3>{{item.title}}</h3><p>{{item.description}}</p><button :aria-pressed="index===i" @click="choose(i)">选择{{item.title}}</button></article></div>
 <section aria-label="业务任务预览"><h3>{{current.title}} · 任务预览</h3><label>业务样例<select aria-label="业务样例" v-model="caseId"><option v-for="item in pack.cases" :key="item.id" :value="item.id">{{caseLabels[item.id]??item.id}}</option></select></label><p>固定只读合成样例；不修改工单、商机或订单。缺失和失败将按实际结果展示，不保证成功摘要。</p><button :disabled="!enabled" @click="confirm">确认业务任务并打开工作台</button></section>
 <section v-if="selected&&enabled" aria-label="业务任务执行"><h3>{{selected.title}}</h3><p>更改上方选择不会覆盖已确认的任务；确认另一任务只切换页面，不解除原主体的未决锁。重载后核对原账本，不自动重发。</p><Chat :key="selected.agent+selected.text" :business-task="selected" :portal-agent="props.portalTokenProvider?selected.agent:undefined" :portal-token-provider="props.portalTokenProvider" /></section>
 <router-link :to="props.portalTokenProvider?'/':'/manage/overview'">返回功能入口</router-link>
</template>
