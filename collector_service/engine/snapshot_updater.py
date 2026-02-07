"""
自选股快照更新器
定期计算并更新 watchlist_snapshot 表
"""
import logging
import threading
import time
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

from config import TIMEZONE
from engine.analyzer import analyze_trend
from engine.strategy import compute_rsi, compute_volume_ratio, volume_advice

TZ = ZoneInfo(TIMEZONE)
logger = logging.getLogger(__name__)


class SnapshotUpdater:
    """自选股分析结果快照更新器"""
    
    def __init__(self, db, collector, update_interval=30):
        """
        Args:
            db: 数据库管理器
            collector: 数据采集器
            update_interval: 更新间隔（秒），默认30秒
        """
        self.db = db
        self.collector = collector
        self.update_interval = update_interval
        self.stop_event = threading.Event()
        self.thread = None
        
    def start(self):
        """启动后台更新线程"""
        if self.thread and self.thread.is_alive():
            logger.warning("快照更新器已在运行")
            return
        
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        logger.info(f"快照更新器已启动，更新间隔: {self.update_interval}秒")
        
    def stop(self):
        """停止后台更新线程"""
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=3)
        logger.info("快照更新器已停止")
        
    def _run(self):
        """后台更新循环"""
        while not self.stop_event.is_set():
            try:
                self.update_all()
            except Exception as e:
                logger.exception(f"更新快照失败: {e}")
            
            # 等待下一次更新
            self.stop_event.wait(self.update_interval)
    
    def update_all(self):
        """更新所有自选股的快照"""
        start_time = time.time()
        watchlist = self.db.list_watchlist()
        
        if not watchlist:
            logger.debug("自选股列表为空，跳过快照更新")
            return
        
        codes = [item["code"] for item in watchlist]
        quotes = {q["code"]: q for q in self.db.get_quote_cache(codes)}
        now = datetime.now(TZ)
        today_str = now.strftime("%Y-%m-%d")
        
        updated_count = 0
        for item in watchlist:
            try:
                self._update_one(item, quotes, today_str)
                updated_count += 1
            except Exception as e:
                logger.error(f"更新快照失败 {item['code']}: {e}")
        
        elapsed = time.time() - start_time
        logger.info(f"快照更新完成: {updated_count}/{len(watchlist)} 只股票, 耗时 {elapsed:.2f}秒")
    
    def _update_one(self, item, quotes, today_str):
        """更新单只股票的快照"""
        code = item["code"]
        name = item["name"]
        
        quote = quotes.get(code) or {}
        price = quote.get("price")
        prev_close = quote.get("prev_close")
        volume = quote.get("volume")
        
        # 计算涨跌幅
        change_pct = None
        if price and prev_close:
            change_pct = round((float(price) - float(prev_close)) / float(prev_close) * 100, 2)
        
        # 计算 RSI
        kline_5m = self.db.get_kline_5m(code, limit=50)
        current_bar = self.collector.current_bars.get(code)
        if current_bar:
            kline_5m.append({
                "datetime": current_bar["start"].strftime("%Y-%m-%d %H:%M:%S"),
                "open": current_bar["open"],
                "high": current_bar["high"],
                "low": current_bar["low"],
                "close": current_bar["close"],
                "volume": current_bar["volume"],
            })
        closes = [float(row["close"]) for row in kline_5m if row.get("close")]
        rsi = compute_rsi(closes, period=6)
        
        # 计算量比和建议
        day_rows = self.db.get_kline_day(code, limit=30)
        past_volumes = self._past_volumes(day_rows, today_str)
        vol_ratio = compute_volume_ratio(float(volume) if volume else None, past_volumes)
        advice = volume_advice(change_pct, vol_ratio)
        
        # 计算5日涨跌幅
        change_5d_pct = None
        try:
            if len(day_rows) >= 6:
                latest_close = float(day_rows[-1]["close"])
                base_close = float(day_rows[-6]["close"])
                if base_close != 0:
                    change_5d_pct = round((latest_close - base_close) / base_close * 100, 2)
        except Exception:
            pass
        
        # 分析趋势
        analysis = analyze_trend(
            code=code,
            name=name,
            day_rows=day_rows,
            today_volume=float(volume) if volume else None,
        )
        
        # K线就绪标志
        kline_day30_ok = len(day_rows) >= 30
        kline_min_ok = bool(current_bar or any(str(r.get("datetime", "")).startswith(today_str) for r in kline_5m[-80:]))
        kline_ok = kline_day30_ok and kline_min_ok
        
        # 写入快照表
        self.db.upsert_watchlist_snapshot(
            code=code,
            name=name,
            price=float(price) if price else None,
            prev_close=float(prev_close) if prev_close else None,
            change_pct=change_pct,
            change_5d_pct=change_5d_pct,
            rsi=rsi,
            volume=int(volume) if volume else None,
            vol_ratio=vol_ratio,
            advice=advice,
            analysis_decision=analysis.decision,
            analysis_score=analysis.score,
            kline_day30_ok=kline_day30_ok,
            kline_min_ok=kline_min_ok,
            kline_ok=kline_ok,
        )
    
    def _past_volumes(self, day_rows, today_str):
        """提取过去5天的成交量（排除今天）"""
        result = []
        for row in day_rows:
            dt_str = str(row.get("datetime", ""))
            if dt_str.startswith(today_str):
                continue
            vol = row.get("volume")
            if vol:
                result.append(float(vol))
        return result[-5:] if len(result) >= 5 else result
