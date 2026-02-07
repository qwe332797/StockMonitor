"""
新的 api_watchlist 函数 - 使用快照数据
复制这个函数替换 routes.py 中的旧函数
"""

@router.get("/api/watchlist")
async def api_watchlist(request: Request):
    """获取自选股列表（使用快照数据）"""
    db = request.app.state.db
    fund_flow_cache = getattr(request.app.state, "fund_flow_cache", None)
    
    # 获取自选股列表
    watchlist = db.list_watchlist()
    codes = [item["code"] for item in watchlist]
    
    # 从快照表读取预计算的分析结果
    snapshots = {s["code"]: s for s in db.get_watchlist_snapshots(codes)}
    
    # 获取持仓信息
    positions = db.list_positions()
    pos_map = {p.get("code"): p for p in positions if p.get("code")}
    
    # 获取资金流向
    fund_map = fund_flow_cache.get_for_codes(codes) if fund_flow_cache else {}
    
    result = []
    for item in watchlist:
        code = item["code"]
        snapshot = snapshots.get(code)
        
        if not snapshot:
            # 如果快照不存在，返回基础信息
            logger.warning(f"快照数据不存在: {code}")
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
        
        result.append({
            "code": code,
            "name": snapshot["name"],
            "group_name": item.get("group_name") or "默认分组",
            "price": float(snapshot["price"]) if snapshot.get("price") else None,
            "change_pct": float(snapshot["change_pct"]) if snapshot.get("change_pct") else None,
            "change_5d_pct": float(snapshot["change_5d_pct"]) if snapshot.get("change_5d_pct") else None,
            "rsi": float(snapshot["rsi"]) if snapshot.get("rsi") else None,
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
    
    return JSONResponse(convert_decimals(result))
