import logging
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config import DB_PATH, LOG_PATH, BASE_DIR
from database.db_manager import DBManager
from engine.ai_reporter import AIReporter
from engine.collector import Collector
from engine.fund_flow import FundFlowCache
from engine.grid_monitor import GridMonitor
from web.routes import router


def create_app() -> FastAPI:
    logging.basicConfig(
        filename=str(LOG_PATH),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = FastAPI(title="Personal Stock Quant Monitor")
    
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "web" / "static")), name="static")

    db = DBManager(DB_PATH)
    db.init_db()
    collector = Collector(db)
    ai_reporter = AIReporter(db, collector)
    
    # ⭐ 修复：资金流向功能可选
    from config import FUND_FLOW_ENABLED
    if FUND_FLOW_ENABLED:
        fund_flow_cache = FundFlowCache()
        logging.info("资金流向功能已启用")
    else:
        fund_flow_cache = None
        logging.info("资金流向功能已禁用（可在 .env 中设置 FUND_FLOW_ENABLED=true 启用）")
    
    grid_monitor = GridMonitor(db)

    app.state.db = db
    app.state.collector = collector
    app.state.ai_reporter = ai_reporter
    app.state.fund_flow_cache = fund_flow_cache
    app.state.grid_monitor = grid_monitor

    @app.on_event("startup")
    async def startup_event():
        collector.cold_start()
        collector.start()
        ai_reporter.start_background()
        grid_monitor.start()

    @app.on_event("shutdown")
    async def shutdown_event():
        collector.stop()
        ai_reporter.stop_background()
        grid_monitor.stop()

    app.include_router(router)
    return app
