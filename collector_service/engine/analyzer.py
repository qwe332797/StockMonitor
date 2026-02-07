from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class AnalysisOutput:
    decision: str  # "买入" / "卖出" / "观望" / "持有"
    score: int
    reasons: List[str]
    report: str


def _ma(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def _rsi(values: List[float], period: int = 14) -> Optional[float]:
    # 简化版 RSI（Wilder 平滑）
    if len(values) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for i in range(period + 1, len(values)):
        delta = values[i] - values[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def analyze_trend(
    code: str,
    name: str,
    day_rows: List[dict],
    today_volume: Optional[float] = None,
) -> AnalysisOutput:
    """
    轻量级趋势分析（不依赖 pandas/numpy），用于快速给出“买入/卖出/观望/持有”结论。

    day_rows: 需为按日期升序的日K序列（交易日序列）
    today_volume: 优先使用实时累计成交量（quote_cache.volume），用于量比判断；缺失则退化为日K成交量。
    """
    closes = []
    volumes = []
    dates = []
    for r in day_rows:
        try:
            dates.append(str(r.get("date") or ""))
            closes.append(float(r["close"]))
            volumes.append(float(r.get("volume") or 0.0))
        except Exception:
            continue

    reasons: List[str] = []
    score = 50  # 基准分：观望

    if len(closes) < 20:
        report = f"{code} 数据不足（至少需要20个交易日日K）。"
        return AnalysisOutput(decision="观望", score=0, reasons=["日K数据不足"], report=report)

    last_close = closes[-1]
    ma5 = _ma(closes, 5)
    ma10 = _ma(closes, 10)
    ma20 = _ma(closes, 20)
    ma60 = _ma(closes, 60)

    # 趋势/均线排列（核心）
    trend = "盘整"
    if ma5 and ma10 and ma20:
        if ma5 > ma10 > ma20:
            trend = "多头排列"
            score += 18
            reasons.append("MA5>MA10>MA20，多头排列")
        elif ma5 < ma10 < ma20:
            trend = "空头排列"
            score -= 22
            reasons.append("MA5<MA10<MA20，空头排列")
        elif ma5 > ma10:
            trend = "偏多"
            score += 6
            reasons.append("MA5>MA10，短期偏多")
        else:
            trend = "偏空"
            score -= 6
            reasons.append("MA5<MA10，短期偏空")

    # 价格位置：不追高，靠近 MA5/MA10 更友好
    if ma5:
        bias5 = (last_close - ma5) / ma5 * 100 if ma5 else 0.0
        if bias5 < 5:
            score += 8
            reasons.append(f"乖离较小（相对MA5 {bias5:+.2f}%）")
        else:
            score -= 8
            reasons.append(f"乖离偏大（相对MA5 {bias5:+.2f}%）")
    else:
        bias5 = 0.0

    # 量比（5个交易日）：分母不包含当日
    base_vols = volumes[:-1] if len(volumes) >= 6 else volumes
    vol5_avg = sum(base_vols[-5:]) / 5 if len(base_vols) >= 5 else None
    used_today_vol = float(today_volume) if today_volume is not None else volumes[-1]
    vol_ratio = (used_today_vol / vol5_avg) if (vol5_avg and vol5_avg > 0) else None
    if vol_ratio is not None:
        if vol_ratio > 1.2:
            score += 4
            reasons.append(f"放量（量比 {vol_ratio:.2f}）")
        elif vol_ratio < 0.8:
            score += 2  # 缩量回调在趋势里可能是好事，轻微加分
            reasons.append(f"缩量（量比 {vol_ratio:.2f}）")
        else:
            reasons.append(f"量能正常（量比 {vol_ratio:.2f}）")

    # RSI（日线）：避免高位追涨
    rsi14 = _rsi(closes, 14)
    if rsi14 is not None:
        if rsi14 < 30:
            score += 6
            reasons.append(f"RSI偏低（{rsi14:.1f}）")
        elif rsi14 > 70:
            score -= 10
            reasons.append(f"RSI偏高（{rsi14:.1f}）")
        else:
            reasons.append(f"RSI中性（{rsi14:.1f}）")

    # 60日趋势过滤：在 MA60 下方更谨慎
    if ma60 is not None:
        if last_close >= ma60:
            score += 4
            reasons.append("价格在MA60上方")
        else:
            score -= 6
            reasons.append("价格在MA60下方")

    score = max(0, min(100, int(round(score))))

    # 输出决策
    if score >= 70 and trend in ("多头排列", "偏多"):
        decision = "买入"
    elif score <= 35 and trend in ("空头排列", "偏空"):
        decision = "卖出"
    elif score >= 55:
        decision = "持有"
    else:
        decision = "观望"

    report_lines = [
        f"=== {code} {name} 分析报告（轻量版） ===",
        "",
        f"结论：{decision}（评分 {score}/100）",
        f"趋势：{trend}",
        f"最新收盘：{last_close:.2f}",
    ]
    if ma5 is not None and ma10 is not None and ma20 is not None:
        report_lines.append(f"MA5/10/20：{ma5:.2f} / {ma10:.2f} / {ma20:.2f}")
        report_lines.append(f"乖离(MA5)：{bias5:+.2f}%")
    if ma60 is not None:
        report_lines.append(f"MA60：{ma60:.2f}")
    if vol_ratio is not None:
        report_lines.append(f"量比(当日/过去5日均量)：{vol_ratio:.2f}")
    if rsi14 is not None:
        report_lines.append(f"RSI(14)：{rsi14:.1f}")
    report_lines.append("")
    report_lines.append("要点：")
    for r in reasons:
        report_lines.append(f"- {r}")

    return AnalysisOutput(decision=decision, score=score, reasons=reasons, report="\n".join(report_lines))

