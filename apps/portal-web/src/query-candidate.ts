/** Local candidates only. Fixed mappings do not grant permission or call Runtime. */
import {previewRestrictedQuery} from "../../console-web/src/restricted-query-preview";
import {previewOrderAmountCompare} from "../../console-web/src/order-amount-compare-query";
import {previewOrderCompare} from "../../console-web/src/order-compare-query";
import {proposeRestrictedQuery} from "../../console-web/src/restricted-query-language";
import {previewOrderCount, proposeOrderCount} from "../../console-web/src/order-count-query";
import {previewOrderGroups, proposeOrderGroups} from "../../console-web/src/order-group-query";
import {proposeOrderCompare, compareCapability} from "../../console-web/src/order-compare-query";
import {assessQuery, queryCapabilities} from "../../console-web/src/query-assessment";
import {proposeOrderAmountCompare,amountCompareCapability} from "../../console-web/src/order-amount-compare-query";
export const portalCapabilities = [...queryCapabilities, amountCompareCapability, compareCapability];
export interface PortalCandidate { agent: string; text: string; request: unknown; explanation: string[] }
function candidate(kind: "detail"|"count"|"groups"|"compare"|"amount_compare", plan: {request:unknown;explanation:string[]}): PortalCandidate {
  const fixed = {detail:["f4-data-query","data.query"],count:["f10-order-count","analytics.order_count"],groups:["f10-order-groups","analytics.order_groups"],compare:["f10-order-compare","analytics.order_compare"],amount_compare:["f10-order-amount-compare","analytics.order_amount_compare"]} as const;
  const [agent,tool]=fixed[kind];
  return {agent,text:`!tool ${tool} ${JSON.stringify(plan.request)}`,request:plan.request,explanation:plan.explanation};
}
export function proposePortalQuery(text:string,version="v1"):PortalCandidate {
  for (const [kind,parse] of [
    ["detail",()=>proposeRestrictedQuery(text,version)],
    ["count",()=>proposeOrderCount(text)],
    ["groups",()=>proposeOrderGroups(text)],
    ["compare",()=>proposeOrderCompare(text)],
    ["amount_compare",()=>proposeOrderAmountCompare(text)],
  ] as const) { try { return candidate(kind,parse()); } catch { /* Full parsers must accept before a candidate exists. */ } }
  throw new Error(assessQuery(text,version).reason);
}
export interface BusinessQueryInput {
 kind:string;since:string;until:string;status:string;metric:string;group_by:string;bucket_timezone:string;
 baseline_since?:string;baseline_until?:string;current_since?:string;current_until?:string;
 version?:string;columns?:string[];filter?:string;limit?:number;
}
export function previewPortalQuery(input:BusinessQueryInput):PortalCandidate {
 const {since,until,status,metric,group_by,bucket_timezone}=input;
 if(input.kind==="count")return candidate("count",previewOrderCount({since,until,status}));
 if(input.kind==="compare"||input.kind==="amount_compare"){
  const request={baseline_since:input.baseline_since??"",baseline_until:input.baseline_until??"",current_since:input.current_since??"",current_until:input.current_until??"",status:status as "completed"};
  return input.kind==="compare"?candidate("compare",previewOrderCompare(request)):candidate("amount_compare",previewOrderAmountCompare(request));
 }
 if(input.kind==="detail")return candidate("detail",previewRestrictedQuery({version:input.version??"",columns:input.columns??[],filter:input.filter??"",limit:input.limit??0}));
 if(input.kind!=="groups")throw new Error("请选择已支持的业务查询类型。");
 return candidate("groups",previewOrderGroups({since,until,status,metric,group_by,...(group_by.startsWith("day")?{bucket_timezone}:{})}));
}
