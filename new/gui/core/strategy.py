from statistics import mean, pstdev
from typing import Dict, List, Optional, Tuple


STRATEGY_3 = "strategy3_golden_cross_35_5d"

STRATEGY_LABELS = {
    STRATEGY_3: "策略3：3天3.5%分批，5天5%强制或第5天收盘强平",
}

INITIAL_CAPITAL = 20000.0


def _round(value: Optional[float], ndigits: int = 2) -> Optional[float]:
    if value is None:
        return None
    return round(value, ndigits)


def _safe_pct(numerator: float, denominator: float) -> Optional[float]:
    if denominator == 0:
        return None
    return numerator / denominator * 100.0


def _calc_volatility_metrics(highs: List[float], lows: List[float], closes: List[float]) -> dict:
    """
    计算用于“止损档位分析”的波动率指标（基于全量K线，不依赖策略）。
    - 平均振幅(%)：平均 (High-Low)/Close
    - 收益波动(标准差,%)：日收益率(%) 的总体标准差
    """
    ranges: List[float] = []
    limit = min(len(highs), len(lows), len(closes))
    for idx in range(limit):
        close = float(closes[idx] or 0.0)
        if close <= 0:
            continue
        rng = (float(highs[idx]) - float(lows[idx])) / close * 100.0
        ranges.append(rng)

    returns: List[float] = []
    for idx in range(1, len(closes)):
        prev = float(closes[idx - 1] or 0.0)
        cur = float(closes[idx] or 0.0)
        if prev <= 0:
            continue
        returns.append((cur / prev - 1.0) * 100.0)

    avg_range_pct = mean(ranges) if ranges else None
    std_ret_pct = pstdev(returns) if len(returns) >= 2 else (returns[0] if returns else None)

    return {
        "avg_range_pct": _round(avg_range_pct, 2) if avg_range_pct is not None else None,
        "std_return_pct": _round(std_ret_pct, 2) if std_ret_pct is not None else None,
    }


def _empty_hold_stats() -> Dict[str, dict]:
    return {
        "3": {"count": 0, "win_count": 0, "win_rate": None, "avg_pnl": None, "pnls": []},
        "4": {"count": 0, "win_count": 0, "win_rate": None, "avg_pnl": None, "pnls": []},
        "5": {"count": 0, "win_count": 0, "win_rate": None, "avg_pnl": None, "pnls": []},
    }


def _fill_hold_stats(stats: Dict[str, dict]) -> None:
    for key in ("3", "4", "5"):
        count = stats[key]["count"]
        win_count = stats[key]["win_count"]
        pnls = stats[key]["pnls"]
        if count > 0:
            stats[key]["win_rate"] = _round(win_count / count * 100.0, 2)
            stats[key]["avg_pnl"] = _round(mean(pnls), 2) if pnls else None
        stats[key]["pnls"] = [_round(item, 2) for item in pnls]


def _append_hold_stats(result: dict, entry_index: int, entry_price: float, highs: List[float], trade: dict, records_len: int) -> None:
    for hold_days in (3, 4, 5):
        end_index = entry_index + hold_days - 1
        if end_index >= records_len:
            continue
        period_peak = max(highs[entry_index : end_index + 1])
        pnl = _safe_pct(period_peak - entry_price, entry_price)
        if pnl is None:
            continue
        key = str(hold_days)
        result["stats"][key]["count"] += 1
        result["stats"][key]["pnls"].append(pnl)
        if pnl > 0:
            result["stats"][key]["win_count"] += 1
        trade[f"pnl_{hold_days}d"] = _round(pnl, 2)


def _build_base_result() -> dict:
    return {
        "strategy_id": STRATEGY_3,
        "strategy_name": STRATEGY_LABELS[STRATEGY_3],
        "points": [],
        "entry_count": 0,
        "stats": _empty_hold_stats(),
        "trades": [],
        "extra": {},
    }


def _buy_signal(index: int, records: List[dict]) -> bool:
    ma5_now = records[index].get("ma5")
    if ma5_now is None:
        return False
    dif_now = float(records[index].get("dif") or 0.0)
    dea_now = float(records[index].get("dea") or 0.0)
    close_now = float(records[index].get("close") or 0.0)
    return dif_now > dea_now and close_now > float(ma5_now)


def _finalize_result(result: dict, cash: float) -> dict:
    _fill_hold_stats(result["stats"])
    trade_count = len(result["trades"])
    win_count = sum(1 for trade in result["trades"] if (trade.get("pnl_pct") or 0) > 0)
    avg_pnl = mean([trade["pnl_pct"] for trade in result["trades"] if trade.get("pnl_pct") is not None]) if trade_count > 0 else None
    total_pnl = cash - INITIAL_CAPITAL
    total_pnl_pct = _safe_pct(total_pnl, INITIAL_CAPITAL)

    result["extra"]["initial_capital"] = _round(INITIAL_CAPITAL, 2)
    result["extra"]["final_capital"] = _round(cash, 2)
    result["extra"]["total_pnl"] = _round(total_pnl, 2)
    result["extra"]["total_pnl_pct"] = _round(total_pnl_pct, 2)
    result["extra"]["trade_count"] = trade_count
    result["extra"]["win_rate_exit_rule"] = _round(win_count / trade_count * 100.0, 2) if trade_count > 0 else None
    result["extra"]["avg_pnl_exit_rule"] = _round(avg_pnl, 2) if avg_pnl is not None else None
    return result


def _record_exit(
    result: dict,
    records: List[dict],
    highs: List[float],
    entry_index: int,
    entry_day: str,
    entry_price: float,
    qty_total: float,
    realized_value: float,
    exit_index: int,
    force_exit_price: float,
    exit_reason: str,
    partial_exit_day: Optional[str],
    partial_exit_price: Optional[float],
) -> float:
    exit_day = str(records[exit_index]["day"]).split(" ")[0]
    avg_exit_price = realized_value / qty_total if qty_total > 0 else 0.0
    pnl_pct = _safe_pct(realized_value - entry_price * qty_total, entry_price * qty_total)

    result["points"].append({"date": exit_day, "price": float(force_exit_price), "label": "策略离场", "kind": "exit"})
    trade = {
        "entry_date": entry_day,
        "exit_date": exit_day,
        "entry_price": _round(entry_price, 3),
        "exit_price": _round(avg_exit_price, 3),
        "exit_reason": exit_reason,
        "pnl_pct": _round(pnl_pct, 2),
        "pnl_3d": None,
        "pnl_4d": None,
        "pnl_5d": None,
        "partial_exit_date": partial_exit_day,
        "partial_exit_price": _round(partial_exit_price, 3) if partial_exit_price is not None else None,
        "capital_after_trade": _round(realized_value, 2),
    }
    _append_hold_stats(result, entry_index, entry_price, highs, trade, len(records))
    result["trades"].append(trade)
    return realized_value


def analyze_strategy_3(code: str, records: List[dict], stop_loss_pct: int = 5) -> dict:
    _ = code
    stop_loss_pct = int(stop_loss_pct)
    if stop_loss_pct < 1:
        stop_loss_pct = 1
    if stop_loss_pct > 5:
        stop_loss_pct = 5

    result = _build_base_result()
    if len(records) < 12:
        result["extra"]["rule_hint"] = "逐日决策，仅使用当日及历史数据"
        result["extra"]["stop_loss_pct"] = stop_loss_pct
        return _finalize_result(result, INITIAL_CAPITAL)

    highs = [float(row.get("high") or 0.0) for row in records]
    lows = [float(row.get("low") or 0.0) for row in records]
    closes = [float(row.get("close") or 0.0) for row in records]
    opens = [float(row.get("open") or 0.0) for row in records]
    result["extra"].update(_calc_volatility_metrics(highs, lows, closes))

    cash = INITIAL_CAPITAL
    in_position = False
    entry_index = -1
    entry_day = ""
    entry_price = 0.0
    qty_total = 0.0
    qty_remaining = 0.0
    partial_done = False
    partial_exit_day: Optional[str] = None
    partial_exit_price: Optional[float] = None
    realized_value = 0.0

    for index in range(1, len(records)):
        if not in_position:
            if not _buy_signal(index, records):
                continue

            entry_index = index
            entry_day = str(records[index]["day"]).split(" ")[0]
            entry_price = closes[index]
            if entry_price <= 0:
                continue

            qty_total = cash / entry_price
            qty_remaining = qty_total
            cash = 0.0
            partial_done = False
            partial_exit_day = None
            partial_exit_price = None
            realized_value = 0.0
            in_position = True
            result["entry_count"] += 1
            result["points"].append({"date": entry_day, "price": entry_price, "label": "金叉收盘买入", "kind": "entry"})
            continue

        high_now = highs[index]
        low_now = lows[index]
        close_now = closes[index]
        open_now = opens[index]
        hold_days = index - entry_index + 1

        do_full_exit = False
        exit_reason = None
        force_exit_price = None

        stop_price = entry_price * (1.0 - float(stop_loss_pct) / 100.0)
        if qty_remaining > 0 and low_now <= stop_price:
            do_full_exit = True
            exit_reason = f"盘中下跌超过{stop_loss_pct}%强制平仓"
            force_exit_price = open_now if open_now <= stop_price else stop_price

        tp35 = entry_price * 1.035
        if (not do_full_exit) and (not partial_done) and hold_days <= 3 and high_now >= tp35 and qty_remaining > 0:
            sell_qty = min(qty_total * 0.5, qty_remaining)
            sell_price = open_now if open_now >= tp35 else tp35
            realized_value += sell_qty * sell_price
            qty_remaining -= sell_qty
            partial_done = True
            partial_exit_day = str(records[index]["day"]).split(" ")[0]
            partial_exit_price = sell_price
            result["points"].append({"date": partial_exit_day, "price": sell_price, "label": "3天内+3.5%分批", "kind": "exit"})

        tp5 = entry_price * 1.05
        if (not do_full_exit) and qty_remaining > 0 and hold_days <= 5 and high_now >= tp5:
            do_full_exit = True
            exit_reason = "5天内触及+5%强制卖出"
            force_exit_price = open_now if open_now >= tp5 else tp5

        if (not do_full_exit) and qty_remaining > 0 and hold_days >= 5:
            do_full_exit = True
            exit_reason = "第5天收盘强制卖出"
            force_exit_price = close_now

        if do_full_exit and qty_remaining > 0 and force_exit_price is not None:
            realized_value += qty_remaining * float(force_exit_price)
            qty_remaining = 0.0
            cash = _record_exit(
                result=result,
                records=records,
                highs=highs,
                entry_index=entry_index,
                entry_day=entry_day,
                entry_price=entry_price,
                qty_total=qty_total,
                realized_value=realized_value,
                exit_index=index,
                force_exit_price=float(force_exit_price),
                exit_reason=str(exit_reason),
                partial_exit_day=partial_exit_day,
                partial_exit_price=partial_exit_price,
            )

            in_position = False
            entry_index = -1
            entry_day = ""
            entry_price = 0.0
            qty_total = 0.0
            qty_remaining = 0.0
            partial_done = False
            partial_exit_day = None
            partial_exit_price = None
            realized_value = 0.0

    if in_position and qty_remaining > 0:
        last_index = len(records) - 1
        last_close = closes[last_index]
        realized_value += qty_remaining * last_close
        qty_remaining = 0.0
        cash = _record_exit(
            result=result,
            records=records,
            highs=highs,
            entry_index=entry_index,
            entry_day=entry_day,
            entry_price=entry_price,
            qty_total=qty_total,
            realized_value=realized_value,
            exit_index=last_index,
            force_exit_price=last_close,
            exit_reason="数据结束强制平仓",
            partial_exit_day=partial_exit_day,
            partial_exit_price=partial_exit_price,
        )

    result["extra"]["stop_loss_pct"] = stop_loss_pct
    result["extra"]["rule_hint"] = f"逐日决策，仅使用当日及历史数据；3天3.5%分批，5天5%强制或第5天收盘强平，止损={stop_loss_pct}%"
    return _finalize_result(result, cash)


def list_strategy_options() -> List[Tuple[str, str]]:
    return [(STRATEGY_3, STRATEGY_LABELS[STRATEGY_3])]


def analyze_strategy(strategy_id: str, code: str, records: List[dict], stop_loss_pct: int = 5) -> dict:
    _ = strategy_id
    return analyze_strategy_3(code, records, stop_loss_pct=stop_loss_pct)


def get_strategy_points(code: str, records: List[dict], strategy_id: str = STRATEGY_3, stop_loss_pct: int = 5) -> List[dict]:
    return analyze_strategy(strategy_id, code, records, stop_loss_pct=stop_loss_pct)["points"]