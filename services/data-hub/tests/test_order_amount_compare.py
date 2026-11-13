import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from data_hub.order_amount_compare import arguments, collect_amount_compare, compared  # noqa: E402
from data_hub.order_metrics import FIELDS  # noqa: E402

ARGS = dict(
    baseline_since="2026-10-01T00:00:00Z",
    baseline_until="2026-10-02T00:00:00Z",
    current_since="2026-10-02T00:00:00Z",
    current_until="2026-10-03T00:00:00Z",
    status="completed",
)


def row(oid, window, amount, currency="CNY", status="completed"):
    return [oid, ARGS[f"{window}_since"], status, amount, currency, "invalid"]


def source(rows, **patch):
    return dict(columns=list(FIELDS), rows=rows, truncated=False, view_version="v1") | patch


@pytest.mark.parametrize("baseline,current", [(0, 0), (0, 5), (3, 0), (1, 3), (2, 2), (9007199254740993, 9007199254740994)])
def test_exact_amounts_signed_difference_and_zero_base(baseline, current):
    rows = [row("a", "baseline", baseline), row("b", "current", current)]
    out = compared(source(rows + [rows[0]]), ARGS)
    assert out["complete"] and out["snapshot_guaranteed"] is False
    cny, usd = out["groups"]
    assert cny["amount_complete"] and cny["baseline_count"] == cny["current_count"] == 1
    assert (cny["baseline_minor"], cny["current_minor"], cny["delta_minor"]) == (str(baseline), str(current), str(current - baseline))
    assert cny["relative_numerator"] == (str(current - baseline) if baseline else None)
    assert cny["relative_denominator"] == (str(baseline) if baseline else None)
    assert not usd["amount_complete"] and usd["baseline_minor"] is usd["delta_minor"] is None
    assert not any(k in out for k in ("rows", "order_id", "total_minor"))


@pytest.mark.parametrize("bad", [None, True, False, -1, 1.5, "100"])
@pytest.mark.parametrize("window", ["baseline", "current"])
def test_incomplete_currency_releases_no_partial_money_but_other_currency_is_independent(bad, window):
    rows = [row("a", "baseline", 100), row("b", "current", 200), row("c", "baseline", 500, "USD"), row("d", "current", 0, "USD")]
    rows[0 if window == "baseline" else 1][3] = bad
    out = compared(source(rows), ARGS)
    cny, usd = out["groups"]
    assert out["complete"] and not cny["amount_complete"] and cny["reason"]
    assert all(cny[k] is None for k in ("baseline_minor", "current_minor", "delta_minor", "relative_numerator", "relative_denominator"))
    assert usd["amount_complete"] and usd["delta_minor"] == "-500" and usd["relative_denominator"] == "500"


@pytest.mark.parametrize("rows", [[], [row("a", "baseline", 0)], [row("b", "current", 0)]])
def test_empty_currency_window_is_unknown_not_zero(rows):
    out = compared(source(rows), ARGS)
    assert out["complete"]
    assert all(not g["amount_complete"] and g["baseline_minor"] is g["current_minor"] is g["delta_minor"] is None for g in out["groups"])


@pytest.mark.parametrize("currency", ["EUR", None, 1, True])
def test_invalid_selected_currency_invalidates_whole_comparison(currency):
    out = compared(source([row("a", "baseline", 1, currency), row("b", "current", 2)]), ARGS)
    assert not out["complete"] and out["reason"] and out["groups"] == []


def test_only_selected_completed_money_matters_and_adjacent_boundary_is_current():
    rows = [row("a", "baseline", 100), row("b", "current", 200), row("pending", "baseline", None, "EUR", "pending")]
    rows.append(["end", ARGS["current_until"], "completed", None, "EUR", "invalid"])
    out = compared(source(rows), ARGS)
    assert out["complete"] and out["groups"][0]["delta_minor"] == "100"


@pytest.mark.parametrize("fault", ["over_limit", "truncated", "conflict", "columns", "status", "created"])
def test_global_source_integrity_prevents_partial_results(fault):
    rows = [row("a", "baseline", 100), row("b", "current", 200)]
    result = source(rows)
    if fault == "over_limit":
        result["rows"] = [row(str(i), "baseline", 1) for i in range(101)]
    elif fault == "truncated":
        result["truncated"] = True
    elif fault == "conflict":
        rows.append(row("a", "baseline", True))
    elif fault == "columns":
        result["columns"] = list(reversed(FIELDS))
    elif fault == "status":
        rows[-1][2] = "paid"
    else:
        rows[-1][1] = "0001-01-01T00:00:00+14:00"
    out = compared(result, ARGS)
    assert not out["complete"] and out["groups"] == [] and out["reason"]


@pytest.mark.parametrize(
    "patch",
    [
        {"status": "all"},
        {"status": "pending"},
        {"currency": "CNY"},
        {"metric": "revenue"},
        {"current_until": "2026-10-04T00:00:00Z"},
        {"current_since": ARGS["baseline_since"], "current_until": ARGS["baseline_until"]},
        {"baseline_since": "2026-10-01T00:00:00"},
    ],
)
def test_exact_contract_no_extra_conditions_or_status(patch):
    with pytest.raises(ValueError):
        arguments(ARGS | patch)


def test_offset_and_millisecond_echo_with_100_rows():
    args = {k: v.replace("00:00:00Z", "08:00:00.001+08:00") if k != "status" else v for k, v in ARGS.items()}
    rows = [row(str(i), "baseline" if i < 50 else "current", 1) for i in range(100)]
    for record in rows:
        record[1] = record[1].replace("00:00:00Z", "00:00:00.001Z")
    out = compared(source(rows), args)
    assert out["baseline_since"] == "2026-10-01T00:00:00.001+00:00"
    assert out["complete"] and out["groups"][0]["delta_minor"] == "0"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [None, "source", "revision", "revoked", "amount_type", "revision_type"])
async def test_double_read_rejects_mutation_and_revocation(change):
    result = source([row("a", "baseline", 100), row("b", "current", 200)])
    revision = {"v": 1}
    calls = 0

    async def reader():
        nonlocal calls
        calls += 1
        if calls == 2:
            if change == "source":
                result["rows"].clear()
            if change == "revision":
                revision["v"] = 2
            if change == "revision_type":
                revision["v"] = True
            if change == "amount_type":
                result["rows"][0][3] = 100.0
            if change == "revoked":
                raise PermissionError("revoked")
        return result

    if change:
        with pytest.raises((ValueError, PermissionError)):
            await collect_amount_compare(reader, ARGS, lambda: revision)
    else:
        out = await collect_amount_compare(reader, deepcopy(ARGS), lambda: revision)
        assert out["groups"][0]["delta_minor"] == "100" and out["read_started"] <= out["read_finished"]
    assert calls == 2
