from __future__ import annotations

import json
import logging
import queue
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

import requests

from config import (
    AI_API_KEY,
    AI_BASE_URL,
    AI_MODEL_FALLBACK,
    AI_MODEL_PRIMARY,
    AI_REFRESH_SECONDS,
    AI_REQUEST_TIMEOUT,
    AI_TEMPERATURE,
    TIMEZONE,
)
from engine.analyzer import analyze_trend
from engine.news_fetcher import NewsFetcher

logger = logging.getLogger(__name__)
TZ = ZoneInfo(TIMEZONE)

SCHEDULE_HOURS = {10, 11, 13, 14, 15}  # 上海时区整点生成
TEMPLATE_VERSION = "daily_stock_analysis_v6_checklist"


def _ma(values: list[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def _rsi(values: list[float], period: int = 14) -> Optional[float]:
    # 简化版 RSI（Wilder 平滑）
    if len(values) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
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

def _json_safe(obj: Any) -> Any:
    # 尽量把 context 里可能出现的“不可 JSON 序列化类型”转换为安全类型
    # 目的：避免生成请求在 json.dumps(context) 处失败，导致 AI 队列卡住
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        # json.dumps 对 key 有类型要求；统一转 str 更稳
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, tuple):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, set):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, (bytes, bytearray)):
        try:
            return obj.decode("utf-8", errors="replace")
        except Exception:
            return str(obj)
    # 兜底：包含 numpy 标量、pandas Timestamp 等
    try:
        if hasattr(obj, "item") and callable(getattr(obj, "item")):
            return _json_safe(obj.item())
    except Exception:
        pass
    return str(obj)


def clean_markdown(text: str) -> str:
    """
    娓呮礂 AI 杈撳嚭鐨?Markdown锛?    - 鍘绘帀浠ｇ爜鍥存爮 ```锛屼繚鐣欏唴瀹?    - 淇濈暀鍘熸湁缁撴瀯涓庤〃鏍?emoji
    - 鍘嬬缉澶氫綑绌鸿
    """
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")

    out_lines = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        # 去掉围栏本身，但保留围栏内内容
        if line.strip().startswith("```"):
            continue
        out_lines.append(line)

    # 鍘嬬缉绌鸿锛堟渶澶氫繚鐣?涓繛缁┖琛岋級
    compact = []
    blank = 0
    for line in out_lines:
        if not line.strip():
            blank += 1
            if blank <= 1:
                compact.append("")
            continue
        blank = 0
        compact.append(line)

    return "\n".join(compact).strip()


def ensure_checklist_section(report: str, checklist_md: str) -> str:
    """
    确保报告包含“检查清单”段落，并用程序判定的勾选结果覆盖/补齐。
    - 若AI输出缺失该段落：插入到尾部分隔线（---）之前
    - 若AI输出存在该段落：替换该段落内容，避免AI误勾/漏勾
    """
    report = (report or "").strip()
    checklist_md = (checklist_md or "").strip()
    if not report or not checklist_md:
        return report

    title_lines = ["**✅ 检查清单**", "✅ 检查清单"]
    lines = report.split("\n")

    def _find_title_idx() -> Optional[int]:
        for i, line in enumerate(lines):
            if line.strip() in title_lines:
                return i
        return None

    title_idx = _find_title_idx()
    if title_idx is not None:
        end_idx = len(lines)
        for j in range(title_idx + 1, len(lines)):
            s = lines[j].strip()
            if s == "---" or s.startswith("*报告生成时间") or s.startswith("*报告生成时间：") or s.startswith("*报告生成时间:"):
                end_idx = j
                break
        new_lines = []
        new_lines.extend(lines[: title_idx + 1])
        new_lines.append("")
        new_lines.extend(checklist_md.split("\n"))
        new_lines.append("")
        new_lines.extend(lines[end_idx:])
        return "\n".join(new_lines).strip()

    # 不存在标题：插入到最后一个分隔线之前（更贴近模板位置）
    last_sep = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip() == "---":
            last_sep = i
            break

    block = ["**✅ 检查清单**", ""] + checklist_md.split("\n") + [""]
    if last_sep is not None:
        new_lines = lines[:last_sep] + block + lines[last_sep:]
        return "\n".join(new_lines).strip()

    return (report + "\n\n" + "\n".join(block)).strip()


@dataclass
class AIReportResult:
    ok: bool
    updated_at: Optional[str] = None
    model: Optional[str] = None
    report: Optional[str] = None
    error: Optional[str] = None


class AIReporter:
    """
    AI 鎶ュ憡鐢熸垚鍣紙缂撳瓨 + 姣忓皬鏃舵洿鏂颁竴娆★級銆?    - 涓嶆敼鍙樼▼搴忚绠楃殑鈥滅粨璁衡€濓紝鍙礋璐ｆ挵鍐欏彲璇绘姤鍛娿€?    - 閫氳繃 OpenAI 鍏煎 API 璋冪敤锛?chat/completions锛夈€?    """

    def __init__(self, db, collector):
        self.db = db
        self.collector = collector
        self.news_fetcher = NewsFetcher(db)
        self._stop = threading.Event()
        # 单并发：所有 AI 请求必须串行（大模型并发数为 1）
        self._queue = queue.Queue()
        self._pending: set[str] = set()
        self._pending_lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None
        self._scheduler: Optional[threading.Thread] = None
        self._inflight_code: Optional[str] = None
        self._inflight_started_at: Optional[str] = None
        self._last_slot_key: Optional[str] = None  # 避免同一整点重复入队
        self._last_generated_at: Optional[str] = None
        self._last_generated_code: Optional[str] = None
        self._last_error_at: Optional[str] = None
        self._last_error_code: Optional[str] = None
        self._last_error_message: Optional[str] = None

    def start_background(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        # 调度线程：每分钟扫描一次，按缺失/整点/过期策略入队
        self._scheduler = threading.Thread(target=self._run_scheduler, daemon=True)
        self._worker = threading.Thread(target=self._run_worker, daemon=True)
        self._scheduler.start()
        self._worker.start()
        # 启动后立即触发一次全量生成（逐只串行，确保页面尽快看到“新格式”AI报告）
        try:
            for item in self.db.list_watchlist():
                self.enqueue_refresh(item["code"], force=True)
        except Exception as exc:
            logger.warning("启动后入队AI失败: %s", exc)

    def start_worker_only(self) -> None:
        """仅启动 worker 消费队列（用于 Web 侧按需 force_ai 触发生成，避免与采集服务重复调度）。"""
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._run_worker, daemon=True)
        self._worker.start()

    def status(self) -> Dict[str, Any]:
        base_url, api_key = self._get_runtime_ai_config()
        inflight_name = None
        if self._inflight_code:
            try:
                w = {i["code"]: i for i in self.db.list_watchlist()}
                inflight_name = w.get(self._inflight_code, {}).get("name")
            except Exception:
                inflight_name = None
        with self._pending_lock:
            pending_count = len(self._pending)
        return {
            "enabled": self.is_available(),
            "base_url": base_url or None,
            "has_api_key": bool(api_key),
            "queue_size": int(self._queue.qsize()),
            "pending_count": int(pending_count),
            "inflight_code": self._inflight_code,
            "inflight_name": inflight_name,
            "inflight_started_at": self._inflight_started_at,
            "last_generated_code": self._last_generated_code,
            "last_generated_at": self._last_generated_at,
            "last_error_code": self._last_error_code,
            "last_error_at": self._last_error_at,
            "last_error_message": self._last_error_message,
            "template_version": TEMPLATE_VERSION,
        }

    def _get_runtime_ai_config(self) -> tuple[str, str]:
        """
        运行时可热更新的 AI 配置：
        - 优先读取数据库 app_config（便于通过 GUI 在线修改）
        - 其次回退到环境变量（config.py 常量）
        """
        try:
            base_url = (
                self.db.get_app_config("AI_BASE_URL")
                or self.db.get_app_config("OPENAI_BASE_URL")
                or AI_BASE_URL
                or ""
            ).strip()
            api_key = (
                self.db.get_app_config("AI_API_KEY")
                or self.db.get_app_config("OPENAI_API_KEY")
                or AI_API_KEY
                or ""
            ).strip()
        except Exception:
            base_url = (AI_BASE_URL or "").strip()
            api_key = (AI_API_KEY or "").strip()

        base_url = base_url.rstrip("/")
        # 兼容用户误填完整接口地址：.../chat/completions
        if base_url.endswith("/chat/completions"):
            base_url = base_url[: -len("/chat/completions")].rstrip("/")
        return base_url, api_key

    def stop_background(self) -> None:
        self._stop.set()
        if self._scheduler:
            self._scheduler.join(timeout=3)
        if self._worker:
            self._worker.join(timeout=3)

    def _run_scheduler(self) -> None:
        while not self._stop.is_set():
            try:
                now = datetime.now(TZ)
                watchlist = self.db.list_watchlist()
                # 1) 缂哄けAI鎶ュ憡锛氱珛鍗冲叆闃熷己鍒剁敓鎴愶紝淇濊瘉姣忓彧鑲＄エ灏藉揩鏈堿I鎶ュ憡
                for item in watchlist:
                    code = item["code"]
                    if not self.db.get_ai_report(code):
                        self.enqueue_refresh(code, force=True)

                # 2) 浜ゆ槗鏃舵鏁寸偣鍒锋柊锛?0/11/13/14/15鐐瑰悇鐢熸垚涓€娆?                # scheduler 姣忓垎閽熻窇涓€娆★紝缁?鍒嗛挓绐楀彛閬垮厤閿欒繃鏁寸偣
                if now.hour in SCHEDULE_HOURS and now.minute == 0:
                    slot_key = now.strftime("%Y-%m-%d %H")
                    if slot_key != self._last_slot_key:
                        self._last_slot_key = slot_key
                        for item in watchlist:
                            self.enqueue_refresh(item["code"], force=True)
            except Exception as exc:
                logger.exception("AI璋冨害绾跨▼寮傚父: %s", exc)
            time.sleep(60)

    def _run_worker(self) -> None:
        while not self._stop.is_set():
            try:
                task = self._queue.get(timeout=1)
            except queue.Empty:
                continue
            code = task.get("code")
            force = bool(task.get("force", False))
            try:
                self._inflight_code = code
                self._inflight_started_at = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
                # worker 鍐呴儴涓茶鎵ц锛岀‘淇濆苟鍙?1
                if force:
                    self._generate(code)
                else:
                    # 鑻ユ湭鍒板埛鏂伴棿闅斿垯璺宠繃
                    cached = self.db.get_ai_report(code)
                    if cached and cached.get("updated_at"):
                        try:
                            updated_at = datetime.fromisoformat(cached["updated_at"]).replace(tzinfo=TZ)
                            age = (datetime.now(TZ) - updated_at).total_seconds()
                            if age < AI_REFRESH_SECONDS:
                                continue
                        except Exception:
                            pass
                    self._generate(code)
            except Exception as exc:
                logger.exception("AI鐢熸垚澶辫触 (%s): %s", code, exc)
                self._last_error_at = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
                self._last_error_code = code
                self._last_error_message = str(exc)
            finally:
                self._inflight_code = None
                self._inflight_started_at = None
                with self._pending_lock:
                    if code in self._pending:
                        self._pending.remove(code)
                try:
                    self._queue.task_done()
                except Exception:
                    pass

    def is_available(self) -> bool:
        base_url, api_key = self._get_runtime_ai_config()
        return bool(base_url) and bool(api_key)

    def enqueue_refresh(self, code: str, force: bool = False) -> bool:
        """
        鍏ラ槦鍒锋柊浠诲姟锛堥潪闃诲锛夈€傝繑鍥?True 琛ㄧず鎴愬姛鍏ラ槦锛孎alse 琛ㄧず宸插湪闃熷垪/姝ｅ湪鐢熸垚涓€?        - force=True锛氬己鍒跺埛鏂帮紙鏃犺缂撳瓨骞撮緞锛?        - force=False锛氫粎褰撶紦瀛樿繃鏈熸椂鎵嶄細鍦?worker 涓疄闄呯敓鎴?        """
        if not self.is_available():
            return False
        code = (code or "").strip()
        if not code:
            return False
        with self._pending_lock:
            if code in self._pending:
                return False
            self._pending.add(code)
        self._queue.put({"code": code, "force": force})
        return True

    def get_cached(self, code: str) -> AIReportResult:
        if not self.is_available():
            return AIReportResult(ok=False, error="AI未配置（缺少 OPENAI_BASE_URL 或 AI_BASE_URL）")
        cached = self.db.get_ai_report(code)
        if not cached:
            return AIReportResult(ok=False, error="暂无AI报告（等待后台生成或点击刷新AI）")
        tv = cached.get("template_version")
        rep = cached.get("report") or ""
        if tv != TEMPLATE_VERSION or not rep.lstrip().startswith("# 🎯"):
            self.enqueue_refresh(code, force=True)
            return AIReportResult(ok=False, error="AI报告格式升级中（已入队重生成，请稍后刷新）")
        return AIReportResult(ok=True, updated_at=cached.get("updated_at"), model=cached.get("model"), report=cached.get("report"))

    def is_generating(self, code: str) -> bool:
        with self._pending_lock:
            return code in self._pending or self._inflight_code == code

    def _generate(self, code: str) -> AIReportResult:
        # 鍙栨渶杩?灏忔椂锛堢害12鏍?鍒嗛挓K绾匡級+ 鏈€鏂版姤浠?鎴愪氦閲?+ 鏃ョ嚎
        k5 = self.db.get_kline_5m(code, limit=80)
        bar = self.collector.current_bars.get(code)
        if bar:
            k5 = list(k5) + [
                {
                    "datetime": bar["start"].strftime("%Y-%m-%d %H:%M:%S"),
                    "open": bar["open"],
                    "high": bar["high"],
                    "low": bar["low"],
                    "close": bar["close"],
                    "volume": bar["volume"],
                }
            ]
        last_1h = k5[-12:] if len(k5) >= 12 else k5

        day_rows = self.db.get_kline_day(code, limit=120)
        quote_list = self.db.get_quote_cache([code])
        quote = quote_list[0] if quote_list else {}

        # 使用程序结论作为“硬约束”
        name = quote.get("name") or code
        analysis = analyze_trend(code=code, name=name, day_rows=day_rows, today_volume=quote.get("volume"))

        context: Dict[str, Any] = {
            "code": code,
            "name": name,
            "now": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "decision": analysis.decision,
            "score": analysis.score,
            "program_reasons": analysis.reasons[:8],
            "quote": {
                "price": quote.get("price"),
                "open": quote.get("open"),
                "prev_close": quote.get("prev_close"),
                "volume": quote.get("volume"),
                "updated_at": quote.get("updated_at"),
            },
            "last_1h_5m": last_1h,
            "day_kline_tail": day_rows[-10:],
            "news_items": [],
        }
        try:
            context["news_items"] = self.news_fetcher.get_latest(code=code, name=name, limit=10)
        except Exception as exc:
            logger.warning("读取新闻失败: code=%s err=%s", code, exc)

        # 计算“检查清单”勾选项（由程序判定，避免AI自由发挥）
        closes: list[float] = []
        volumes: list[float] = []
        for r in day_rows:
            try:
                closes.append(float(r["close"]))
                volumes.append(float(r.get("volume") or 0.0))
            except Exception:
                continue

        # 1) MA5 是否拐头向上：最近两日 MA5 上升即视为“拐头向上”
        ma5_now = None
        ma5_prev = None
        if len(closes) >= 6:
            ma5_now = sum(closes[-5:]) / 5
            ma5_prev = sum(closes[-6:-1]) / 5
        ma5_up = (ma5_now is not None) and (ma5_prev is not None) and (ma5_now > ma5_prev)

        # 2) 量比是否持续 > 1.2：此处用“当日累计量 / 过去5日均量（不含当日）”单点判定
        base_vols = volumes[:-1] if len(volumes) >= 6 else volumes
        vol5_avg = (sum(base_vols[-5:]) / 5) if len(base_vols) >= 5 else None
        used_today_vol = None
        try:
            if quote.get("volume") is not None:
                used_today_vol = float(quote.get("volume"))
            elif volumes:
                used_today_vol = float(volumes[-1])
        except Exception:
            used_today_vol = None
        vol_ratio = (used_today_vol / vol5_avg) if (used_today_vol is not None and vol5_avg and vol5_avg > 0) else None
        vol_ok = (vol_ratio is not None) and (vol_ratio > 1.2)

        # 3) RSI 是否突破 55（日线）
        rsi14 = _rsi(closes, 14) if closes else None
        rsi_ok = (rsi14 is not None) and (rsi14 > 55)

        def _fmt_check(done: bool, text: str) -> str:
            return f"- [{'✅' if done else ' '}] {text}"

        checklist_md = "\n".join(
            [
                _fmt_check(ma5_up, "确认MA5是否拐头向上"),
                _fmt_check(vol_ok, "观察量比是否持续大于1.2"),
                _fmt_check(rsi_ok, "等待RSI突破55确认动能转强"),
            ]
        )
        context["checklist"] = {
            "ma5_up": ma5_up,
            "ma5_now": ma5_now,
            "ma5_prev": ma5_prev,
            "vol_ratio": vol_ratio,
            "rsi14": rsi14,
        }
        context["checklist_md"] = checklist_md

        # 输出风格对齐 daily_stock_analysis 的 report_xxx.md（emoji + 表格 + 分隔线）
        # 注意：本项目是“单只股票详情弹窗”，因此仪表盘只包含1只股票。
        decision = analysis.decision
        buy = 1 if decision == "涔板叆" else 0
        wait = 1 if decision == "瑙傛湜" else 0
        sell = 1 if decision == "鍗栧嚭" else 0
        hold = 1 if decision == "鎸佹湁" else 0
        report_date = datetime.now(TZ).strftime("%Y-%m-%d")

        symbol = code[2:] if code.lower().startswith(("sh", "sz")) else code
        prompt = f"""请严格按下面模板输出 Markdown（不要输出代码围栏```，不要输出JSON）。
模板要求：emoji、标题层级、表格、分隔线都要保留；语言用简体中文。
其中“买入/观望/卖出/持有/评分/一句话决策”等必须与 context 中 decision/score 保持一致，禁止改动。

# 🎯 {report_date} 决策仪表盘

> 共分析 **1** 只股票 | 🟢买入:{buy} 🟡观望:{wait} 🔴卖出:{sell} 🔵持有:{hold}

## 📊 分析结果摘要

⚪ **{name}({symbol})**: {decision} | 评分 {analysis.score}

---

## ⚪ {name} ({symbol})

### 📰 重要信息速览

**💭 市场情绪**: （仅基于最近1小时价格/量能与近10日趋势，给出一句话）

### 🤖 AI 总结

（只基于价格/量能/K线与程序结论，给出 3-6 条要点；禁止引用外部资讯。）

### 🗞️ 最新资讯解读

（仅使用 context.news_items（最近10条）。不要直接输出原始 news_items 列表，不要粘贴/转述原文 content。
必须严格按下面的 Markdown 小标题输出（缺一不可，且顺序固定；如果你发现自己漏了某段，必须在同一次输出中补全）：

#### 资讯摘要
- （基于 news_items 综合提炼 3-6 条要点；不要逐条复述）

#### 重点资讯（最多5条）
| 时间 | 来源 | 标题 | 影响（你提炼的一句话） | URL |
|---|---|---|---|---|
| ... | ... | ... | ... | ... |

#### 资讯总体影响
（用 2-4 句总结对短线/中线潜在影响，并在最后用括号给出归类：偏中性/偏利好/偏利空；若难判断，写“偏中性（信息不足）”。）

若 news_items 为空，按同样结构输出，但“资讯摘要/重点资讯/总体影响”写“暂无可用资讯”。）

**🚨 风险警报**:
- 风险点1：...
- 风险点2：...

### 📌 核心结论

**⚪ {decision}** | （一句话趋势定性，如 强烈看空/震荡/偏多 等）

> **一句话决策**: （必须与 {decision} 一致的理由总结）

⏰ **时效性**: 不急/一般/紧急（三选一）

| 持仓情况 | 操作建议 |
|---------|---------|
| 🆕 **空仓者** | ... |
| 💼 **持仓者** | ... |

### 📊 数据透视

（用自然语言描述均线排列/趋势强度/量能/关键位，引用 context 的 last_1h_5m/day_kline_tail/quote 等数据）

| 价格指标 | 数值 |
|---------|------|
| 当前价 | ... |
| MA5 | ... |
| MA10 | ... |
| MA20 | ... |
| 乖离率(MA5) | ... |
| 支撑位 | ... |
| 压力位 | ... |

### 🎯 作战计划

**📍 狙击点位**

| 点位类型 | 价格 |
|---------|------|
| 🎯 理想买入点 | ... |
| 🔵 次优买入点 | ... |
| 🛑 止损位 | ... |
| 🎊 目标位 | ... |

**💰 仓位建议**: ...
- 建仓策略: ...
- 风控策略: ...

**✅ 检查清单**

{checklist_md}

---

*报告生成时间：{context['now']}*
"""
        report_text = self._call_openai_compatible(prompt, context)
        now_str = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
        used_model, used_report = report_text
        used_report = clean_markdown(used_report)
        used_report = ensure_checklist_section(used_report, checklist_md)
        self.db.upsert_ai_report(code=code, updated_at=now_str, model=used_model, template_version=TEMPLATE_VERSION, report=used_report)
        self._last_generated_at = now_str
        self._last_generated_code = code
        return AIReportResult(ok=True, updated_at=now_str, model=used_model, report=used_report)

    def _call_openai_compatible(self, prompt: str, context: Dict[str, Any]) -> tuple[str, str]:
        base_url, api_key = self._get_runtime_ai_config()
        url = f"{base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        messages = [
            {
                "role": "system",
                "content": "你是严谨的中文交易复盘写作助手。输出为Markdown，结构清晰、克制。禁止声称你联网检索了新闻/财报；只能使用用户提供的 context(JSON) 里的数据（含 news_items）。",
            },
            {"role": "user", "content": prompt},
            {"role": "user", "content": "context(JSON)：\n" + json.dumps(_json_safe(context), ensure_ascii=False)},
        ]

        def _request(model: str) -> str:
            payload = {
                "model": model,
                "temperature": AI_TEMPERATURE,
                "messages": messages,
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=AI_REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            try:
                return data["choices"][0]["message"]["content"]
            except Exception:
                return json.dumps(data, ensure_ascii=False)[:2000]
        # 优先 qwen3（或你配置的主模型），失败再切 deepseek-r1（或你配置的备用模型）
        try:
            return AI_MODEL_PRIMARY, _request(AI_MODEL_PRIMARY)
        except Exception as exc:
            logger.warning("AI涓绘ā鍨嬭皟鐢ㄥけ璐ワ紝鍒囨崲澶囩敤妯″瀷 (%s -> %s): %s", AI_MODEL_PRIMARY, AI_MODEL_FALLBACK, exc)
            return AI_MODEL_FALLBACK, _request(AI_MODEL_FALLBACK)
