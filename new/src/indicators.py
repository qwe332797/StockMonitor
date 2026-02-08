from typing import List, Optional


def moving_average(values: List[float], period: int) -> List[Optional[float]]:
    result: List[Optional[float]] = []
    window_sum = 0.0
    for idx, value in enumerate(values):
        window_sum += value
        if idx >= period:
            window_sum -= values[idx - period]
        if idx + 1 < period:
            result.append(None)
        else:
            result.append(window_sum / period)
    return result


def ema(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    alpha = 2 / (period + 1)
    result: List[float] = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def macd(values: List[float], short_period: int = 12, long_period: int = 26, signal_period: int = 9):
    ema_short = ema(values, short_period)
    ema_long = ema(values, long_period)
    dif = [s - l for s, l in zip(ema_short, ema_long)]
    dea = ema(dif, signal_period)
    # A股常见口径：MACD柱 = 2 * (DIF - DEA)
    histogram = [2 * (d - e) for d, e in zip(dif, dea)]
    return dif, dea, histogram


def enrich_records(rows: List[dict]) -> List[dict]:
    closes = [float(row["close"]) for row in rows]
    ma5 = moving_average(closes, 5)
    ma10 = moving_average(closes, 10)
    ma20 = moving_average(closes, 20)
    dif, dea, hist = macd(closes)

    enriched = []
    for idx, row in enumerate(rows):
        item = dict(row)
        item["ma5"] = ma5[idx]
        item["ma10"] = ma10[idx]
        item["ma20"] = ma20[idx]
        item["dif"] = dif[idx]
        item["dea"] = dea[idx]
        item["macd"] = hist[idx]
        enriched.append(item)
    return enriched
