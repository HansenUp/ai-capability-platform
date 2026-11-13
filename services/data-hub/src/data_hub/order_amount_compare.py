"""已完成订单分币种双窗金额对比；同源双读，金额以整数字符串传递。"""

from copy import deepcopy
from datetime import UTC, datetime

from data_hub.order_compare import arguments as compare_arguments
from data_hub.order_metrics import aggregate


def same_evidence(left, right):
    """Python 的 True == 1 不代表来源事实未变；逐层核对类型和值。"""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_evidence(value, right[key]) for key, value in left.items())
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(same_evidence(a, b) for a, b in zip(left, right, strict=True))
    return left == right


def arguments(value):
    bounds = compare_arguments(value)
    if value["status"] != "completed":
        raise ValueError("amount comparison requires completed orders")
    return bounds


def compared(result, value):
    bs, bu, cs, cu = arguments(value)
    output = dict(
        profile="synthetic-order-amount-compare-v1",
        baseline_since=bs.isoformat(timespec="milliseconds"),
        baseline_until=bu.isoformat(timespec="milliseconds"),
        current_since=cs.isoformat(timespec="milliseconds"),
        current_until=cu.isoformat(timespec="milliseconds"),
        status_filter="completed",
        view_version=result.get("view_version"),
        snapshot_guaranteed=False,
        complete=False,
        reason=None,
        groups=[],
    )
    summaries = []
    for start, end in ((bs, bu), (cs, cu)):
        summary = aggregate(result, dict(since=start.isoformat(), until=end.isoformat()))
        if not summary["complete"] or summary["reason"]:
            return output | {"reason": summary["reason"]}
        summaries.append({row["currency"]: row for row in summary["currencies"]})
    groups = []
    for currency in ("CNY", "USD"):
        baseline, current = (summary.get(currency, dict(completed=0, valid=0, total_minor=None)) for summary in summaries)
        complete = all(row["completed"] > 0 and row["valid"] == row["completed"] for row in (baseline, current))
        b, c = (int(row["total_minor"]) for row in (baseline, current)) if complete else (None, None)
        # 空币种窗口不是已观测到的零金额；任一窗口缺失时不释放另一窗口的部分金额。
        groups.append(
            dict(
                currency=currency,
                baseline_count=baseline["completed"],
                current_count=current["completed"],
                baseline_valid=baseline["valid"],
                current_valid=current["valid"],
                amount_complete=complete,
                reason=None if complete else "任一窗口无该币种已完成订单或金额不完整，金额对比未知",
                baseline_minor=str(b) if complete else None,
                current_minor=str(c) if complete else None,
                delta_minor=str(c - b) if complete else None,
                relative_numerator=str(c - b) if complete and b else None,
                relative_denominator=str(b) if complete and b else None,
            )
        )
    return output | dict(complete=True, groups=groups)


async def collect_amount_compare(reader, value, revision):
    """两窗共用同一授权来源，返回前再次校验来源和权限代际，不重试。"""
    arguments(value)
    before = deepcopy(revision())
    started = datetime.now(UTC).isoformat()
    result = deepcopy(await reader())
    output = compared(result, value)
    checked = await reader()
    if not same_evidence(revision(), before) or not same_evidence(checked, result):
        raise ValueError("authority or source changed")
    return output | dict(read_started=started, read_finished=datetime.now(UTC).isoformat())
