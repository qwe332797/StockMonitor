"""
网格策略完整重置服务
实现文档中的三触发器重置逻辑：
1. 空间破位（价格突破上下沿）
2. 波动率质变（ATR变化超过50%）
3. 20天时效（运行满20天）
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from database.db_manager import DBManager
from engine.grid_auto_calculator import GridAutoCalculator

logger = logging.getLogger(__name__)


class GridResetService:
    """网格策略重置服务"""
    
    def __init__(self, db: DBManager):
        self.db = db
        self.auto_calculator = GridAutoCalculator(db)
    
    def reset_grid_strategy(self, code: str, avg_cost: float) -> Dict:
        """
        完整的网格策略重置
        
        重置流程：
        1. 重新拉取最新数据（1023天，支持多档位回测）
        2. 重新计算网格边界（基于最新30日+ATR）
        3. 重新多档位回测，找最佳lookback
        4. 用最佳lookback，找最优步长
        5. 更新基准价为当前成本
        6. 保存新配置
        
        Args:
            code: 股票代码
            avg_cost: 当前持仓成本价
            
        Returns:
            新的网格配置字典
        """
        logger.info(f"[{code}] 开始完整重置网格策略")
        
        # 1. 重新拉取最新数据
        daily_data = self.db.get_kline_day(code, limit=1023)
        if len(daily_data) < 30:
            logger.warning(f"[{code}] 数据不足，无法重置策略")
            return self._simple_strategy(code, avg_cost)
        
        df = pd.DataFrame(daily_data)
        df = self.auto_calculator._normalize_daily(df)
        
        # 2. 重新计算网格边界（基于最新30日+ATR）
        bounds = self.auto_calculator.get_universal_grid_bounds(df, k=1.5)
        if bounds['lower'] is None or bounds['upper'] is None:
            logger.warning(f"[{code}] 无法计算网格边界")
            return self._simple_strategy(code, avg_cost)
        
        upper = bounds['upper']
        lower = bounds['lower']
        atr_init = bounds['atr']
        
        logger.info(f"[{code}] 新边界: 上沿={upper}, 下沿={lower}, ATR={atr_init:.4f}")
        
        # 3. 重新多档位回测，找最佳lookback
        lookbacks = [5, 10, 15, 20, 25, 30]
        recommended_lb = self._walk_forward_optimization(df, lookbacks, upper, lower)
        
        logger.info(f"[{code}] 最佳lookback: {recommended_lb}天")
        
        # 4. 用最佳lookback，找最优步长
        hist_data = df.tail(recommended_lb).copy().reset_index(drop=True)
        best_step, best_res = self.auto_calculator._optimize_step(
            hist_data,
            lower,
            upper,
            trade_lot=100
        )
        
        logger.info(f"[{code}] 最优步长: {best_step}, 回测收益: {best_res['return_pct']:.2f}%")
        
        # 5. 更新基准价为当前成本
        base_price = avg_cost
        
        # 6. 保存新配置
        self.db.upsert_grid_config(
            code=code,
            upper=upper,
            lower=lower,
            step=best_step,
            base_price=base_price,
            trade_num=100,
            is_auto=1,
            recommended_lookback=recommended_lb,
            atr_init=atr_init
        )
        
        logger.info(f"[{code}] 策略重置完成")
        
        return {
            'code': code,
            'upper': upper,
            'lower': lower,
            'step': best_step,
            'base_price': base_price,
            'recommended_lookback': recommended_lb,
            'atr_init': atr_init,
            'vol_type': bounds.get('vol_type'),
            'backtest_return_pct': best_res['return_pct'],
            'backtest_trade_count': best_res['trade_count']
        }
    
    def _walk_forward_optimization(
        self, 
        df: pd.DataFrame, 
        lookbacks: List[int], 
        upper: float, 
        lower: float
    ) -> int:
        """
        多档位回测，找最佳lookback
        
        ⭐ 使用滚动窗口回测，而非多月锚点
        - 只使用最近的数据（不需要太长历史）
        - 在最近60天内，每隔5天设置一个锚点
        - 对每个锚点进行前瞻5天回测
        - 统计每个lookback的胜率
        
        Args:
            df: 完整的日K数据
            lookbacks: 候选lookback列表 [5, 10, 15, 20, 25, 30]
            upper: 网格上沿
            lower: 网格下沿
            
        Returns:
            最佳lookback天数
        """
        # 参数设置
        forward_days = 5  # 前瞻窗口
        anchor_interval = 5  # 锚点间隔（每5天一个）
        lookback_window = 60  # 在最近60天内设置锚点
        min_oracle_trades = 2  # 最小交易次数过滤
        
        # 确保有足够的数据
        max_lookback = max(lookbacks)
        min_required = max_lookback + lookback_window + forward_days
        
        if len(df) < min_required:
            logger.warning(f"数据不足（需要{min_required}天，实际{len(df)}天），使用默认lookback: {lookbacks[0]}")
            return lookbacks[0]
        
        # 在最近60天内，每隔5天设置一个锚点
        # 例如：如果有100天数据，锚点在 [40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95]
        start_idx = len(df) - lookback_window - forward_days
        end_idx = len(df) - forward_days
        
        anchors = list(range(start_idx, end_idx, anchor_interval))
        
        # 确保每个锚点都有足够的历史数据
        anchors = [idx for idx in anchors if idx >= max_lookback]
        
        if not anchors:
            logger.warning(f"无法生成有效锚点，使用默认lookback: {lookbacks[0]}")
            return lookbacks[0]
        
        logger.info(f"在最近{lookback_window}天内生成 {len(anchors)} 个锚点进行回测")
        
        # 步长搜索范围（固定范围）
        step_min = 0.5
        step_max = 3.0
        step_inc = 0.1
        steps = np.arange(step_min, step_max + 1e-9, step_inc)
        steps = np.round(steps, 2)
        
        # 对每个锚点进行回测
        all_results = []
        
        for anchor_idx in anchors:
            # 前瞻数据（未来5天）
            forward_df = df.iloc[anchor_idx:anchor_idx + forward_days].copy().reset_index(drop=True)
            
            # 计算"事后最优"步长（oracle）
            oracle_step, oracle_res = self._grid_search_best_step(
                forward_df, steps, lower, upper
            )
            
            # 如果交易次数太少，跳过这个锚点
            if oracle_res['trade_count'] < min_oracle_trades:
                continue
            
            # 对每个lookback进行评估
            for lb in lookbacks:
                if anchor_idx < lb:
                    continue
                
                # 历史数据
                hist_df = df.iloc[anchor_idx - lb:anchor_idx].copy().reset_index(drop=True)
                
                # 使用历史数据找最优步长
                hist_best_step, hist_best_res = self._grid_search_best_step(
                    hist_df, steps, lower, upper
                )
                
                # 用历史最优步长在前瞻期回测
                forward_apply_res = self.auto_calculator._grid_backtest_t1_close(
                    forward_df,
                    step=hist_best_step,
                    bottom=lower,
                    top=upper,
                    initial_shares=1000,
                    reserve_shares=0,
                    trade_lot=100
                )
                
                # 记录结果
                all_results.append({
                    'anchor_idx': anchor_idx,
                    'lookback': lb,
                    'hist_best_step': hist_best_step,
                    'forward_return_pct': forward_apply_res['return_pct'],
                    'oracle_step': oracle_step,
                    'oracle_return_pct': oracle_res['return_pct'],
                    'return_gap': abs(oracle_res['return_pct'] - forward_apply_res['return_pct']),
                    'step_diff': abs(hist_best_step - oracle_step),
                })
        
        if not all_results:
            logger.warning(f"回测无有效结果，使用默认lookback: {lookbacks[0]}")
            return lookbacks[0]
        
        # 统计每个lookback的胜率
        results_df = pd.DataFrame(all_results)
        
        # 对每个锚点，找return_gap最小的lookback（获胜者）
        winners = []
        for anchor_idx in results_df['anchor_idx'].unique():
            anchor_results = results_df[results_df['anchor_idx'] == anchor_idx]
            # 按return_gap排序，取最小的
            winner = anchor_results.nsmallest(1, 'return_gap')
            if not winner.empty:
                winners.append(winner.iloc[0]['lookback'])
        
        # 统计胜率
        win_counts = pd.Series(winners).value_counts()
        
        # 选择胜率最高的lookback
        best_lookback = int(win_counts.idxmax())
        win_rate = win_counts.max() / len(winners) * 100
        
        logger.info(f"Lookback胜率统计:")
        for lb in sorted(lookbacks):
            count = win_counts.get(lb, 0)
            rate = count / len(winners) * 100 if winners else 0
            logger.info(f"  {lb}天: {count}/{len(winners)} ({rate:.1f}%)")
        
        logger.info(f"选择最佳lookback: {best_lookback}天 (胜率: {win_rate:.1f}%)")
        
        return best_lookback
    
    def _grid_search_best_step(
        self,
        df: pd.DataFrame,
        steps: np.ndarray,
        lower: float,
        upper: float
    ) -> Tuple[float, Dict]:
        """
        在给定步长范围内搜索最优步长
        
        Args:
            df: K线数据
            steps: 候选步长数组
            lower: 网格下沿
            upper: 网格上沿
            
        Returns:
            (最优步长, 回测结果)
        """
        best_step = steps[0]
        best_res = None
        
        for st in steps:
            res = self.auto_calculator._grid_backtest_t1_close(
                df,
                step=float(st),
                bottom=lower,
                top=upper,
                initial_shares=1000,
                reserve_shares=0,
                trade_lot=100
            )
            
            if best_res is None:
                best_res = res
                best_step = float(st)
                continue
            
            # 优选逻辑：收益率优先
            if res['return_pct'] > best_res['return_pct']:
                best_res = res
                best_step = float(st)
            elif abs(res['return_pct'] - best_res['return_pct']) < 0.1:
                # 收益相近时，选择交易次数更多的（更活跃）
                if res['trade_count'] > best_res['trade_count']:
                    best_res = res
                    best_step = float(st)
        
        return best_step, best_res
    
    def daily_check(self, code: str) -> Optional[Dict]:
        """
        每日监控检查
        
        检查三个触发器：
        A. 空间破位：价格突破上下沿
        B. 波动率质变：ATR变化超过50%
        C. 20天时效：运行满20天
        
        Args:
            code: 股票代码
            
        Returns:
            如果触发重置，返回新配置；否则返回None
        """
        config = self.db.get_grid_config(code)
        if not config:
            return None
        
        # 获取持仓信息
        position = self.db.get_position(code)
        if not position:
            return None
        
        avg_cost = float(position.get('avg_cost') or 0)
        if avg_cost <= 0:
            return None
        
        # 获取当前价格
        quotes = self.db.get_quote_cache([code])
        if not quotes:
            return None
        current_price = float(quotes[0]['price'])
        
        # 触发器A: 空间破位
        if current_price > config['upper'] or current_price < config['lower']:
            logger.info(f"[{code}] 触发空间破位 (当前价={current_price}, 上沿={config['upper']}, 下沿={config['lower']})，等待用户手动操作")
            # 停止自动重置，改为等待用户手动买入/卖出后触发
            # return self.reset_grid_strategy(code, avg_cost)
            return None
        
        # 触发器B: 波动率质变
        # ⭐ 修复：将阈值从 50% 调整为 80%，减少误触发
        if config.get('atr_init'):
            current_atr = self._calc_current_atr(code)
            if current_atr:
                atr_change = abs(current_atr - config['atr_init']) / config['atr_init']
                if atr_change > 0.8:  # 80% 变化阈值
                    logger.info(f"[{code}] 触发波动率质变 (变化={atr_change:.1%})")
                    return self.reset_grid_strategy(code, avg_cost)
        
        # 触发器C: 20天时效
        created_at_str = config.get('created_at')
        if created_at_str:
            try:
                created_at = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
                # ⭐ 修复：使用 total_seconds() 精确计算天数，而非 .days
                days_running = (datetime.now() - created_at).total_seconds() / 86400
                
                if days_running >= 20.0:
                    logger.info(f"[{code}] 运行满20天，重新评估策略")
                    new_config = self.reset_grid_strategy(code, avg_cost)
                    
                    # 对比新旧步长
                    step_change = abs(new_config['step'] - config['step']) / config['step']
                    
                    if step_change > 0.2:
                        logger.info(f"[{code}] 步长变化 {step_change:.1%}，应用新策略")
                        return new_config
                    else:
                        logger.info(f"[{code}] 步长变化 {step_change:.1%}，继续使用旧策略")
                        # 更新检查时间，但保持原策略
                        self.db.update_grid_check_time(code)
                        return None
            except Exception as e:
                logger.error(f"[{code}] 解析创建时间失败: {e}")
        
        return None
    
    def _calc_current_atr(self, code: str, period: int = 20) -> Optional[float]:
        """计算当前ATR"""
        daily_data = self.db.get_kline_day(code, limit=period + 1)
        if len(daily_data) < period:
            return None
        
        df = pd.DataFrame(daily_data)
        df = self.auto_calculator._normalize_daily(df)
        
        atr, _ = self.auto_calculator._calc_tr_atr_sma(df, atr_period=period)
        return atr
    
    def _simple_strategy(self, code: str, avg_cost: float) -> Dict:
        """简单策略：基于成本价的固定比例"""
        upper = round(avg_cost * 1.15, 2)
        lower = round(avg_cost * 0.90, 2)
        step = round(avg_cost * 0.025, 2)
        
        self.db.upsert_grid_config(
            code=code,
            upper=upper,
            lower=lower,
            step=step,
            base_price=avg_cost,
            trade_num=100,
            is_auto=1,
            recommended_lookback=20,
            atr_init=None
        )
        
        return {
            'code': code,
            'upper': upper,
            'lower': lower,
            'step': step,
            'base_price': avg_cost,
            'recommended_lookback': 20,
            'atr_init': None,
            'vol_type': '未知',
            'backtest_return_pct': 0,
            'backtest_trade_count': 0
        }
    
    def batch_daily_check(self) -> List[Dict]:
        """
        批量检查所有持仓的网格策略
        
        Returns:
            触发重置的股票列表
        """
        positions = self.db.list_positions()
        reset_list = []
        
        for pos in positions:
            code = pos['code']
            try:
                result = self.daily_check(code)
                if result:
                    reset_list.append(result)
            except Exception as e:
                logger.error(f"[{code}] 检查失败: {e}")
        
        return reset_list
