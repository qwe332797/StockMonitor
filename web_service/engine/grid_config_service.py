from typing import List, Dict, Optional
from datetime import datetime, timedelta
import logging
from database.db_manager import DBManager
from database.models import GridConfig, GridAlert
from engine.grid_calculator import GridCalculator
from engine.grid_auto_calculator import GridAutoCalculator
from engine.grid_reset_service import GridResetService

logger = logging.getLogger(__name__)

class GridConfigService:
    """网格配置业务逻辑服务"""
    
    def __init__(self, db: DBManager):
        self.db = db
        self.calculator = GridCalculator()
        self.auto_calculator = GridAutoCalculator(db)
        self.reset_service = GridResetService(db)
    
    def get_all_configs_with_alerts(self) -> List[Dict]:
        """
        获取所有网格配置及其提醒状态
        
        自动包含所有持仓股票：
        - 如果持仓股票有自定义配置，使用自定义配置
        - 如果持仓股票没有配置，自动计算网格参数（基于历史数据）
        - 自动计算的参数会缓存到数据库，每 1 小时更新一次
        
        Returns:
            包含完整信息的配置列表
        """
        # 获取所有持仓股票
        positions = self.db.list_positions()
        
        # 获取所有已保存的配置（包括自定义和自动缓存的）
        configs = self.db.list_grid_configs()
        config_map = {c['code']: c for c in configs}
        
        result = []
        
        # 遍历所有持仓股票
        for pos in positions:
            code = pos['code']
            
            # 1. 检查是否存在已保存的配置
            stored_config = config_map.get(code)
            
            # 决定是否需要重新计算
            # 情况 A: 没有配置 -> 计算并保存
            # 情况 B: 有配置但标记为自动 (is_auto=1) 且过期 (>1h) -> 重新计算并更新
            # 情况 C: 有配置但标记为自动 (is_auto=1) 且未过期 -> 使用保存的配置
            # 情况 D: 有配置且标记为手动 (is_auto=0) -> 使用保存的配置（永不过期）
            
            current_config = None
            need_calc = False
            is_custom = False
            
            if stored_config:
                is_auto = stored_config.get('is_auto', 0) == 1
                if not is_auto:
                    # 情况 D: 手动配置
                    current_config = stored_config
                    is_custom = True
                else:
                    # 情况 B/C: 自动配置
                    updated_at_str = stored_config.get('updated_at')
                    if self._is_outdated(updated_at_str):
                         need_calc = True
                    else:
                         current_config = stored_config
            else:
                # 情况 A: 无配置
                need_calc = True
            
            if need_calc:
                # 执行自动计算（使用完整重置流程）
                avg_cost = float(pos.get('avg_cost') or 0)
                try:
                    # 使用完整的重置服务来初始化策略
                    auto_params = self.reset_service.reset_grid_strategy(code, avg_cost)
                    
                    # 重新从 DB 读取以获取完整字段 (created_at 等)
                    current_config = self.db.get_grid_config(code)
                    
                except Exception as e:
                    logger.error(f"Auto calc failed for {code}: {e}")
                    # 计算失败则暂时使用上次的 config，或者如果也没有，就跳过或构造一个临时的
                    if stored_config:
                        current_config = stored_config
                    else:
                         continue # 无法生成策略
            
            # 使用 current_config 生成结果
            if current_config:
                current_price = self._get_current_price(code)
                if current_price is None:
                    current_price = current_config['base_price']
                
                # ⭐ 核心修改：基于 base_price 生成固定网格，而非 current_price
                # ADGS v2.0 策略要求："一张网撒下去，不抓到鱼不收网"
                # 网格线必须锁定，只有触发重置时才重新计算
                next_buy = self.calculator.calculate_next_buy_price(
                    current_price, 
                    current_config['base_price'],  # ✅ 使用 base_price 作为网格锚点
                    current_config['step'], 
                    current_config['lower']
                )
                next_sell = self.calculator.calculate_next_sell_price(
                    current_price, 
                    current_config['base_price'],  # ✅ 使用 base_price 作为网格锚点
                    current_config['step'], 
                    current_config['upper']
                )
                alert_status = self.calculator.determine_alert_status(
                    current_price, next_buy, next_sell
                )
                
                trade_num = current_config.get('trade_num', 100)
                next_buy_amount = self.calculator.calculate_next_buy_amount(next_buy, trade_num)
                next_sell_amount = self.calculator.calculate_next_sell_amount(next_sell, trade_num)
                
                # 判断 vol_type 和 method
                # 如果是自动计算的，可以尝试重新 invoke auto_calculator 的部分逻辑来获取 info，
                # 但为了性能，我们这里简化。
                # 或者我们可以将 method/vol_type 也存入 DB？目前 DB 没有这两个字段。
                # 暂时返回 default 'auto' / 'custom'
                
                method = 'custom' if is_custom else 'auto'
                
                result.append({
                    'code': current_config['code'],
                    'name': self._get_stock_name(current_config['code']),
                    'upper': current_config['upper'],
                    'lower': current_config['lower'],
                    'step': current_config['step'],
                    'base_price': current_config['base_price'],
                    'current_price': current_price,
                    'next_buy_price': next_buy,
                    'next_sell_price': next_sell,
                    'alert_status': alert_status,
                    'created_at': current_config['created_at'],
                    'updated_at': current_config['updated_at'],
                    'is_custom': is_custom,
                    'vol_type': None, # 数据库未存，简略
                    'method': method,
                    'trade_num': trade_num,
                    'next_buy_num': trade_num,
                    'next_sell_num': trade_num,
                    'next_buy_amount': next_buy_amount,
                    'next_sell_amount': next_sell_amount
                })
        
        return result
    
    def check_and_reset_strategies(self) -> List[Dict]:
        """
        检查并重置需要更新的策略
        
        对所有持仓股票执行每日检查，触发重置逻辑
        
        Returns:
            触发重置的股票配置列表
        """
        return self.reset_service.batch_daily_check()
    
    def _is_outdated(self, updated_at_str: str) -> bool:
        """检查时间是否超过1小时"""
        if not updated_at_str:
            return True
        try:
            # 处理可能的格式差异
            # 常见的 sqlite datetime('now') 格式: YYYY-MM-DD HH:MM:SS
            updated_at = datetime.strptime(updated_at_str, "%Y-%m-%d %H:%M:%S")
            return datetime.now() - updated_at > timedelta(hours=1)
        except Exception as e:
            # ⭐ 修复：解析失败时记录日志，便于调试
            logger.warning(f"解析时间戳失败: {updated_at_str}, 错误: {e}")
            # 解析失败视为过期
            return True

    def save_config(self, code: str, upper: float, lower: float, step: float, trade_num: int) -> Dict:
        """
        保存或更新网格配置
        手动保存的配置，is_auto 强制为 0
        """
        self._validate_config(code, upper, lower, step, trade_num)
        
        # ⭐ 修复：优先使用持仓成本作为 base_price，如果没有持仓则使用当前价格
        position = self.db.get_position(code)
        if position and position.get('avg_cost'):
            base_price = float(position['avg_cost'])
        else:
            base_price = self._get_current_price(code)
            if base_price is None:
                raise ValueError(f"无法获取股票 {code} 的价格信息")
        
        # is_auto=0 表示这是用户手动设定的
        self.db.upsert_grid_config(code, upper, lower, step, base_price, trade_num, is_auto=0)
        
        return {
            'code': code,
            'upper': upper,
            'lower': lower,
            'step': step,
            'base_price': base_price,
            'trade_num': trade_num,
            'is_auto': 0
        }
    
    def delete_config(self, code: str) -> bool:
        """
        删除网格配置
        """
        return self.db.delete_grid_config(code)
    
    def _validate_config(self, code: str, upper: float, lower: float, step: float, trade_num: int):
        """验证配置参数"""
        # 提取6位数字代码
        clean_code = code
        if code.startswith(('sh', 'sz', 'SH', 'SZ')) and len(code) >= 8:
            clean_code = code[2:8]
        
        if not clean_code or len(clean_code) != 6 or not clean_code.isdigit():
            raise ValueError("股票代码必须是6位数字")
        if upper <= lower:
            raise ValueError("网格上沿必须大于下沿")
        if step <= 0:
            raise ValueError("网格步长必须大于0")
        if lower <= 0:
            raise ValueError("网格下沿必须大于0")
        if trade_num <= 0:
             raise ValueError("交易数量必须大于0")
    
    def _get_current_price(self, code: str) -> Optional[float]:
        """从 quote_cache 获取当前价格"""
        quotes = self.db.get_quote_cache([code])
        if quotes:
            return quotes[0]['price']
        return None
    
    def _get_stock_name(self, code: str) -> str:
        """获取股票名称"""
        quotes = self.db.get_quote_cache([code])
        if quotes:
            return quotes[0]['name']
        
        watchlist = self.db.list_watchlist()
        for item in watchlist:
            if item['code'] == code:
                return item['name']
        
        return code
