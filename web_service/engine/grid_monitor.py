"""
网格策略监控服务
定时执行每日检查，触发策略重置
"""
import logging
import threading
import time
from typing import Dict, List
from datetime import datetime, time as dt_time
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo
from database.db_manager import DBManager
from engine.grid_reset_service import GridResetService

logger = logging.getLogger(__name__)


class GridMonitor:
    """网格策略监控器"""
    
    def __init__(self, db: DBManager, timezone: str = "Asia/Shanghai"):
        self.db = db
        self.reset_service = GridResetService(db)
        self.timezone = ZoneInfo(timezone)
        self.stop_event = threading.Event()
        self.thread = None
        
        # 每日检查时间：收盘后15:05（确保日K数据已生成）
        self.check_time = dt_time(15, 5)
        self.last_check_date = None
    
    def start(self):
        """启动监控线程"""
        if self.thread and self.thread.is_alive():
            logger.warning("网格监控已在运行")
            return
        
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        logger.info("网格监控已启动")
    
    def stop(self):
        """停止监控线程"""
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        logger.info("网格监控已停止")
    
    def _run(self):
        """监控主循环"""
        while not self.stop_event.is_set():
            try:
                now = datetime.now(self.timezone)
                
                # 检查是否到达检查时间
                if self._should_check(now):
                    logger.info("开始执行网格策略每日检查")
                    reset_list = self.reset_service.batch_daily_check()
                    
                    if reset_list:
                        logger.info(f"共重置 {len(reset_list)} 个策略:")
                        for item in reset_list:
                            logger.info(f"  - {item['code']}: 步长={item['step']}, lookback={item['recommended_lookback']}")
                    else:
                        logger.info("无策略需要重置")
                    
                    self.last_check_date = now.date()
            
            except Exception as e:
                logger.error(f"网格监控执行失败: {e}", exc_info=True)
            
            # 每5分钟检查一次
            time.sleep(300)
    
    def _should_check(self, now: datetime) -> bool:
        """判断是否应该执行检查"""
        # ⭐ 修复：使用 >= 而非 ==，处理系统重启场景
        # 今天还没检查过
        if self.last_check_date and self.last_check_date >= now.date():
            return False
        
        # 已经过了检查时间
        if now.time() >= self.check_time:
            return True
        
        return False
    
    def manual_check(self) -> List[Dict]:
        """手动触发检查"""
        logger.info("手动触发网格策略检查")
        reset_list = self.reset_service.batch_daily_check()
        self.last_check_date = datetime.now(self.timezone).date()
        return reset_list
