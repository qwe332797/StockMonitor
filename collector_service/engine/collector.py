import json
import logging
import threading
import time as time_module
from datetime import datetime, timedelta, time
from typing import List, Optional
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo
import re

import requests

from config import (
    HTTP_TIMEOUT,
    KLINE_5M_COUNT,
    KLINE_DAY_COUNT,
    REFRESH_INTERVAL,
    SINA_REFERER,
    TIMEZONE,
    TRADING_SESSION_1,
    TRADING_SESSION_2,
)
from engine.strategy import compute_ma

TZ = ZoneInfo(TIMEZONE)

logger = logging.getLogger(__name__)


class Collector:
    def __init__(self, db):
        self.db = db
        self.refresh_interval = REFRESH_INTERVAL
        self.stop_event = threading.Event()
        self.thread = None
        self.current_bars = {}
        self.current_30s_bars = {}
        self.last_in_session = False
        self.last_day_update = None
        self.last_sync_at = None

    def set_refresh_interval(self, seconds: int) -> None:
        self.refresh_interval = seconds

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=3)

    def run(self):
        while not self.stop_event.is_set():
            now = datetime.now(TZ)
            in_session = self._in_trading_time(now)
            if in_session:
                try:
                    self.refresh_quotes_and_kline()
                except Exception as exc:
                    logger.exception("刷新行情失败: %s", exc)
            else:
                if self.last_in_session:
                    self.flush_current_bars()
            self.last_in_session = in_session

            if self._should_update_day_kline(now):
                try:
                    self.refresh_day_kline()
                except Exception as exc:
                    logger.exception("更新日K失败: %s", exc)

            time_module.sleep(self.refresh_interval)

    def cold_start(self):
        watchlist = self.db.list_watchlist()
        for item in watchlist:
            code = item["code"]
            try:
                self.cold_start_for_code(code)
            except Exception as exc:
                logger.exception("冷启动失败 %s: %s", code, exc)

    def cold_start_for_code(self, code: str):
        k5 = self.fetch_kline(code, scale=5, count=KLINE_5M_COUNT)
        if k5:
            rows = [
                {
                    "datetime": row["day"],
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                }
                for row in k5
            ]
            self.db.upsert_kline_5m(code, rows)

        kd = self.fetch_kline(code, scale=240, count=KLINE_DAY_COUNT)
        if kd:
            volumes = [float(row["volume"]) for row in kd]
            rows = []
            for idx, row in enumerate(kd):
                ma5 = None
                if idx >= 5:
                    ma5 = compute_ma(volumes[:idx], 5)
                rows.append(
                    {
                        "date": row["day"].split(" ")[0],
                        "open": row["open"],
                        "high": row["high"],
                        "low": row["low"],
                        "close": row["close"],
                        "volume": row["volume"],
                        "ma5_volume": ma5,
                    }
                )
            self.db.upsert_kline_day(code, rows)

    def refresh_day_kline(self):
        watchlist = self.db.list_watchlist()
        for item in watchlist:
            code = item["code"]
            kd = self.fetch_kline(code, scale=240, count=KLINE_DAY_COUNT)
            if not kd:
                continue
            volumes = [float(row["volume"]) for row in kd]
            rows = []
            for idx, row in enumerate(kd):
                ma5 = None
                if idx >= 5:
                    ma5 = compute_ma(volumes[:idx], 5)
                rows.append(
                    {
                        "date": row["day"].split(" ")[0],
                        "open": row["open"],
                        "high": row["high"],
                        "low": row["low"],
                        "close": row["close"],
                        "volume": row["volume"],
                        "ma5_volume": ma5,
                    }
                )
            self.db.upsert_kline_day(code, rows)
        self.last_day_update = datetime.now(TZ).date()
        self.last_sync_at = datetime.now(TZ)

    def refresh_quotes_and_kline(self):
        watchlist = self.db.list_watchlist()
        if not watchlist:
            return
        codes = [item["code"] for item in watchlist]
        quotes = self.fetch_quotes(codes)
        if quotes:
            self.db.upsert_quote_cache(quotes)
            for quote in quotes:
                self._update_current_bar(quote)
                self._update_current_30s_bar(quote)
            self.last_sync_at = datetime.now(TZ)

    def sync_all(self) -> None:
        # 用于“新增后立刻同步”与“手动同步”：确保本地有历史镜像 + 最新行情缓存
        watchlist = self.db.list_watchlist()
        if not watchlist:
            self.last_sync_at = datetime.now(TZ)
            return

        for item in watchlist:
            code = item["code"]
            # 若数据库缺失历史镜像，则补抓一次
            if not self.db.get_kline_5m(code, limit=1) or not self.db.get_kline_day(code, limit=1):
                self.cold_start_for_code(code)

        # 始终同步一次“收盘/日线镜像”（按你要求使用 scale=240 作为日K口径）
        self.refresh_day_kline()
        # 同步一次最新行情，确保页面立刻有现价/涨跌幅
        self.refresh_quotes_and_kline()

    def flush_current_bars(self):
        for code, bar in list(self.current_bars.items()):
            self._persist_bar(code, bar)
        for code, bar in list(self.current_30s_bars.items()):
            self._persist_30s_bar(code, bar)
        self.current_bars = {}
        self.current_30s_bars = {}

    def _persist_bar(self, code: str, bar: dict) -> None:
        rows = [
            {
                "datetime": bar["start"].strftime("%Y-%m-%d %H:%M:%S"),
                "open": bar["open"],
                "high": bar["high"],
                "low": bar["low"],
                "close": bar["close"],
                "volume": bar["volume"],
            }
        ]
        self.db.upsert_kline_5m(code, rows)

    def _persist_30s_bar(self, code: str, bar: dict) -> None:
        rows = [
            {
                "datetime": bar["start"].strftime("%Y-%m-%d %H:%M:%S"),
                "open": bar["open"],
                "high": bar["high"],
                "low": bar["low"],
                "close": bar["close"],
                "volume": bar["volume"],
            }
        ]
        self.db.upsert_kline_30s(code, rows)

    def _update_current_bar(self, quote: dict):
        code = quote["code"]
        price = float(quote["price"])
        total_volume = float(quote.get("volume") or 0)
        now = datetime.now(TZ)
        bucket_minute = (now.minute // 5) * 5
        bucket_start = now.replace(minute=bucket_minute, second=0, microsecond=0)

        current = self.current_bars.get(code)
        if not current or current["start"] != bucket_start:
            if current:
                self._persist_bar(code, current)
            current = {
                "start": bucket_start,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 0.0,
                "base_volume": total_volume,
            }
            self.current_bars[code] = current
            return

        current["high"] = max(current["high"], price)
        current["low"] = min(current["low"], price)
        current["close"] = price
        current["volume"] = max(total_volume - current["base_volume"], 0.0)

    def _update_current_30s_bar(self, quote: dict):
        code = quote["code"]
        price = float(quote["price"])
        total_volume = float(quote.get("volume") or 0)
        now = datetime.now(TZ)
        bucket_second = (now.second // 30) * 30
        bucket_start = now.replace(second=bucket_second, microsecond=0)

        current = self.current_30s_bars.get(code)
        if not current or current["start"] != bucket_start:
            if current:
                self._persist_30s_bar(code, current)
            current = {
                "start": bucket_start,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 0.0,
                "base_volume": total_volume,
            }
            self.current_30s_bars[code] = current
            return

        current["high"] = max(current["high"], price)
        current["low"] = min(current["low"], price)
        current["close"] = price
        current["volume"] = max(total_volume - current["base_volume"], 0.0)

    def _in_trading_time(self, now: datetime) -> bool:
        return self._in_session(now, TRADING_SESSION_1) or self._in_session(now, TRADING_SESSION_2)

    def _in_session(self, now: datetime, session: tuple) -> bool:
        start_str, end_str = session
        start_t = datetime.combine(now.date(), time.fromisoformat(start_str), TZ)
        end_t = datetime.combine(now.date(), time.fromisoformat(end_str), TZ)
        return start_t <= now <= end_t

    def _should_update_day_kline(self, now: datetime) -> bool:
        if self.last_day_update == now.date():
            return False
        update_time = datetime.combine(now.date(), time(15, 5), TZ)
        return now >= update_time

    def fetch_quotes(self, codes: List[str]) -> List[dict]:
        if not codes:
            return []
        url = "http://hq.sinajs.cn/list=" + ",".join(codes)
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": SINA_REFERER,
        }
        resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        resp.encoding = "gbk"
        lines = resp.text.strip().split("\n")
        results = []
        for line in lines:
            if "=\"" not in line:
                continue
            left, right = line.split("=\"", 1)
            code = left.split("_")[-1]
            payload = right.rstrip("\";")
            parts = payload.split(",")
            if len(parts) < 10:
                continue
            name = parts[0]
            open_price = self._safe_float(parts[1])
            prev_close = self._safe_float(parts[2])
            price = self._safe_float(parts[3])
            volume = self._safe_float(parts[8])
            results.append(
                {
                    "code": code,
                    "name": name,
                    "open": open_price,
                    "prev_close": prev_close,
                    "price": price,
                    "volume": volume,
                    "updated_at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
        return results

    def fetch_kline(self, code: str, scale: int, count: int) -> List[dict]:
        url = (
            "https://quotes.sina.cn/cn/api/jsonp.php/var%20_{code}_{scale}/"
            "CN_MarketDataService.getKLineData"
        ).format(code=code, scale=scale)
        params = {
            "symbol": code,
            "scale": scale,
            "ma": "no",
            "datalen": count,
        }
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": SINA_REFERER,
        }
        resp = requests.get(url, headers=headers, params=params, timeout=HTTP_TIMEOUT)
        text = resp.text
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1:
            return []
        payload = text[start : end + 1]
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return []
        results = []
        for item in data:
            results.append(
                {
                    "day": item.get("day"),
                    "open": self._safe_float(item.get("open")),
                    "high": self._safe_float(item.get("high")),
                    "low": self._safe_float(item.get("low")),
                    "close": self._safe_float(item.get("close")),
                    "volume": self._safe_float(item.get("volume")),
                }
            )
        return results

    def search_stock(self, keyword: str) -> Optional[dict]:
        keyword = keyword.strip()
        if not keyword:
            return None
        # Remove specific type limitations to support ETFs (e.g., type 203, 22) and others
        url = f"https://suggest3.sinajs.cn/suggest/key={keyword}"
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": SINA_REFERER,
        }
        resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        resp.encoding = "gbk"
        text = resp.text
        if '="' not in text:
            return None
        payload = text.split('="', 1)[1].rstrip('";')
        first = payload.split(";")[0]
        parts = [part.strip() for part in first.split(",") if part.strip()]
        if not parts:
            return None

        code = None
        for part in parts:
            if re.match(r"^(sh|sz)\d{6}$", part):
                code = part
                break
        if not code:
            for part in parts:
                if part.isdigit() and len(part) == 6:
                    code = self.normalize_code(part)
                    break
        if not code:
            return None

        name = None
        for part in parts:
            if part == code:
                continue
            if re.match(r"^(sh|sz)\d{6}$", part) or part.isdigit():
                continue
            name = part
            break
        if not name:
            name = parts[0]

        symbol = code[2:]
        return {"code": code, "name": name, "symbol": symbol}

    def normalize_code(self, raw: str) -> Optional[str]:
        raw = raw.strip().lower()
        if not raw:
            return None
        if raw.startswith("sh") or raw.startswith("sz"):
            return raw
        if raw.isdigit() and len(raw) == 6:
            # 6: sh main, 5: sh etf/fund, 9: sh b-share
            if raw.startswith(("5", "6", "9")):
                return "sh" + raw
            # 0: sz main, 1: sz fund/bond, 3: sz chinext
            return "sz" + raw
        return None

    @staticmethod
    def _safe_float(value) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
