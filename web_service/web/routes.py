# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from decimal import Decimal
import logging
from typing import Optional, Any, List
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo
import time

from fastapi import APIRouter, Request, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates

from config import BASE_DIR, REFRESH_INTERVAL_OPTIONS, TIMEZONE
from engine.analyzer import analyze_trend
from engine.strategy import compute_rsi, compute_volume_ratio, volume_advice, get_morning_close
from engine.grid_calculator import GridCalculator
from engine.grid_config_service import GridConfigService

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "web" / "templates"))
TZ = ZoneInfo(TIMEZONE)
logger = logging.getLogger(__name__)

# 全局内存缓存：用于实现秒开
# data: 存储处理后的列表数据
# updated_at: 上次更新时间戳
GLOBAL_WATCHLIST_CACHE = {"data": None, "updated_at": 0}


def convert_decimals(obj: Any) -> Any:
    """递归转换 Decimal 和 datetime 类型，使其可以 JSON 序列化"""
    if isinstance(obj, Decimal):
        return float(obj)
    elif isinstance(obj, datetime):
        return obj.isoformat()
    elif isinstance(obj, dict):
        return {k: convert_decimals(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [convert_decimals(item) for item in obj]
    elif isinstance(obj, tuple):
        return tuple(convert_decimals(item) for item in obj)
    return obj


def dict_from_row(row: Any) -> dict:
    """将数据库行对象转换为字典（兼容 sqlite3.Row 和 dict）"""
    if row is None:
        return {}
    if isinstance(row, dict):
        return row
    # sqlite3.Row 或其他类似对象
    try:
        return dict(row)
    except:
        return {}


def _code6(code: str) -> str:
    s = (code or "").strip().lower()
    if s.startswith(("sh", "sz")) and len(s) >= 8:
        return s[2:8]
    if s.isdigit() and len(s) == 6:
        return s
    return s[-6:]


def _ma(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def _ema_series(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    result: List[float] = [float(values[0])]
    for idx in range(1, len(values)):
        prev = result[-1]
        cur = float(values[idx])
        result.append(alpha * cur + (1.0 - alpha) * prev)
    return result


def _macd_dif_dea(values: List[float]) -> tuple[List[float], List[float]]:
    if not values:
        return [], []
    ema12 = _ema_series(values, 12)
    ema26 = _ema_series(values, 26)
    dif = [ema12[i] - ema26[i] for i in range(min(len(ema12), len(ema26)))]
    dea = _ema_series(dif, 9)
    return dif, dea


def _is_strategy3_entry(closes: List[float]) -> tuple[bool, Optional[float], Optional[float], Optional[float]]:
    if len(closes) < 35:
        return False, None, None, None
    ma5_now = _ma(closes, 5)
    if ma5_now is None:
        return False, None, None, None
    dif, dea = _macd_dif_dea(closes)
    if len(dif) < 2 or len(dea) < 2:
        return False, ma5_now, None, None
    dif_prev = dif[-2]
    dea_prev = dea[-2]
    dif_now = dif[-1]
    dea_now = dea[-1]
    close_now = closes[-1]
    golden_cross = dif_now > dea_now and dif_prev <= dea_prev
    above_ma5 = close_now > ma5_now
    return golden_cross and above_ma5, ma5_now, dif_now, dea_now


def _avg_amplitude_pct(day_rows: List[dict], lookback: int = 10) -> Optional[float]:
    values: List[float] = []
    rows = day_rows[-lookback:] if len(day_rows) >= lookback else day_rows
    for row in rows:
        try:
            high = float(row.get("high"))
            low = float(row.get("low"))
            close = float(row.get("close"))
            if close <= 0:
                continue
            values.append((high - low) / close * 100.0)
        except Exception:
            continue
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _in_code3_buy_window(now: datetime) -> bool:
    # Code 3.0：14:50 - 14:57 尾盘买入（仅交易日）
    if now.weekday() >= 5:
        return False
    hm = now.hour * 100 + now.minute
    return 1450 <= hm <= 1457


def _kline_ready_flags(db, collector, code: str, today_str: str):
    """
    判定“历史30天日K + 今日分钟K(当前系统用5分钟K/合成桶)”是否就绪。
    - 日K：kline_day 取最近35条，数量>=30 即认为“30天历史日K就绪”
    - 分钟K：kline_5m 中存在当日数据，或 collector.current_bars 里有当前合成桶
    """
    day30_ok = False
    min_ok = False
    try:
        day_rows = db.get_kline_day(code, limit=35)
        day30_ok = len(day_rows) >= 30
    except Exception:
        day30_ok = False

    try:
        if collector and getattr(collector, "current_bars", None) and code in collector.current_bars:
            min_ok = True
        else:
            k5 = db.get_kline_5m(code, limit=80)
            for r in k5:
                if str(r.get("datetime", "")).startswith(today_str):
                    min_ok = True
                    break
    except Exception:
        min_ok = False

    return {"kline_day30_ok": bool(day30_ok), "kline_min_ok": bool(min_ok), "kline_ok": bool(day30_ok and min_ok)}


def _trading_elapsed_minutes(now: datetime) -> int:
    # A股交易时段：09:30-11:30, 13:00-15:00（共240分钟）
    try:
        t = now.time()
        m = t.hour * 60 + t.minute
        m_open = 9 * 60 + 30
        m_morning_end = 11 * 60 + 30
        m_afternoon_start = 13 * 60
        m_close = 15 * 60
        if m < m_open:
            return 0
        if m_open <= m <= m_morning_end:
            return m - m_open
        if m_morning_end < m < m_afternoon_start:
            return 120
        if m_afternoon_start <= m <= m_close:
            return 120 + (m - m_afternoon_start)
        return 240
    except Exception:
        return 0


def _predict_today_volume(quote_volume: Optional[float], now: datetime, in_session: bool, yest_volume: Optional[float]):
    """
    今日预测全天成交量（单位与 quote_volume 一致）：
    - 09:30-09:45：预测不稳定，按规范用昨量兜底（若无则用当前累积量）
    - 09:45后：V_pred = 当前累积量 / 已过交易分钟 * 240
    - 非交易时段：直接用当前累积量（或昨量兜底）
    """
    if quote_volume is None:
        return yest_volume
    try:
        v_now = float(quote_volume)
    except Exception:
        return yest_volume

    if not in_session:
        return v_now if v_now > 0 else yest_volume

    # 09:30-09:45
    try:
        t = now.time()
        if t.hour == 9 and 30 <= t.minute < 45:
            return yest_volume if yest_volume is not None else v_now
    except Exception:
        pass

    elapsed = _trading_elapsed_minutes(now)
    if elapsed <= 0:
        return yest_volume if yest_volume is not None else v_now
    return v_now / elapsed * 240


#
# 已移除内置三套策略提示（A/B/C）。以下成交量预测等工具函数保留，供后续“网格战法”使用。


def _day_snapshot_from_30s(db, collector, code: str, today_str: str):
    # 策略B：优先用30秒K线合成“当日日K快照”，并补上当前未落库的桶
    day_open = None
    day_close = None
    day_low = None
    try:
        k30 = db.get_kline_30s(code, limit=2000)
        if k30:
            today_30 = [r for r in k30 if str(r.get("datetime", "")).startswith(today_str)]
            current_30 = getattr(collector, "current_30s_bars", {}).get(code)
            if current_30:
                today_30.append(
                    {
                        "datetime": current_30["start"].strftime("%Y-%m-%d %H:%M:%S"),
                        "open": current_30["open"],
                        "high": current_30["high"],
                        "low": current_30["low"],
                        "close": current_30["close"],
                        "volume": current_30["volume"],
                    }
                )
            if today_30:
                day_open = float(today_30[0]["open"])
                day_close = float(today_30[-1]["close"])
                day_low = min(float(r["low"]) for r in today_30 if r.get("low") is not None)
    except Exception:
        pass
    return day_open, day_close, day_low


#
# 已移除内置三套策略提示（A/B/C）相关计算与卖出监控。


def _md_to_html(md: str) -> str:
    try:
        import markdown2

        return markdown2.markdown(md or "", extras=["tables", "fenced-code-blocks"])
    except Exception:
        # markdown2 未安装或转换失败时，退化为纯文本显示
        safe = (md or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return "<pre>" + safe + "</pre>"


def _past_volumes(day_rows, today_str: str):
    if not day_rows:
        return []
    latest_date = day_rows[-1].get("date")
    rows = day_rows[:-1] if latest_date == today_str else day_rows
    return [float(row["volume"]) for row in rows]


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse("v2/watchlist.html", {"request": request, "active_page": "watchlist"})


@router.get("/signals")
async def signals(request: Request):
    return templates.TemplateResponse("v2/signals.html", {"request": request, "active_page": "signals"})


@router.get("/positions")
async def positions(request: Request):
    return templates.TemplateResponse("v2/index.html", {"request": request, "active_page": "index"})


@router.get("/activity")
async def activity(request: Request):
    return templates.TemplateResponse("v2/activity.html", {"request": request, "active_page": "activity"})


@router.get("/funds")
async def funds(request: Request):
    return templates.TemplateResponse("fund_placeholder.html", {"request": request})


@router.get("/analyze/{code}")
async def analyze_page(request: Request, code: str):
    """自选股详情页（展示程序分析 + AI 报告）"""
    db = request.app.state.db
    name = code
    try:
        watchlist = {item["code"]: item for item in db.list_watchlist()}
        name = watchlist.get(code, {}).get("name") or code
    except Exception:
        name = code
    return templates.TemplateResponse(
        "v2/analyze.html",
        {"request": request, "active_page": "watchlist", "code": code, "name": name},
    )


def _kline_ready_flags_optimized(code: str, k5m: list, kday: list, collector, today_str: str):
    """
    优化版判定逻辑，直接从传入的列表判断，不查询数据库
    """
    day30_ok = len(kday) >= 30
    min_ok = False

    if collector and getattr(collector, "current_bars", None) and code in collector.current_bars:
        min_ok = True
    else:
        for r in k5m:
            if str(r.get("datetime", "")).startswith(today_str):
                min_ok = True
                break

    return {"kline_day30_ok": bool(day30_ok), "kline_min_ok": bool(min_ok), "kline_ok": bool(day30_ok and min_ok)}


def _fetch_watchlist_result(db, fund_flow_cache):
    """从数据库获取自选股列表数据的核心逻辑"""
    try:
        # 1. 获取自选股列表 (兼容处理)
        watchlist_rows = db.list_watchlist()
        watchlist = [dict_from_row(item) for item in watchlist_rows]
        codes = [item["code"] for item in watchlist]

        # 2. 获取快照数据 (兼容处理)
        snapshot_rows = db.get_watchlist_snapshots(codes)
        snapshots = {s["code"]: dict_from_row(s) for s in snapshot_rows}

        # 3. 获取持仓信息 (兼容处理)
        position_rows = db.list_positions()
        pos_map = {p["code"]: dict_from_row(p) for p in position_rows if p.get("code")}

        # 4. 获取资金流向
        fund_map = fund_flow_cache.get_for_codes(codes) if fund_flow_cache else {}

        result = []
        for item in watchlist:
            code = item["code"]
            snapshot = snapshots.get(code)

            if not snapshot:
                # 构造空数据
                result.append({
                    "code": code,
                    "name": item["name"],
                    "group_name": item.get("group_name") or "默认分组",
                    "price": None,
                    "change_pct": None,
                    "change_5d_pct": None,
                    "rsi": None,
                    "advice": "数据加载中...",
                    "analysis_decision": "观望",
                    "is_holding": False,
                    "main_fund_net_text": None,
                    "main_fund_net_yuan": None,
                    "main_fund_in_text": None,
                    "main_fund_out_text": None,
                    "kline_day30_ok": False,
                    "kline_min_ok": False,
                    "kline_ok": False,
                })
                continue

            pos = pos_map.get(code) or {}
            ff = fund_map.get(_code6(code)) or {}

            # 安全获取字段
            price = float(snapshot["price"]) if snapshot.get("price") is not None else None
            change_pct = float(snapshot["change_pct"]) if snapshot.get("change_pct") is not None else None
            change_5d_pct = float(snapshot["change_5d_pct"]) if snapshot.get("change_5d_pct") is not None else None
            rsi = float(snapshot["rsi"]) if snapshot.get("rsi") is not None else None

            result.append({
                "code": code,
                "name": snapshot.get("name") or item["name"],
                "group_name": item.get("group_name") or "默认分组",
                "price": price,
                "change_pct": change_pct,
                "change_5d_pct": change_5d_pct,
                "rsi": rsi,
                "advice": snapshot.get("advice") or "",
                "analysis_decision": snapshot.get("analysis_decision") or "观望",
                "is_holding": bool(pos and pos.get("status") == "HOLD"),
                "main_fund_net_text": ff.get("main_fund_net_text"),
                "main_fund_net_yuan": ff.get("main_fund_net_yuan"),
                "main_fund_in_text": ff.get("main_in_text"),
                "main_fund_out_text": ff.get("main_out_text"),
                "kline_day30_ok": bool(snapshot.get("kline_day30_ok")),
                "kline_min_ok": bool(snapshot.get("kline_min_ok")),
                "kline_ok": bool(snapshot.get("kline_ok")),
            })
        return result
    except Exception as e:
        logger.warning(f"获取快照数据失败: {e}")
        return []


def _update_watchlist_cache(db, fund_flow_cache):
    """更新全局 Watchlist 缓存"""
    try:
        data = _fetch_watchlist_result(db, fund_flow_cache)
        # 预先转换 Decimal
        processed_data = convert_decimals(data)
        GLOBAL_WATCHLIST_CACHE["data"] = processed_data
        GLOBAL_WATCHLIST_CACHE["updated_at"] = time.time()
    except Exception as e:
        logger.error(f"更新 Watchlist 缓存失败: {e}")


@router.post("/api/client_log")
async def api_client_log(request: Request):
    """接收前端回传的日志"""
    try:
        payload = await request.json()
        level = payload.get("level", "INFO")
        msg = payload.get("message", "")
        data = payload.get("data", "")

        log_msg = f"[FRONTEND] {msg} | Data: {str(data)[:500]}" # 截断数据防止日志过长

        if level == "ERROR":
            logger.error(log_msg)
        else:
            logger.info(log_msg)

        return JSONResponse({"status": "ok"})
    except Exception as e:
        logger.error(f"记录前端日志失败: {e}")
        return JSONResponse({"status": "error"})

@router.get("/api/watchlist")
def api_watchlist(request: Request, background_tasks: BackgroundTasks):
    """获取自选股列表（从快照表读取）"""
    db = request.app.state.db
    fund_flow_cache = request.app.state.fund_flow_cache
    
    try:
        # 从数据库获取真实数据
        data = _fetch_watchlist_result(db, fund_flow_cache)
        # 转换 Decimal 类型
        result = convert_decimals(data)
        return JSONResponse(result)
    except Exception as e:
        logger.error(f"获取自选股列表失败: {e}")
        return JSONResponse([])



@router.get("/api/analyze/{code}")
def api_analyze(request: Request, code: str):
    db = request.app.state.db
    collector = request.app.state.collector
    ai_reporter = request.app.state.ai_reporter

    try:
        # 优先用自选表里的名称
        watchlist = {item["code"]: item for item in db.list_watchlist()}
        name = watchlist.get(code, {}).get("name", code)

        day_rows = db.get_kline_day(code, limit=120)
        quotes = {q["code"]: q for q in db.get_quote_cache([code])}
        quote = dict_from_row(quotes.get(code))

        # 转换 volume 为 float
        volume = quote.get("volume")
        if volume is not None:
            volume = float(volume)

        analysis = analyze_trend(
            code=code,
            name=name,
            day_rows=day_rows,
            today_volume=volume,
        )
    except Exception as exc:
        logger.exception("分析失败: code=%s, err=%s", code, exc)
        name = code
        analysis = type("AnalysisFallback", (), {"decision": "N/A", "score": None, "report": f"分析失败：{exc}"})()

    force_ai = request.query_params.get("force_ai", "0") == "1"
    queued = False
    try:
        if ai_reporter and ai_reporter.is_available():
            queued = ai_reporter.enqueue_refresh(code, force=force_ai)
        ai = ai_reporter.get_cached(code) if ai_reporter else None
    except Exception as exc:
        logger.warning("AI 状态读取失败: code=%s, err=%s", code, exc)
        ai = None

    ai_payload = {
        "enabled": bool(ai_reporter and ai_reporter.is_available()),
        "ok": bool(ai and getattr(ai, "ok", False)),
        "updated_at": getattr(ai, "updated_at", None) if ai else None,
        "model": getattr(ai, "model", None) if ai else None,
        "report": getattr(ai, "report", None) if ai else None,
        "report_html": _md_to_html(getattr(ai, "report", None) if ai else None)
        if (ai and getattr(ai, "ok", False) and getattr(ai, "report", None))
        else None,
        "error": getattr(ai, "error", None) if ai else None,
        "queued": queued,
        "generating": bool(ai_reporter and ai_reporter.is_generating(code)) if ai_reporter else False,
    }
    return JSONResponse(
        convert_decimals(
            {
                "code": code,
                "name": name,
                "decision": getattr(analysis, "decision", None),
                "score": getattr(analysis, "score", None),
                "report": getattr(analysis, "report", None),
                "ai": ai_payload,
            }
        )
    )


@router.post("/api/watchlist")
async def api_add_watchlist(request: Request):
    db = request.app.state.db
    collector = request.app.state.collector
    ai_reporter = getattr(request.app.state, "ai_reporter", None)
    payload = await request.json()
    keyword = (payload.get("keyword") or "").strip()
    group_name = (payload.get("group_name") or "").strip()
    
    # CASE 1: 仅创建分组
    if not keyword and group_name:
        created = db.add_group(group_name)
        if created:
            return JSONResponse({"group_name": group_name, "message": "分组已创建", "created": True})
        else:
            return JSONResponse({"group_name": group_name, "message": "分组已存在", "created": False})

    # CASE 2: 添加股票（可能带有分组）
    if not keyword:
        raise HTTPException(status_code=400, detail="关键词不能为空")

    code = collector.normalize_code(keyword)
    info = None
    if code:
        info = collector.search_stock(code)
    if not info:
        info = collector.search_stock(keyword)
    if not info:
        raise HTTPException(status_code=404, detail="未找到股票")

    code = info["code"]
    name = info["name"]
    db.add_watchlist(code, name, datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), group_name=group_name)
    try:
        collector.sync_all()
    except Exception as exc:
        logger.warning("新增后同步失败: %s", exc)
    # 新增股票：如果还没有AI报告，立即入队生成一次，保证“详情”里可用
    if ai_reporter and ai_reporter.is_available():
        try:
            ai_reporter.enqueue_refresh(code, force=True)
        except Exception as exc:
            logger.warning("新增后入队AI失败: %s", exc)
    return JSONResponse({"code": code, "name": name, "group_name": group_name or ""})


@router.get("/api/groups")
async def api_groups(request: Request):
    """获取分组列表"""
    db = request.app.state.db
    try:
        groups = db.list_all_groups()
        return JSONResponse(groups)
    except Exception as e:
        logger.error(f"获取分组列表失败: {e}")
        return JSONResponse([])


@router.delete("/api/groups/{name}")
async def api_delete_group(request: Request, name: str):
    """删除分组，并将该分组下股票置为无分组"""
    db = request.app.state.db
    try:
        db.delete_group(name)
        return JSONResponse({"success": True})
    except Exception as exc:
        logger.exception("删除分组失败: %s", exc)
        raise HTTPException(status_code=500, detail="删除分组失败") from exc


@router.post("/api/watchlist/group")
async def api_update_watchlist_group(request: Request):
    db = request.app.state.db
    payload = await request.json()
    code = payload.get("code")
    group_name = (payload.get("group_name") or "").strip()

    if not code:
        raise HTTPException(status_code=400, detail="code不能为空")

    db.update_watchlist_group(code, group_name)
    return JSONResponse({"ok": True, "group_name": group_name or ""})


@router.get("/api/sync/status")
async def api_sync_status(request: Request):
    collector = request.app.state.collector
    ts = collector.last_sync_at.strftime("%Y-%m-%d %H:%M:%S") if collector.last_sync_at else None
    return JSONResponse({"last_sync_at": ts})


@router.get("/api/ai/status")
async def api_ai_status(request: Request):
    ai_reporter = getattr(request.app.state, "ai_reporter", None)
    if not ai_reporter:
        return JSONResponse({"enabled": False})
    try:
        return JSONResponse(ai_reporter.status())
    except Exception as exc:
        logger.warning("读取AI状态失败: %s", exc)
        return JSONResponse({"enabled": False})


def _mask_api_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:3]}***{key[-4:]}"


@router.post("/api/ai/config")
async def api_ai_config(request: Request):
    """
    在线更新 AI 配置（写入 app_config），无需重启服务。
    说明：出于安全考虑，响应不会回显完整 API Key。
    """
    db = request.app.state.db
    payload = await request.json()

    base_url = None
    api_key = None

    if "base_url" in payload:
        base_url = (payload.get("base_url") or "").strip()
    elif "openai_base_url" in payload:
        base_url = (payload.get("openai_base_url") or "").strip()

    if "api_key" in payload:
        api_key = (payload.get("api_key") or "").strip()
    elif "openai_api_key" in payload:
        api_key = (payload.get("openai_api_key") or "").strip()

    if base_url is not None:
        base_url = base_url.rstrip("/")
        if base_url.endswith("/chat/completions"):
            base_url = base_url[: -len("/chat/completions")].rstrip("/")
        db.set_app_config("AI_BASE_URL", base_url)

    if api_key is not None:
        db.set_app_config("AI_API_KEY", api_key)

    ai_reporter = getattr(request.app.state, "ai_reporter", None)
    status = ai_reporter.status() if ai_reporter else {"enabled": False}

    return JSONResponse(
        {
            "ok": True,
            "base_url": status.get("base_url"),
            "has_api_key": bool(status.get("has_api_key")),
            "api_key_preview": _mask_api_key(api_key or ""),
        }
    )


@router.post("/api/sync")
async def api_sync(request: Request):
    collector = request.app.state.collector
    try:
        collector.sync_all()
    except Exception as exc:
        logger.exception("手动同步失败: %s", exc)
        raise HTTPException(status_code=500, detail="同步失败，请查看日志") from exc
    ts = collector.last_sync_at.strftime("%Y-%m-%d %H:%M:%S") if collector.last_sync_at else None
    return JSONResponse({"ok": True, "last_sync_at": ts})


@router.delete("/api/watchlist/{code}")
async def api_delete_watchlist(request: Request, code: str):
    db = request.app.state.db
    db.remove_watchlist(code)
    return JSONResponse({"ok": True})


@router.get("/api/signals")
async def api_signals(request: Request):
    """获取网格策略监控信息"""
    db = request.app.state.db
    
    try:
        # 从数据库读取所有持仓（包括已清仓的）
        position_rows = db.list_positions()
        positions = [dict_from_row(p) for p in position_rows]
        
        # 获取当前价格
        codes = [p["code"] for p in positions if p.get("code")]
        quotes = {q["code"]: dict_from_row(q) for q in db.get_quote_cache(codes)}
        
        strategies = []
        for pos in positions:
            code = pos.get("code")
            if not code:
                continue
            
            # 从 grid_config 表读取网格配置
            grid_config = dict_from_row(db.get_grid_config(code))
            
            quote = quotes.get(code, {})
            price = float(quote.get("price", 0)) if quote.get("price") else 0.0
            prev_close = float(quote.get("prev_close", 0)) if quote.get("prev_close") else price
            change_pct = ((price - prev_close) / prev_close * 100) if prev_close > 0 else 0.0
            
            # 如果有网格配置，使用配置的值；否则显示 None
            if grid_config:
                upper = float(grid_config.get("upper")) if grid_config.get("upper") else None
                lower = float(grid_config.get("lower")) if grid_config.get("lower") else None
                step = float(grid_config.get("step")) if grid_config.get("step") else None
                
                # ⭐ 固定网格：基于 base_price 生成网格线，不随 current_price 变化
                avg_cost = float(pos.get("avg_cost") or 0) if pos.get("avg_cost") is not None else 0.0
                base_price = float(grid_config.get("base_price") or 0) if grid_config.get("base_price") else 0.0
                if base_price <= 0:
                    base_price = avg_cost if avg_cost > 0 else price

                if upper and lower and step and price and base_price:
                    next_buy = GridCalculator.calculate_next_buy_price(price, base_price, float(step), float(lower))
                    next_sell = GridCalculator.calculate_next_sell_price(price, base_price, float(step), float(upper))
                    next_buy = round(float(next_buy), 2) if next_buy is not None else None
                    next_sell = round(float(next_sell), 2) if next_sell is not None else None
                else:
                    next_buy = None
                    next_sell = None
            else:
                upper = None
                lower = None
                step = None
                next_buy = None
                next_sell = None
            
            status = pos.get("status", "HOLD")
            
            strategies.append({
                "code": code,
                "name": pos.get("name", ""),
                "current_price": round(price, 2),
                "change_pct": round(change_pct, 2),
                "upper": upper,
                "lower": lower,
                "step": step,
                "next_buy": next_buy,
                "next_sell": next_sell,
                "status": "SOLD" if status == "SOLD" else ("MONITORING" if grid_config else "NOT_CONFIGURED")
            })
        
        return JSONResponse({"ok": True, "strategies": strategies})
    except Exception as e:
        logger.error(f"获取网格策略信息失败: {e}")
        return JSONResponse({"ok": False, "strategies": []})


@router.get("/api/signals/golden-cross-scan")
async def api_scan_golden_cross(request: Request):
    """
    扫描“策略3入场信号”：
    - 范围仅限自选（股票/ETF）
    - 条件：当日（当前）MACD 金叉且收盘/现价在 MA5 上方
    """
    db = request.app.state.db
    collector = request.app.state.collector
    now = datetime.now(TZ)
    today_str = now.strftime("%Y-%m-%d")

    # 先拉一次实时行情，确保“立即扫描”尽量使用当前价
    try:
        collector.refresh_quotes_and_kline()
    except Exception as exc:
        logger.warning("金叉扫描前刷新行情失败: %s", exc)

    watchlist = db.list_watchlist()
    if not watchlist:
        return JSONResponse({"ok": True, "scanned": 0, "count": 0, "items": [], "scan_time": now.strftime("%Y-%m-%d %H:%M:%S")})

    codes = [item.get("code") for item in watchlist if item.get("code")]
    quotes = {q["code"]: dict_from_row(q) for q in db.get_quote_cache(codes)}

    hits = []
    in_buy_window = _in_code3_buy_window(now)
    scanned = 0
    for item in watchlist:
        code = item.get("code")
        if not code:
            continue
        scanned += 1
        name = item.get("name") or code
        rows = db.get_kline_day(code, limit=180)
        closes: List[float] = []
        dates: List[str] = []
        for row in rows:
            try:
                dates.append(str(row.get("date") or ""))
                closes.append(float(row.get("close")))
            except Exception:
                continue
        if len(closes) < 35:
            continue

        quote = quotes.get(code, {})
        quote_price = quote.get("price")
        if quote_price is not None:
            try:
                current_price = float(quote_price)
                if dates and dates[-1] == today_str:
                    closes[-1] = current_price
                else:
                    closes.append(current_price)
                    dates.append(today_str)
            except Exception:
                pass

        ok, ma5_now, dif_now, dea_now = _is_strategy3_entry(closes)
        if not ok:
            continue
        avg_amp = _avg_amplitude_pct(rows, lookback=10)
        stop_loss_pct = 5 if (avg_amp is not None and avg_amp > 3.5) else 4
        entry_price = float(closes[-1])
        tp35_price = round(entry_price * 1.035, 3)
        tp5_price = round(entry_price * 1.05, 3)
        stop_price = round(entry_price * (1.0 - stop_loss_pct / 100.0), 3)
        hits.append(
            {
                "code": code,
                "name": name,
                "group_name": item.get("group_name") or "",
                "price": round(entry_price, 3),
                "ma5": round(ma5_now, 3) if ma5_now is not None else None,
                "dif": round(dif_now, 5) if dif_now is not None else None,
                "dea": round(dea_now, 5) if dea_now is not None else None,
                "signal_date": dates[-1] if dates else today_str,
                "signal": "金叉且站上MA5",
                "avg_amplitude_pct": avg_amp,
                "dynamic_stop_loss_pct": stop_loss_pct,
                "tp35_price": tp35_price,
                "tp5_price": tp5_price,
                "stop_price": stop_price,
                "in_buy_window": in_buy_window,
                "buy_window": "14:50-14:57",
                "exit_plan": [
                    "T+1起：盘中触及+3.5%先卖50%",
                    "T+1起：盘中触及+5%强制清仓",
                    f"动态止损：盘中触及-{stop_loss_pct}%强平",
                    "T+5收盘：若仍持仓强制清仓",
                ],
            }
        )

    return JSONResponse(
        {
            "ok": True,
            "scanned": scanned,
            "count": len(hits),
            "items": hits,
            "scan_time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "in_buy_window": in_buy_window,
            "buy_window": "14:50-14:57",
        }
    )


@router.post("/api/buy")
async def api_buy(request: Request):
    db = request.app.state.db
    payload = await request.json()
    code = payload.get("code")
    price = payload.get("price")
    quantity = payload.get("quantity")
    strategy_type = payload.get("strategy_type") or ""
    if not code or not quantity:
        raise HTTPException(status_code=400, detail="参数缺失")

    if price is None:
        quote_list = db.get_quote_cache([code])
        quote = quote_list[0] if quote_list else None
        price = quote["price"] if quote else None
    if price is None:
        raise HTTPException(status_code=400, detail="无法获取价格")

    watchlist = {item["code"]: item for item in db.list_watchlist()}
    name = watchlist.get(code, {}).get("name", code)

    buy_time = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    buy_price = float(price)
    qty = float(quantity)

    target_sell_price = None
    stop_loss_price = None
    planned_sell_time = None
    sell_plan = None

    # 简化“下一交易日”（仅跳过周末，不处理法定假日）
    def next_trading_day(d: datetime) -> datetime:
        n = d + timedelta(days=1)
        while n.weekday() >= 5:
            n += timedelta(days=1)
        return n

    if strategy_type == "Midday":
        target_sell_price = round(buy_price * 1.025, 3)
        planned = next_trading_day(datetime.now(TZ))
        planned_sell_time = planned.strftime("%Y-%m-%d") + " 09:30"
        sell_plan = "次日开盘挂单+2.5%止盈；若14:55未成交提示市价平仓。"
    elif strategy_type == "Closing":
        planned = next_trading_day(datetime.now(TZ))
        planned_sell_time = planned.strftime("%Y-%m-%d") + " 14:55"
        sell_plan = "次日14:55无论盈亏提示平仓。"

    result = db.upsert_buy_position(
        code=code,
        name=name,
        strategy_type=strategy_type,
        price=buy_price,
        quantity=qty,
        buy_time=buy_time,
        target_sell_price=target_sell_price,
        stop_loss_price=stop_loss_price,
        planned_sell_time=planned_sell_time,
        sell_plan=sell_plan,
    )

    # 网格策略由数据采集端自动管理，Web 端不再主动触发
    logger.info(f"[{code}] 买入完成，等待数据采集端更新网格策略")

    return JSONResponse(convert_decimals(result))


@router.post("/api/sell")
async def api_sell(request: Request):
    db = request.app.state.db
    payload = await request.json()
    code = payload.get("code")
    price = payload.get("price")
    quantity = payload.get("quantity")
    if not code or not quantity:
        raise HTTPException(status_code=400, detail="参数缺失")

    if price is None:
        quote_list = db.get_quote_cache([code])
        quote = quote_list[0] if quote_list else None
        price = quote["price"] if quote else None
    if price is None:
        raise HTTPException(status_code=400, detail="无法获取价格")

    try:
        result = db.upsert_sell_position(
            code=code,
            price=float(price),
            quantity=float(quantity),
            sell_time=datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),
        )

        # 卖出后，如果还有持仓，也需要评估网格策略（因为成本可能变动，或者需要新的网格区间）
        # 如果已清仓，则无需重置网格
        # 网格策略由数据采集端自动管理，Web 端不再主动触发
        logger.info(f"[{code}] 卖出完成，等待数据采集端更新网格策略")

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(convert_decimals(result))


@router.post("/api/position/delete")
async def api_delete_position(request: Request):
    """删除持仓记录"""
    db = request.app.state.db
    payload = await request.json()
    code = payload.get("code")
    
    if not code:
        raise HTTPException(status_code=400, detail="参数缺失：code")
    
    try:
        # 删除持仓记录
        db.delete_position(code)
        
        # 同时删除网格配置
        db.delete_grid_config(code)
        
        logger.info(f"[{code}] 持仓记录已删除")
        return JSONResponse({"success": True, "message": "删除成功"})
    except Exception as e:
        logger.error(f"[{code}] 删除持仓失败: {e}")
        raise HTTPException(status_code=500, detail=f"删除失败: {str(e)}")


@router.get("/api/positions")
def api_positions(request: Request):
    """获取持仓列表"""
    db = request.app.state.db
    collector = request.app.state.collector
    
    try:
        # 从数据库读取持仓数据
        position_rows = db.list_positions()
        positions = [dict_from_row(p) for p in position_rows]
        
        # 获取当前价格
        codes = [p["code"] for p in positions if p.get("code")]
        quotes = {q["code"]: dict_from_row(q) for q in db.get_quote_cache(codes)}
        
        holdings = []
        cleared = []
        total_market_value = 0.0
        total_cost_value = 0.0
        total_today_pnl = 0.0
        total_pnl = 0.0
        
        for pos in positions:
            code = pos.get("code")
            if not code:
                continue
                
            quote = quotes.get(code, {})
            price = float(quote.get("price", 0)) if quote.get("price") else 0.0
            avg_cost = float(pos.get("avg_cost", 0)) if pos.get("avg_cost") else 0.0
            quantity = int(pos.get("quantity", 0)) if pos.get("quantity") else 0
            status = pos.get("status", "HOLD")
            
            if status == "HOLD" and quantity > 0:
                # 持仓中
                market_value = price * quantity
                cost_value = avg_cost * quantity
                pnl = market_value - cost_value
                pnl_pct = (pnl / cost_value * 100) if cost_value > 0 else 0.0
                
                prev_close = float(quote.get("prev_close", 0)) if quote.get("prev_close") else price
                today_change_pct = ((price - prev_close) / prev_close * 100) if prev_close > 0 else 0.0
                today_pnl = (price - prev_close) * quantity if prev_close > 0 else 0.0
                
                total_market_value += market_value
                total_cost_value += cost_value
                total_today_pnl += today_pnl
                total_pnl += pnl
                
                holdings.append({
                    "code": code,
                    "name": pos.get("name", ""),
                    "avg_cost": round(avg_cost, 2),
                    "quantity": quantity,
                    "price": round(price, 2),
                    "market_value": round(market_value, 2),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "today_change_pct": round(today_change_pct, 2),
                    "today_pnl": round(today_pnl, 2),
                    "position_weight": 0.0,  # 稍后计算
                    "status": status,
                    "grid_next_buy": pos.get("grid_next_buy"),
                    "grid_next_sell": pos.get("grid_next_sell"),
                    "grid_step": pos.get("grid_step"),
                    "grid_upper": pos.get("grid_upper"),
                    "grid_lower": pos.get("grid_lower"),
                })
            elif status == "SOLD":
                # 已清仓
                sell_price = float(pos.get("sell_price", 0)) if pos.get("sell_price") else 0.0
                cleared_change_pct = ((price - sell_price) / sell_price * 100) if sell_price > 0 else 0.0
                
                cleared.append({
                    "code": code,
                    "name": pos.get("name", ""),
                    "avg_cost": round(avg_cost, 2),
                    "quantity": 0,
                    "price": round(price, 2),
                    "pnl": round(float(pos.get("pnl", 0)), 2) if pos.get("pnl") else 0.0,
                    "today_pnl": 0.0,
                    "status": status,
                    "sell_price": round(sell_price, 2),
                    "cleared_change_pct": round(cleared_change_pct, 2),
                })
        
        # 计算持仓权重
        if total_market_value > 0:
            for h in holdings:
                h["position_weight"] = round(h["market_value"] / total_market_value * 100, 2)
        
        total_pnl_pct = (total_pnl / total_cost_value * 100) if total_cost_value > 0 else 0.0
        
        result = {
            "positions": holdings,
            "cleared": cleared,
            "total_market_value": round(total_market_value, 2),
            "total_cost_value": round(total_cost_value, 2),
            "total_today_pnl": round(total_today_pnl, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl_pct, 2)
        }
        
        return JSONResponse(convert_decimals(result))
    except Exception as e:
        logger.error(f"获取持仓列表失败: {e}")
        return JSONResponse({
            "positions": [],
            "cleared": [],
            "total_market_value": 0.0,
            "total_cost_value": 0.0,
            "total_today_pnl": 0.0,
            "total_pnl": 0.0,
            "total_pnl_pct": 0.0
        })


@router.get("/api/config")
async def api_config(request: Request):
    collector = request.app.state.collector
    return JSONResponse({"refresh_interval": collector.refresh_interval})


@router.post("/api/config/refresh")
async def api_refresh_config(request: Request):
    collector = request.app.state.collector
    payload = await request.json()
    seconds = int(payload.get("seconds", 0))
    if seconds not in REFRESH_INTERVAL_OPTIONS:
        raise HTTPException(status_code=400, detail="仅支持30或60秒")
    collector.set_refresh_interval(seconds)
    return JSONResponse({"refresh_interval": collector.refresh_interval})


# ==============================
# 异动监控 API
# ==============================

@router.get("/api/anomaly/signals")
async def api_anomaly_signals(request: Request):
    """获取今日异动警报记录"""
    db = request.app.state.db
    limit = int(request.query_params.get("limit", 20))
    # 仅返回价格异动（资金流异动已移除），避免历史记录影响展示
    signals = db.get_today_anomaly_signals(limit=limit, types=["PRICE_ANOMALY"])
    return JSONResponse(convert_decimals({"success": True, "data": signals}))

@router.get("/api/anomaly/config/{code}")
async def api_get_anomaly_config(request: Request, code: str):
    """获取个股异动监控配置"""
    db = request.app.state.db
    config = db.get_anomaly_config(code)
    if not config:
        # 返回默认配置
        return JSONResponse({"success": True, "data": {
            "code": code,
            "price_threshold": 1.5,
            "is_enabled": 1
        }})
    return JSONResponse(convert_decimals({"success": True, "data": config}))

@router.get("/api/anomaly/candidates")
async def api_anomaly_candidates(request: Request):
    """异动监控可选股票：仅持仓或自选股中的股票"""
    db = request.app.state.db
    try:
        watchlist_rows = db.list_watchlist()
        watchlist = [dict_from_row(r) for r in watchlist_rows]
        pos_rows = db.list_positions()
        positions = [dict_from_row(r) for r in pos_rows]

        m = {}
        for item in watchlist:
            code = item.get("code")
            if not code:
                continue
            m[code] = {"code": code, "name": item.get("name") or ""}
        for item in positions:
            code = item.get("code")
            if not code:
                continue
            if code not in m:
                m[code] = {"code": code, "name": item.get("name") or ""}
            else:
                if not m[code].get("name") and item.get("name"):
                    m[code]["name"] = item.get("name") or ""

        data = sorted(m.values(), key=lambda x: x["code"])
        return JSONResponse({"success": True, "data": data})
    except Exception as exc:
        logger.exception("读取异动候选股票失败: %s", exc)
        return JSONResponse({"success": False, "data": []})


@router.get("/api/anomaly/configs")
async def api_anomaly_configs(request: Request):
    """获取当前异动监控配置列表（仅 enabled=true）"""
    db = request.app.state.db
    try:
        rows = db.list_anomaly_configs(enabled_only=True)
        configs = [dict_from_row(r) for r in rows]
        # 补充名称（来自自选股优先，其次持仓）
        watchlist = {r["code"]: dict_from_row(r) for r in db.list_watchlist()}
        positions = {r["code"]: dict_from_row(r) for r in db.list_positions()}
        for cfg in configs:
            code = cfg.get("code")
            cfg["name"] = (watchlist.get(code) or positions.get(code) or {}).get("name") or ""
        return JSONResponse(convert_decimals({"success": True, "data": configs}))
    except Exception as exc:
        logger.exception("读取异动配置列表失败: %s", exc)
        return JSONResponse({"success": False, "data": []})


@router.delete("/api/anomaly/config/{code}")
async def api_delete_anomaly_config(request: Request, code: str):
    """删除异动监控配置（删除后不再监控该股票）"""
    db = request.app.state.db
    try:
        db.delete_anomaly_config(code)
        return JSONResponse({"success": True})
    except Exception as exc:
        logger.exception("删除异动配置失败: %s", exc)
        raise HTTPException(status_code=500, detail="删除失败") from exc

@router.post("/api/anomaly/config")
async def api_save_anomaly_config(request: Request):
    """保存个股异动监控配置"""
    db = request.app.state.db
    payload = await request.json()
    code = payload.get("code")
    price_threshold = payload.get("price_threshold")
    is_enabled = payload.get("is_enabled", True)

    if not code or price_threshold is None:
        return JSONResponse({"success": False, "message": "参数缺失"}, status_code=400)

    # 内部默认 fund_threshold 为 0 或 保持不变，但不再受外部控制
    db.upsert_anomaly_config(code, float(price_threshold), 0.0, bool(is_enabled))
    return JSONResponse({"success": True, "message": "配置已保存"})


# ==============================
# 网格交易提醒 API
# ==============================

@router.get("/api/grid/configs")
async def api_grid_configs(request: Request):
    """获取所有网格配置及其实时提醒状态"""
    db = request.app.state.db
    service = GridConfigService(db)
    
    try:
        configs = service.get_all_configs_with_alerts()
        return JSONResponse(convert_decimals({"success": True, "data": configs}))
    except Exception as exc:
        logger.exception("获取网格配置失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "获取配置失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )


@router.post("/api/grid/config")
async def api_grid_config_save(request: Request):
    """添加或更新网格配置"""
    db = request.app.state.db
    service = GridConfigService(db)
    
    try:
        payload = await request.json()
        code = payload.get("code")
        upper = payload.get("upper")
        lower = payload.get("lower")
        step = payload.get("step")
        trade_num = payload.get("trade_num")
        
        if not all([code, upper is not None, lower is not None, step is not None, trade_num is not None]):
            return JSONResponse(
                {"success": False, "message": "参数缺失", "error_code": "MISSING_PARAMS"},
                status_code=400
            )
        
        result = service.save_config(
            code=str(code),
            upper=float(upper),
            lower=float(lower),
            step=float(step),
            trade_num=int(trade_num)
        )
        
        return JSONResponse(convert_decimals({"success": True, "message": "网格配置已保存", "data": result}))
        
    except ValueError as exc:
        return JSONResponse(
            {"success": False, "message": str(exc), "error_code": "VALIDATION_ERROR"},
            status_code=400
        )
    except Exception as exc:
        logger.exception("保存网格配置失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "保存失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )


@router.delete("/api/grid/config/{code}")
async def api_grid_config_delete(request: Request, code: str):
    """删除指定股票的网格配置"""
    db = request.app.state.db
    service = GridConfigService(db)
    
    try:
        success = service.delete_config(code)
        
        if success:
            return JSONResponse({"success": True, "message": "网格配置已删除"})
        else:
            return JSONResponse(
                {"success": False, "message": "配置不存在", "error_code": "NOT_FOUND"},
                status_code=404
            )
            
    except Exception as exc:
        logger.exception("删除网格配置失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "删除失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )


@router.post("/api/grid/auto-calculate")
async def api_grid_auto_calculate(request: Request):
    """自动计算网格参数并保存"""
    db = request.app.state.db
    service = GridConfigService(db)
    
    try:
        payload = await request.json()
        code = payload.get("code")
        
        if not code:
            return JSONResponse(
                {"success": False, "message": "参数缺失", "error_code": "MISSING_PARAMS"},
                status_code=400
            )
        
        # 获取当前价格作为基准价
        quotes = db.get_quote_cache([code])
        if not quotes:
            return JSONResponse(
                {"success": False, "message": f"无法获取股票 {code} 的当前价格", "error_code": "PRICE_NOT_AVAILABLE"},
                status_code=400
            )
        
        current_price = quotes[0]['price']
        
        # 自动计算网格参数
        from engine.grid_auto_calculator import GridAutoCalculator
        auto_calc = GridAutoCalculator(db)
        params = auto_calc.calculate_grid_params(code, current_price)
        
        # 保存配置
        result = service.save_config(
            code=str(code),
            upper=float(params['upper']),
            lower=float(params['lower']),
            step=float(params['step']),
            trade_num=100  # 默认每次交易100股
        )
        
        # 添加额外信息
        result['vol_type'] = params.get('vol_type')
        result['method'] = params.get('method')
        result['atr_ratio'] = params.get('atr_ratio')
        
        return JSONResponse(convert_decimals({
            "success": True,
            "message": "网格参数已自动计算并保存",
            "data": result
        }))
        
    except ValueError as exc:
        return JSONResponse(
            {"success": False, "message": str(exc), "error_code": "VALIDATION_ERROR"},
            status_code=400
        )
    except Exception as exc:
        logger.exception("自动计算网格参数失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "计算失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )


@router.post("/api/grid/check")
async def api_grid_check(request: Request):
    """手动触发网格策略检查"""
    grid_monitor = request.app.state.grid_monitor
    
    try:
        reset_list = grid_monitor.manual_check()
        
        return JSONResponse({
            "success": True,
            "message": f"检查完成，共重置 {len(reset_list)} 个策略",
            "data": {
                "reset_count": len(reset_list),
                "reset_list": reset_list
            }
        })
        
    except Exception as exc:
        logger.exception("网格策略检查失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "检查失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )


@router.get("/api/grid/monitor/status")
async def api_grid_monitor_status(request: Request):
    """获取网格监控状态"""
    grid_monitor = request.app.state.grid_monitor
    
    try:
        return JSONResponse({
            "success": True,
            "data": {
                "is_running": grid_monitor.thread and grid_monitor.thread.is_alive(),
                "last_check_date": str(grid_monitor.last_check_date) if grid_monitor.last_check_date else None,
                "check_time": grid_monitor.check_time.strftime("%H:%M")
            }
        })
        
    except Exception as exc:
        logger.exception("获取监控状态失败: %s", exc)
        return JSONResponse(
            {"success": False, "message": "获取状态失败", "error_code": "SERVER_ERROR"},
            status_code=500
        )
