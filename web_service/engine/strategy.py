from datetime import datetime, time
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo
from typing import List, Optional

from config import TIMEZONE

TZ = ZoneInfo(TIMEZONE)


def compute_rsi(closes: List[float], period: int = 6) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain = max(delta, 0)
        loss = max(-delta, 0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def compute_ma(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return round(sum(values[-period:]) / period, 4)


def compute_volume_ratio(current_volume: Optional[float], past_volumes: List[float]) -> Optional[float]:
    if current_volume is None or len(past_volumes) < 5:
        return None
    avg = sum(past_volumes[-5:]) / 5
    if avg == 0:
        return None
    return round(current_volume / avg, 4)


def volume_advice(change_pct: Optional[float], vol_ratio: Optional[float]) -> str:
    if change_pct is None or vol_ratio is None:
        return "数据不足"
    if change_pct > 0 and vol_ratio > 1.2:
        return "资金介入，恐慌度低，建议持有。"
    if change_pct > 0 and vol_ratio < 0.8:
        return "量价背离，谨慎诱多。"
    if change_pct < 0 and vol_ratio > 1.2:
        return "恐慌抛售，承接弱，避险。"
    if change_pct < 0 and vol_ratio < 0.8:
        return "洗盘回落，等待企稳。"
    return "观望"


def in_time_window(now: datetime, start: str, end: str) -> bool:
    start_t = datetime.combine(now.date(), time.fromisoformat(start), TZ)
    end_t = datetime.combine(now.date(), time.fromisoformat(end), TZ)
    return start_t <= now <= end_t


def get_morning_close(kline_5m: List[dict]) -> Optional[float]:
    for row in reversed(kline_5m):
        try:
            dt = datetime.fromisoformat(row["datetime"])
        except ValueError:
            continue
        if dt.time().hour == 11 and dt.time().minute == 30:
            return float(row["close"])
    return None


def check_midday_signal(now: datetime, morning_close: Optional[float], prev_close: Optional[float], rsi: Optional[float]) -> bool:
    if not in_time_window(now, "13:00", "13:30"):
        return False
    if morning_close is None or prev_close is None or rsi is None:
        return False
    drop_pct = (morning_close - prev_close) / prev_close
    if drop_pct <= -0.01:
        return False
    return rsi < 25


def check_closing_signal(
    now: datetime,
    change_pct: Optional[float],
    vol_ratio: Optional[float],
    day_open: Optional[float],
    day_close: Optional[float],
    day_low: Optional[float],
) -> bool:
    if not in_time_window(now, "14:45", "14:55"):
        return False
    if change_pct is None or vol_ratio is None:
        return False
    if change_pct > -0.03:
        return False
    if vol_ratio >= 1.0:
        return False
    if day_open is None or day_close is None or day_low is None:
        return False
    body = abs(day_close - day_open)
    lower_shadow = min(day_open, day_close) - day_low
    if body == 0:
        return lower_shadow > 0
    return lower_shadow > body * 1.5


def compute_lower_shadow_ratio(day_open: Optional[float], day_close: Optional[float], day_low: Optional[float]) -> Optional[float]:
    """
    策略B下影线比例（你之前确认的口径）：(min(open, close) - low) / close
    """
    if day_open is None or day_close is None or day_low is None:
        return None
    if day_close == 0:
        return None
    return (min(day_open, day_close) - day_low) / day_close
