import {previewOrderCompare, type OrderCompareRequest} from "./order-compare-query";

export const amountCompareCapability = {
  id:"amount_compare", name:"双窗口已完成订单金额对比", route:"/manage/order-amount-compare",
  scope:"等长不重叠创建窗口；CNY/USD分别比较；完整金额、精确差值与基准分数",
  example:'对比基准创建时间从“2026-10-01T00:00:00Z”到“2026-10-02T00:00:00Z”与当前创建时间从“2026-10-02T00:00:00Z”到“2026-10-03T00:00:00Z”的已完成订单金额，按币种分别比较',
} as const;

export function previewOrderAmountCompare(input:OrderCompareRequest) {
  const {request}=previewOrderCompare(input);
  if(request.status!=="completed")throw new Error("金额对比只支持读取时已完成订单。");
  return {request, explanation:[
    "基准在前、当前在后，两个创建窗口等长且不重叠，各最长31经过天；显式时区转UTC，使用[起点,终点)，不推断同比或环比。",
    "仅读取时已完成订单的amount_minor，CNY/USD分别比较，100最小单位=1主单位；不是收入、实收、利润或退款，不换汇、不跨币种合计。",
    "两窗共用同一完整授权来源，按订单ID去重；全源超过100行、截断、冲突或无效创建事实时两窗均未知。所选已完成订单币种无效时整次金额对比未知。",
    "金额必须为非负整数；任一窗口该币种金额不完整时，两窗金额、差值及比例均未知。无该币种已完成订单也为未知，不把缺组补成零金额。有效零金额保留0。",
    "差值=当前金额－基准金额，以最小单位整数字符串精确展示；相对变化为差值/基准金额，不作浮点舍入。基准金额为0时比例未知。",
    "预览不执行。服务端复核精确授权及来源；本人登记、显式执行一次、同Run结果、只读恢复和本人ACK。",
  ]};
}

export function proposeOrderAmountCompare(text:string) {
  if(text.length>512)throw new Error("金额对比描述最多512字符。");
  const match=/^对比基准创建时间从“([^“”]+)”到“([^“”]+)”与当前创建时间从“([^“”]+)”到“([^“”]+)”的已完成订单金额，按币种分别比较[。?？]?$/.exec(text.trim());
  if(!match)throw new Error("请使用明确两窗、已完成订单金额及按币种分别比较的句式；不接受额外条件。");
  return previewOrderAmountCompare({baseline_since:match[1]!,baseline_until:match[2]!,current_since:match[3]!,current_until:match[4]!,status:"completed"});
}
