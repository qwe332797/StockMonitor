# -*- coding: utf-8 -*-
"""
Web 后台服务（独立进程）

职责：
- 提供 FastAPI 接口
- 提供前端界面
- 从 MySQL 读取数据并展示
- 处理用户请求（添加自选股、查看报告等）

运行方式：
    python web_server.py
    或
    python web_server.py --reload  # 开发模式，代码修改自动重载

特性：
- 独立于数据采集服务运行
- 可随时重启调试，不影响数据采集
- 从 MySQL 读取实时数据
"""

import os
import argparse
import logging
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config import DB_PATH, LOG_PATH, BASE_DIR
from database.db_manager import DBManager
from engine.collector import Collector
from engine.ai_reporter import AIReporter
from engine.fund_flow import FundFlowCache
from engine.grid_monitor import GridMonitor
from engine.anomaly_monitor import AnomalyMonitor
from web.routes import router, _update_watchlist_cache


# 配置日志
logging.basicConfig(
    filename=str(LOG_PATH.parent / "web_server.log"),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


def create_web_app():
    """创建纯 Web 服务应用（不启动数据采集）"""

    app = FastAPI(
        title="Personal Stock Quant Monitor - Web Service"
    )

    # 挂载静态文件
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "web" / "static")), name="static")

    # 初始化数据库连接（只读模式）
    db = DBManager(DB_PATH)

    # 初始化 Collector（仅用于按需查询，不启动后台任务）
    collector = Collector(db)

    # 初始化 AI Reporter（仅用于查询现有报告，不启动后台生成）
    ai_reporter = AIReporter(db, collector)

    # 初始化资金流向缓存（可选）
    from config import FUND_FLOW_ENABLED
    if FUND_FLOW_ENABLED:
        fund_flow_cache = FundFlowCache()
        logger.info("资金流向功能已启用")
    else:
        fund_flow_cache = None
        logger.info("资金流向功能已禁用")

    # 初始化网格监控（仅用于查询，不启动后台监控）
    grid_monitor = GridMonitor(db)

    # 初始化异动监控引擎
    anomaly_monitor = AnomalyMonitor(db, collector, fund_flow_cache)
    anomaly_monitor.start()

    # 将服务注入到 app.state 供路由使用
    app.state.db = db
    app.state.collector = collector
    app.state.ai_reporter = ai_reporter
    app.state.fund_flow_cache = fund_flow_cache
    app.state.grid_monitor = grid_monitor
    app.state.anomaly_monitor = anomaly_monitor

    @app.on_event("startup")
    async def startup_event():
        # 启动 worker：用于处理 /api/analyze?force_ai=1 的按需生成队列
        try:
            ai_reporter.start_worker_only()
        except Exception as exc:
            logger.warning("启动 AI worker 失败: %s", exc)

    @app.on_event("shutdown")
    async def shutdown_event():
        try:
            ai_reporter.stop_background()
        except Exception:
            pass

    # 注册路由
    app.include_router(router)

    return app


def main():
    parser = argparse.ArgumentParser(description="股票监控系统 - Web 服务")
    parser.add_argument("--host", default="0.0.0.0", help="绑定主机地址")
    parser.add_argument("--port", type=int, default=8000, help="绑定端口")
    parser.add_argument("--reload", action="store_true", help="启用自动重载（开发模式）")

    args = parser.parse_args()

    logger.info("启动 Web 服务: http://%s:%d" % (args.host, args.port))

    # 创建 app 实例
    app = create_web_app()

    # 直接运行（不使用 reload 或 workers）
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        timeout_keep_alive=5,
        limit_concurrency=1000,
        backlog=2048
    )


if __name__ == "__main__":
    main()
