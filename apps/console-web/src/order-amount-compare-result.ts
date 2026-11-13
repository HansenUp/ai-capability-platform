import {previewOrderAmountCompare} from "./order-amount-compare-query";
import type {OrderCompareRequest} from "./order-compare-query";

type Event={seq:number;type:string;payload:Record<string,unknown>};
export interface AmountComparison {
  currency:"CNY"|"USD"; baseline_count:number; current_count:number; baseline_valid:number; current_valid:number;
  amount_complete:boolean; reason:string|null; baseline_minor:string|null; current_minor:string|null; delta_minor:string|null;
  relative_numerator:string|null; relative_denominator:string|null;
}
export interface AmountCompareResult extends Omit<OrderCompareRequest,"status"> {
  profile:string; status_filter:string; view_version:string; policy_version:string; read_started:string; read_finished:string;
  snapshot_guaranteed:false; complete:boolean; reason:string|null; groups:AmountComparison[]; data_class?:string;
}
const money=(v:unknown):v is string=>typeof v==="string"&&/^(0|[1-9][0-9]*)$/.test(v)&&v.length<=128;
const integer=(v:unknown):v is number=>typeof v==="number"&&Number.isInteger(v)&&v>=0&&v<=100;
const amounts=["baseline_minor","current_minor","delta_minor","relative_numerator","relative_denominator"] as const;
const rowKeys=["currency","baseline_count","current_count","baseline_valid","current_valid","amount_complete","reason",...amounts].sort().join();
const allowed=new Set(["profile","status_filter","baseline_since","baseline_until","current_since","current_until","view_version","policy_version","read_started","read_finished","snapshot_guaranteed","complete","reason","groups","data_class"]);

export function orderAmountCompareResults(events:Event[]):{seq:number;value:AmountCompareResult}[] {
  const calls=new Map(events.filter(e=>e.type==="tool.requested"&&e.payload.tool==="analytics.order_amount_compare").map(e=>[e.payload.call_id,e]));
  return events.flatMap(event=>{
    const call=calls.get(event.payload.call_id),value=event.payload.output as AmountCompareResult|undefined;
    if(!call||call.seq>=event.seq||event.type!=="tool.result"||event.payload.status!=="ok"||!value
      ||value.profile!=="synthetic-order-amount-compare-v1"||value.snapshot_guaranteed!==false||typeof value.complete!=="boolean"
      ||Object.keys(value).some(k=>!allowed.has(k))||!Array.isArray(value.groups)
      ||![value.view_version,value.policy_version,value.read_started,value.read_finished].every(v=>typeof v==="string"&&!!v))return [];
    try {
      const expected=previewOrderAmountCompare((call.payload.effective_input??call.payload.input) as OrderCompareRequest).request;
      const actual=previewOrderAmountCompare({baseline_since:value.baseline_since,baseline_until:value.baseline_until,current_since:value.current_since,current_until:value.current_until,status:value.status_filter as "completed"}).request;
      if(JSON.stringify(expected)!==JSON.stringify(actual))return [];
    }catch{return [];}
    if(!value.complete)return value.groups.length===0&&typeof value.reason==="string"&&!!value.reason?[{seq:event.seq,value}]:[];
    if(value.reason!==null||value.groups.length!==2)return [];
    let total=0;
    for(const [index,row] of value.groups.entries()) {
      if(!row||Object.keys(row).sort().join()!==rowKeys||row.currency!==["CNY","USD"][index]
        ||![row.baseline_count,row.current_count,row.baseline_valid,row.current_valid].every(integer)
        ||row.baseline_valid>row.baseline_count||row.current_valid>row.current_count)return [];
      total+=row.baseline_count+row.current_count;if(total>100)return [];
      const complete=row.baseline_count>0&&row.current_count>0&&row.baseline_valid===row.baseline_count&&row.current_valid===row.current_count;
      if(row.amount_complete!==complete)return [];
      if(!complete){if(typeof row.reason!=="string"||!row.reason||amounts.some(k=>row[k]!==null))return [];continue;}
      if(row.reason!==null||!money(row.baseline_minor)||!money(row.current_minor))return [];
      const baseline=BigInt(row.baseline_minor),delta=BigInt(row.current_minor)-baseline;
      if(row.delta_minor!==String(delta)||row.relative_numerator!==(baseline===0n?null:String(delta))
        ||row.relative_denominator!==(baseline===0n?null:row.baseline_minor))return [];
    }
    return [{seq:event.seq,value}];
  });
}
