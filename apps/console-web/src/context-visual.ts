import {contextMeterView,contextBudgetView} from './context-meter';
export const contextPartitionLabels:Record<string,string>={system:'系统提示词',skills:'Skill正文',tools:'工具完整Schema',retrieval:'挂载与检索内容',history:'历史消息',memory:'记忆',framing:'消息封装'};
export const contextStatusLabels:Record<string,string>={measured:'实测',estimated:'估算',unknown:'未知'};
/** Independent bars compare observed partitions; they are never shares of total or allocations. */
export function contextVisualView(value:unknown,budget:unknown){
 const meter=contextMeterView(value);if(!meter)return null;
 const configured=contextBudgetView(budget);
 const known=Object.values(meter.partitions).flatMap(part=>part.tokens===null?[]:[part.tokens]);
 const largest=known.length?Math.max(...known):null;
 const rows=Object.entries(contextPartitionLabels).map(([key,label])=>{
  const part=meter.partitions[key],limit=configured?.limits[key]??null;
  return {key,label,...part,limit,barPercent:part.tokens===null||largest===null?null:largest===0?0:part.tokens/largest*100,overLimit:part.tokens!==null&&limit!==null&&part.tokens>limit};
 });
 return {meter,configured,largest,rows,budgetState:budget==null?'unprovided':configured?'valid':'invalid'};
}
