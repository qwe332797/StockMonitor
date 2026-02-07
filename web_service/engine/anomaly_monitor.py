import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

class AnomalyMonitor:
    """个股异动监控引擎"""

    def __init__(self, db, collector, fund_flow_cache, timezone: str = "Asia/Shanghai"):
        self.db = db
        self.collector = collector
        # 资金流向异动已移除，仅保留价格异动；保留该字段用于兼容旧调用
        self.fund_flow_cache = fund_flow_cache
        self.timezone = ZoneInfo(timezone)
        self.stop_event = threading.Event()
        self.thread = None

        # 运行时缓存，用于对比价格（每5分钟一次）
        # {code: {"price": 50.0, "timestamp": datetime}}
        self.history = {}

        # 扫描频率（秒）：按需求每5分钟扫描一次
        self.scan_interval = 300

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        logging.info("异动监控引擎已启动")

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def _run(self):
        while not self.stop_event.is_set():
            try:
                # 仅在交易时间内运行
                now = datetime.now(self.timezone)
                if not self.collector._in_trading_time(now):
                    time.sleep(60)
                    continue

                self._scan_anomalies()

            except Exception as e:
                logging.error(f"异动监控扫描失败: {e}")

            time.sleep(self.scan_interval)

    def _scan_anomalies(self):
        # 仅监控“已配置且启用”的股票，并要求该股票必须存在于持仓或自选中
        try:
            cfg_rows = self.db.list_anomaly_configs(enabled_only=True)
        except Exception:
            cfg_rows = []

        configs = [dict(r) if isinstance(r, dict) else dict(r) for r in cfg_rows]
        if not configs:
            return

        watchlist_codes = {i["code"] for i in self.db.list_watchlist() if i.get("code")}
        pos_codes = {i["code"] for i in self.db.list_positions() if i.get("code")}
        eligible = watchlist_codes.union(pos_codes)
        codes = [c.get("code") for c in configs if c.get("code") in eligible]
        if not codes:
            return

        quotes = {q["code"]: q for q in self.db.get_quote_cache(codes)}
        cfg_map = {c["code"]: c for c in configs if c.get("code")}

        for code in codes:
            quote = quotes.get(code)
            if not quote or not quote.get("price"):
                continue

            current_price = float(quote["price"])
            config = cfg_map.get(code) or {}

            # 异动判定逻辑
            last_data = self.history.get(code)
            now = datetime.now(self.timezone)

            if last_data:
                last_price = float(last_data.get("price") or 0.0)
                if last_price > 0:
                    price_change_pct = (current_price - last_price) / last_price * 100
                    if abs(price_change_pct) >= float(config.get("price_threshold") or 0):
                        direction = "拉升" if price_change_pct > 0 else "跳水"
                        content = f"股价快速{direction} {abs(price_change_pct):.2f}%，当前价 {current_price}"
                        self._trigger_signal(code, "PRICE_ANOMALY", content)

            # 更新历史快照
            self.history[code] = {
                "price": current_price,
                "timestamp": now
            }

    def _trigger_signal(self, code: str, type: str, content: str):
        # 避免在极短时间内对同一类型重复报警（5分钟内）
        # 这里可以通过内存缓存实现简单的去重
        cache_key = f"alert_{code}_{type}"
        now = datetime.now(self.timezone)
        if hasattr(self, "_alert_cache"):
            if cache_key in self._alert_cache:
                if now - self._alert_cache[cache_key] < timedelta(minutes=5):
                    return
        else:
            self._alert_cache = {}

        self._alert_cache[cache_key] = now
        logging.warning(f"【异动警报】{code} {content}")
        self.db.add_anomaly_signal(code, type, content)

    def _code6(self, code: str) -> str:
        s = (code or "").strip().lower()
        if s.startswith(("sh", "sz")) and len(s) >= 8:
            return s[2:8]
        return s[-6:]
