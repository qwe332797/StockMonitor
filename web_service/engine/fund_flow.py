from __future__ import annotations

import logging
import threading
import time
from typing import Dict, Iterable, Optional, Tuple

import requests

from config import EASTMONEY_REFERER, HTTP_TIMEOUT, REFRESH_INTERVAL

logger = logging.getLogger(__name__)


def _normalize_symbol(code: str) -> Optional[str]:
    """
    输入支持：
    - sh600519 / sz000001
    - 600519 / 000001
    输出：sh600519 / sz000001
    """
    s = (code or "").strip().lower()
    if not s:
        return None
    if s.startswith(("sh", "sz")) and len(s) >= 8:
        return s[:2] + s[2:8]
    if s.isdigit() and len(s) == 6:
        return ("sh" if s.startswith("6") else "sz") + s
    # 兜底：取末尾6位数字
    tail = "".join(ch for ch in s if ch.isdigit())[-6:]
    if len(tail) == 6:
        return ("sh" if tail.startswith("6") else "sz") + tail
    return None


def _code6_from_symbol(symbol: str) -> str:
    s = (symbol or "").strip().lower()
    if s.startswith(("sh", "sz")) and len(s) >= 8:
        return s[2:8]
    if s.isdigit() and len(s) == 6:
        return s
    return (s[-6:] if len(s) >= 6 else s).zfill(6)


def _fmt_cn_money(yuan: Optional[float]) -> str:
    if yuan is None:
        return "-"
    try:
        v = float(yuan)
    except Exception:
        return "-"
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1e8:
        return f"{sign}{v/1e8:.2f}亿"
    if v >= 1e4:
        return f"{sign}{v/1e4:.2f}万"
    return f"{sign}{v:.0f}"


def _normalize_turnover_to_yuan(turnover_raw: Optional[float]) -> Optional[float]:
    """
    新浪资金流接口中 turnover 字段的单位不总是明示；实测常见量级为“亿元”。
    这里做保守归一：
    - 若 turnover_raw 很小（<1e6），按“亿元”转换为元：turnover_raw * 1e8
    - 若已是大数（>=1e6），视为“元”直接返回
    """
    if turnover_raw is None:
        return None
    try:
        v = float(turnover_raw)
    except Exception:
        return None
    if v < 1e6:
        return v * 1e8
    return v


class FundFlowCache:
    """
    新浪财经：资金流向-分类资金统计（实时）
    接口：MoneyFlow.ssi_ssfx_flzjtj?daima=sh600519

    说明：
    - 返回包含 r0/r1/r2/r3（常见口径：超大/大/中/小单）流入/流出
    - “主力”口径：超大单 + 大单
      main_in = r0_in + r1_in
      main_out = r0_out + r1_out
      main_net = main_in - main_out
    """

    def __init__(self, ttl_seconds: Optional[int] = None):
        if ttl_seconds is None:
            ttl_seconds = int(REFRESH_INTERVAL)
        self.ttl_seconds = int(ttl_seconds)
        self._lock = threading.Lock()
        # code6 -> (ts, payload)
        self._cache: Dict[str, Tuple[float, dict]] = {}
        self._last_error: Optional[str] = None
        self._unit_checked = False
        self._pending: set[str] = set()
        self._inflight: set[str] = set()
        self._last_fail_at: Dict[str, float] = {}
        self._bg_thread: Optional[threading.Thread] = None
        self._min_retry_seconds = 60  # ⭐ 修复：失败后至少等待60秒再重试（原8秒）
        
        # ⭐ 修复：配置 Session 连接池，提高稳定性
        self._session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=10,
            pool_maxsize=20,
            max_retries=3,
            pool_block=False
        )
        self._session.mount('http://', adapter)
        self._session.mount('https://', adapter)
        
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
            ),
            "Referer": EASTMONEY_REFERER,
            "Accept": "application/json,text/plain,*/*",
            "Connection": "keep-alive",
        }

    def _fetch_one(self, symbol: str) -> Optional[dict]:
        """
        获取资金流向数据
        优先使用新浪API（稳定），东方财富API作为备用
        """
        # 先尝试新浪API
        result = self._fetch_sina(symbol)
        if result:
            return result
        
        # 新浪失败，尝试东方财富API
        logger.debug(f"新浪API失败，尝试东方财富API: {symbol}")
        return self._fetch_eastmoney(symbol)
    
    def _fetch_sina(self, symbol: str) -> Optional[dict]:
        """
        使用新浪财经资金流向API获取主力资金数据
        API: https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssi_ssfx_flzjtj
        返回实时资金流向数据
        """
        url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssi_ssfx_flzjtj"
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://finance.sina.com.cn",
        }
        
        try:
            resp = self._session.get(
                url,
                params={"daima": symbol},
                headers=headers,
                timeout=5
            )
            resp.raise_for_status()
            data = resp.json()
            
            if not data:
                return None
            
            # 解析数据
            def safe_float(key: str, default=0.0) -> float:
                try:
                    return float(data.get(key) or default)
                except (ValueError, TypeError):
                    return default
            
            # 计算主力资金（超大单 + 大单）
            r0_in = safe_float("r0_in")  # 超大单流入
            r0_out = safe_float("r0_out")  # 超大单流出
            r1_in = safe_float("r1_in")  # 大单流入
            r1_out = safe_float("r1_out")  # 大单流出
            r2_in = safe_float("r2_in")  # 中单流入
            r2_out = safe_float("r2_out")  # 中单流出
            r3_in = safe_float("r3_in")  # 小单流入
            r3_out = safe_float("r3_out")  # 小单流出
            
            main_in_yuan = r0_in + r1_in
            main_out_yuan = r0_out + r1_out
            main_net_yuan = main_in_yuan - main_out_yuan
            
            # 成交额
            turnover_raw = safe_float("turnover")
            turnover_yuan = _normalize_turnover_to_yuan(turnover_raw)
            
            # 资金占比
            fund_pct = 0.0
            if turnover_yuan and turnover_yuan > 0:
                fund_pct = (main_net_yuan / turnover_yuan) * 100
            
            code6 = _code6_from_symbol(symbol)
            
            return {
                "symbol": symbol,
                "code6": code6,
                "name": data.get("name", ""),
                "price": safe_float("trade"),
                "change_ratio": safe_float("changeratio") * 100,  # 转换为百分比
                "turnover_raw": turnover_raw,
                "turnover_yuan": turnover_yuan,
                "fund_pct": fund_pct,
                # 主力资金
                "main_in_yuan": main_in_yuan,
                "main_out_yuan": main_out_yuan,
                "main_net_yuan": main_net_yuan,
                "main_in_text": _fmt_cn_money(main_in_yuan),
                "main_out_text": _fmt_cn_money(main_out_yuan),
                "main_net_text": _fmt_cn_money(main_net_yuan),
                # 细分数据
                "r0_in_yuan": r0_in,
                "r0_out_yuan": r0_out,
                "r1_in_yuan": r1_in,
                "r1_out_yuan": r1_out,
                "r2_in_yuan": r2_in,
                "r2_out_yuan": r2_out,
                "r3_in_yuan": r3_in,
                "r3_out_yuan": r3_out,
                "netamount_yuan": safe_float("netamount"),
                "r0x_ratio": safe_float("r0x_ratio"),
                # 数据源标识
                "source": "sina",
            }
            
        except Exception as e:
            logger.debug(f"新浪资金流向获取失败 {symbol}: {e}")
            return None
    
    def _fetch_eastmoney(self, symbol: str) -> Optional[dict]:
        """
        使用东方财富资金流向API获取主力资金数据（备用）
        API: https://push2.eastmoney.com/api/qt/stock/fflow/kline/get
        返回最新一日的资金流向数据
        """
        code = symbol[2:]  # 去掉sh/sz前缀
        market_code = "1" if symbol.startswith("sh") else "0"
        secid = f"{market_code}.{code}"
        
        url = "https://push2.eastmoney.com/api/qt/stock/fflow/kline/get"
        params = {
            'lmt': 0,
            'klt': 101,  # 日K
            'secid': secid,
            'fields1': 'f1,f2,f3,f7',
            'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65',
            'ut': 'b2884a393a59ad64002292a3e90d46a5',
            'cb': 'jQuery'
        }
        
        try:
            # ⭐ 修复：增加超时时间，添加重试机制
            resp = self._session.get(
                url, 
                params=params, 
                headers=self._headers, 
                timeout=10,  # 增加超时时间到10秒
                allow_redirects=True
            )
            resp.raise_for_status()
            
            # 解析JSONP响应: jQuery({...});
            import re
            content = resp.text
            match = re.search(r'jQuery\w*\((.*)\);?$', content, re.DOTALL)
            if not match:
                logger.warning(f"资金流向API返回格式错误: {symbol}")
                return None
            
            import json
            data = json.loads(match.group(1))
            
            if not data or 'data' not in data or not data['data']:
                logger.warning(f"资金流向API无数据: {symbol}")
                return None
            
            klines = data['data'].get('klines', [])
            if not klines:
                logger.warning(f"资金流向klines为空: {symbol}")
                return None
            
            # 解析最新一天的数据
            # 格式: 日期,主力净流入,小单净流入,中单净流入,大单净流入,超大单净流入
            latest = klines[-1].split(',')
            if len(latest) < 6:
                logger.warning(f"资金流向数据格式错误: {symbol}, data={latest}")
                return None
            
            def safe_float(s: str, default=0.0) -> float:
                try:
                    return float(s) if s else default
                except (ValueError, TypeError):
                    return default
            
            # 字段索引:
            # [0]: 日期
            # [1]: 主力净流入(元) - 这是我们需要的核心数据
            # [2]: 小单净流入
            # [3]: 中单净流入
            # [4]: 大单净流入
            # [5]: 超大单净流入
            
            main_net_yuan = safe_float(latest[1])  # 主力净流入(元),正值=流入,负值=流出
            small_net = safe_float(latest[2])
            medium_net = safe_float(latest[3])
            large_net = safe_float(latest[4])
            super_large_net = safe_float(latest[5])
            
            # 主力 = 超大单 + 大单 (验证数据一致性)
            # 注意: API返回的main_net应该等于super_large + large
            calculated_main = super_large_net + large_net
            
            # 使用API直接返回的主力净流入值
            return {
                "symbol": symbol,
                "code6": code,
                "name": data['data'].get('name', ''),
                "price": 0,  # 此API不返回价格,需从其他接口获取
                "change_ratio": 0,
                "turnover_raw": 0,
                "turnover_yuan": 0,
                "fund_pct": 0,
                # 主力资金 - 核心数据
                "main_in_yuan": max(0, main_net_yuan),  # 流入(正值)
                "main_out_yuan": abs(min(0, main_net_yuan)),  # 流出(负值转正)
                "main_net_yuan": main_net_yuan,  # 净流入(正=流入,负=流出)
                "main_in_text": _fmt_cn_money(max(0, main_net_yuan)),
                "main_out_text": _fmt_cn_money(abs(min(0, main_net_yuan))),
                "main_net_text": _fmt_cn_money(main_net_yuan),
                # 细分数据
                "r0_in_yuan": max(0, super_large_net),  # 超大单
                "r0_out_yuan": abs(min(0, super_large_net)),
                "r1_in_yuan": max(0, large_net),  # 大单
                "r1_out_yuan": abs(min(0, large_net)),
                "r2_in_yuan": max(0, medium_net),  # 中单
                "r2_out_yuan": abs(min(0, medium_net)),
                "r3_in_yuan": max(0, small_net),  # 小单
                "r3_out_yuan": abs(min(0, small_net)),
                "netamount_yuan": main_net_yuan,
                "r0x_ratio": 0,
                # 额外信息
                "date": latest[0],
            }
            
        except Exception as e:
            logger.warning(f"东方财富资金流向获取失败 {symbol}: {e}")
            return None

    def _enqueue_refresh(self, symbols: Iterable[str]) -> None:
        now = time.time()
        to_add = []
        with self._lock:
            for sym in symbols:
                code6 = _code6_from_symbol(sym)
                if not code6:
                    continue
                last_fail = self._last_fail_at.get(code6)
                if last_fail and (now - last_fail) < self._min_retry_seconds:
                    continue
                if code6 in self._inflight:
                    continue
                to_add.append(sym)
                self._pending.add(sym)

        if to_add:
            self._ensure_worker()

    def _ensure_worker(self) -> None:
        with self._lock:
            alive = self._bg_thread and self._bg_thread.is_alive()
            if alive:
                return
            self._bg_thread = threading.Thread(target=self._bg_loop, daemon=True)
            self._bg_thread.start()

    def _bg_loop(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    return
                sym = self._pending.pop()
                code6 = _code6_from_symbol(sym)
                if not code6 or code6 in self._inflight:
                    continue
                self._inflight.add(code6)

            try:
                payload = self._fetch_one(sym)
                if payload:
                    with self._lock:
                        self._cache[code6] = (time.time(), payload)
                        self._last_error = None
                else:
                    with self._lock:
                        self._last_fail_at[code6] = time.time()
            except Exception as exc:
                with self._lock:
                    self._last_fail_at[code6] = time.time()
                    self._last_error = str(exc)
                # ⭐ 修复：只记录非连接错误，减少日志噪音
                error_msg = str(exc)
                if 'Connection aborted' not in error_msg and 'Remote end closed' not in error_msg:
                    logger.warning("东方资金流获取失败 %s: %s", sym, exc)
                else:
                    logger.debug("东方资金流连接中断 %s (将稍后重试)", sym)
            finally:
                with self._lock:
                    self._inflight.discard(code6)

            # ⭐ 修复：增加请求间隔，从 0.08秒 改为 0.3秒，避免触发API限流
            time.sleep(0.3)

    def get_for_codes(self, codes: Iterable[str]) -> Dict[str, dict]:

        now = time.time()
        wanted_symbols = []
        for c in codes:
            sym = _normalize_symbol(c)
            if sym:
                wanted_symbols.append(sym)

        out: Dict[str, dict] = {}
        to_fetch = []

        with self._lock:
            for sym in wanted_symbols:
                code6 = _code6_from_symbol(sym)
                hit = self._cache.get(code6)
                if hit:
                    out[code6] = hit[1]
                    if (now - hit[0]) >= self.ttl_seconds:
                        to_fetch.append(sym)
                else:
                    to_fetch.append(sym)

        if to_fetch:
            self._enqueue_refresh(to_fetch)

        return out

    @property
    def last_error(self) -> Optional[str]:
        return self._last_error
