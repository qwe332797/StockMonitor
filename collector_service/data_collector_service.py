"""
数据采集服务（独立进程）

职责：
- 实时采集股票数据（30秒K线、5分钟K线、日K线）
- 生成 AI 报告
- 执行网格监控
- 更新自选股分析快照
- 将所有数据存储到 MySQL 数据库

运行方式：
    python data_collector_service.py

特性：
- 独立于 Web 服务运行
- 可长期后台运行，不受 Web 服务重启影响
- 数据持续写入 MySQL，Web 服务随时可读
"""

import logging
import time
import signal
import sys
from pathlib import Path

from config import DB_PATH, LOG_PATH, BASE_DIR
from database.db_manager import DBManager
from engine.collector import Collector
from engine.ai_reporter import AIReporter
from engine.grid_monitor import GridMonitor
from engine.fund_flow import FundFlowCache
from engine.snapshot_updater import SnapshotUpdater

# 配置日志
logging.basicConfig(
    filename=str(LOG_PATH.parent / "data_collector.log"),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
console = logging.StreamHandler()
console.setLevel(logging.INFO)
logging.getLogger('').addHandler(console)

logger = logging.getLogger(__name__)


class DataCollectorService:
    def __init__(self):
        logger.info("初始化数据采集服务...")

        # 初始化数据库连接
        self.db = DBManager(DB_PATH)

        # 初始化采集器
        self.collector = Collector(self.db)

        # 初始化 AI 报告生成器
        self.ai_reporter = AIReporter(self.db, self.collector)

        # 初始化资金流向缓存（可选）
        from config import FUND_FLOW_ENABLED
        if FUND_FLOW_ENABLED:
            self.fund_flow_cache = FundFlowCache()
            logger.info("资金流向功能已启用")
        else:
            self.fund_flow_cache = None
            logger.info("资金流向功能已禁用")

        # 初始化网格监控
        self.grid_monitor = GridMonitor(self.db)
        
        # 初始化快照更新器
        self.snapshot_updater = SnapshotUpdater(self.db, self.collector, update_interval=30)

        self.running = False

    def start(self):
        """启动所有数据采集任务"""
        logger.info("=" * 60)
        logger.info("数据采集服务启动中...")
        logger.info("=" * 60)

        try:
            # 冷启动：加载历史数据
            logger.info("执行冷启动：加载历史数据...")
            self.collector.cold_start()

            # 启动实时采集
            logger.info("启动实时数据采集...")
            self.collector.start()

            # 启动 AI 报告后台任务
            logger.info("启动 AI 报告生成器...")
            self.ai_reporter.start_background()

            # 启动网格监控
            logger.info("启动网格交易监控...")
            self.grid_monitor.start()
            
            # 启动快照更新器
            logger.info("启动自选股快照更新器...")
            self.snapshot_updater.start()

            self.running = True
            logger.info("=" * 60)
            logger.info("数据采集服务已成功启动！")
            logger.info("按 Ctrl+C 停止服务")
            logger.info("=" * 60)

            # 保持服务运行
            while self.running:
                time.sleep(1)

        except KeyboardInterrupt:
            logger.info("\n收到停止信号...")
            self.stop()
        except Exception as e:
            logger.error(f"服务运行出错: {e}", exc_info=True)
            self.stop()
            sys.exit(1)

    def stop(self):
        """停止所有数据采集任务"""
        logger.info("=" * 60)
        logger.info("数据采集服务停止中...")
        logger.info("=" * 60)

        self.running = False

        try:
            logger.info("停止实时数据采集...")
            self.collector.stop()

            logger.info("停止 AI 报告生成器...")
            self.ai_reporter.stop_background()

            logger.info("停止网格交易监控...")
            self.grid_monitor.stop()
            
            logger.info("停止快照更新器...")
            self.snapshot_updater.stop()

            logger.info("=" * 60)
            logger.info("数据采集服务已安全停止")
            logger.info("=" * 60)
        except Exception as e:
            logger.error(f"停止服务时出错: {e}", exc_info=True)

    def handle_signal(self, signum, frame):
        """处理系统信号"""
        logger.info(f"\n收到系统信号 {signum}，准备停止服务...")
        self.stop()
        sys.exit(0)


def main():
    service = DataCollectorService()

    # 注册信号处理器
    signal.signal(signal.SIGINT, service.handle_signal)
    signal.signal(signal.SIGTERM, service.handle_signal)

    # 启动服务
    service.start()


if __name__ == "__main__":
    main()
