<script setup lang="ts">
import {computed} from "vue";
import {orderAmountCompareResults} from "../order-amount-compare-result";
const props=defineProps<{events:{seq:number;type:string;payload:Record<string,unknown>}[]}>();
const results=computed(()=>orderAmountCompareResults(props.events));
const amount=(value:string|null)=>value===null?"未知":value;
const signed=(value:string|null)=>value!==null&&value!=="0"&&!value.startsWith("-")?`+${value}`:amount(value);
</script>
<template>
 <section v-for="row in results" :key="row.seq" aria-label="订单金额双窗对比结果">
  <h4>已完成订单金额双窗口对比</h4>
  <p>创建时间：基准 [{{row.value.baseline_since}}, {{row.value.baseline_until}})；当前 [{{row.value.current_since}}, {{row.value.current_until}})。读取时已完成状态，非历史快照。</p>
  <p>视图 {{row.value.view_version}} · 策略 {{row.value.policy_version}}</p>
  <p v-if="!row.value.complete" role="alert">金额对比不可用：{{row.value.reason}}；两窗均未知，不展示部分金额、不补0。</p>
  <template v-else>
   <table aria-label="订单双窗金额数据"><thead><tr><th>币种</th><th>有效金额条数/已完成订单（基准；当前）</th><th>基准金额（最小单位）</th><th>当前金额（最小单位）</th><th>差值（当前－基准）</th><th>相对变化（精确差值/基准）</th></tr></thead>
    <tbody><tr v-for="group in row.value.groups" :key="group.currency"><td>{{group.currency}}</td><td>{{group.baseline_valid}}/{{group.baseline_count}}；{{group.current_valid}}/{{group.current_count}}</td><td>{{amount(group.baseline_minor)}}</td><td>{{amount(group.current_minor)}}</td><td>{{signed(group.delta_minor)}}</td><td>{{group.relative_denominator===null?'未知':`${group.relative_numerator} / ${group.relative_denominator}`}}</td></tr></tbody>
   </table>
   <p v-for="group in row.value.groups" :key="group.currency">{{group.currency}}：{{!group.amount_complete?group.reason:group.baseline_minor==='0'?'基准金额为0，相对变化未知；真实金额和差值保留。':'两窗金额完整，差值与分数均为精确值。'}}</p>
  </template>
  <p>CNY/USD分别比较，100最小单位=1主单位。不换汇、不跨币种合计；不是收入、实收或利润。同一授权来源，返回前二次核验，不承诺事务快照。</p>
 </section>
</template>
