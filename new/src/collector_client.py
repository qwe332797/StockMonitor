import json
import re
from typing import List, Optional

import requests


class SinaCollectorClient:
    """
    与 collector_service 保持一致的抓取接口：
    - normalize_code(raw)
    - fetch_kline(code, scale, count)
    """

    def __init__(self, timeout: int = 8, referer: str = "https://finance.sina.com.cn/"):
        self.timeout = timeout
        self.referer = referer

    def normalize_code(self, raw: str) -> Optional[str]:
        raw = (raw or "").strip().lower()
        if not raw:
            return None
        if raw.startswith("sh") or raw.startswith("sz"):
            if re.match(r"^(sh|sz)\d{6}$", raw):
                return raw
            return None
        if raw.isdigit() and len(raw) == 6:
            if raw.startswith(("5", "6", "9")):
                return "sh" + raw
            return "sz" + raw
        return None

    def fetch_kline(self, code: str, scale: int, count: int) -> List[dict]:
        normalized = self.normalize_code(code)
        if not normalized:
            return []

        url = (
            "https://quotes.sina.cn/cn/api/jsonp.php/var%20_{code}_{scale}/"
            "CN_MarketDataService.getKLineData"
        ).format(code=normalized, scale=scale)
        params = {
            "symbol": normalized,
            "scale": scale,
            "ma": "no",
            "datalen": count,
        }
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": self.referer,
        }
        resp = requests.get(url, headers=headers, params=params, timeout=self.timeout)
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

        rows = []
        for item in data:
            rows.append(
                {
                    "day": item.get("day"),
                    "open": self._safe_float(item.get("open")),
                    "high": self._safe_float(item.get("high")),
                    "low": self._safe_float(item.get("low")),
                    "close": self._safe_float(item.get("close")),
                    "volume": self._safe_float(item.get("volume")),
                }
            )
        return rows

    @staticmethod
    def _safe_float(value) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
