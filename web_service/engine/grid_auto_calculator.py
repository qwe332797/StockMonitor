"""
网格参数自动计算服务
基于历史数据自动计算网格上下沿和最优步长
整合 Grid Lookback Advisor 的核心回测逻辑
"""
import numpy as np
import pandas as pd
from typing import Dict, Optional, Tuple, List, Union
from dataclasses import dataclass
from database.db_manager import DBManager

@dataclass
class Lot:
    shares: int
    cost_price: float
    buy_index: int

class GridAutoCalculator:
    """网格参数自动计算器"""
    
    def __init__(self, db: DBManager):
        self.db = db
    
    def calculate_grid_params(self, code: str, avg_cost: float) -> Dict:
        """
        为股票自动计算网格参数
        
        Args:
            code: 股票代码
            avg_cost: 持仓成本价
            
        Returns:
            包含上下沿、步长和建议的字典
        """
        # 获取日K线数据 (至少需30天，推荐120天以上以供回测)
        daily_klines = self.db.get_kline_day(code, limit=250)
        
        if len(daily_klines) < 30:
            # 数据不足，使用简单策略
            return self._simple_strategy(avg_cost)
        
        # 转换为DataFrame
        df = pd.DataFrame(daily_klines)
        if 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'])
        
        df = self._normalize_daily(df)
        
        # 1. 计算网格上下沿（30日箱体 + ATR20补偿）
        # bounds_k 默认 1.5
        bounds = self.get_universal_grid_bounds(df, k=1.5)
        
        if bounds['lower'] is None or bounds['upper'] is None:
            return self._simple_strategy(avg_cost)
        
        # 2. 计算最优步长（基于 Grid Lookback Advisor 的回测优选逻辑）
        # 使用最近30天作为回测区间 (simulating 'forward' behavior on recent history)
        # 或者使用过去 120 天的数据进行 lookback search
        
        # 策略：取最近 30 天作为"验证集"，在此之前的 Lookback（如30, 60天）作为"训练集"
        # 但为了简化 Web 端实时计算，我们直接对过去 60 天的数据进行步长 Grid Search，
        # 寻找在过去 60 天表现最好的步长。
        
        # 使用最近 60 天数据进行参数搜索
        search_df = df.tail(60).copy().reset_index(drop=True)
        if len(search_df) < 30:
            search_df = df.copy()
            
        best_step, best_res = self._optimize_step(
            search_df,
            bounds['lower'],
            bounds['upper'],
            trade_lot=100
        )
        
        return {
            'upper': bounds['upper'],
            'lower': bounds['lower'],
            'step': best_step,
            'vol_type': bounds.get('vol_type'),
            'atr_ratio': bounds.get('atr_ratio'),
            'method': 'auto_backtest',
            'backtest_return_pct': best_res['return_pct'],
            'backtest_trade_count': best_res['trade_count']
        }
    
    def _simple_strategy(self, avg_cost: float) -> Dict:
        """简单策略：基于成本价的固定比例"""
        return {
            'upper': round(avg_cost * 1.15, 2),
            'lower': round(avg_cost * 0.90, 2),
            'step': round(avg_cost * 0.025, 2),
            'vol_type': '未知',
            'atr_ratio': None,
            'method': 'simple',
            'backtest_return_pct': 0,
            'backtest_trade_count': 0
        }

    def _normalize_daily(self, df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        if 'date' in out.columns:
            out['date'] = pd.to_datetime(out['date']).dt.normalize()
            out = out.sort_values('date').reset_index(drop=True)
        for c in ['open', 'high', 'low', 'close', 'volume']:
            if c in out.columns:
                out[c] = pd.to_numeric(out[c], errors='coerce')
        out = out.dropna(subset=['close']).reset_index(drop=True)
        return out

    def _calc_tr_atr_sma(self, df: pd.DataFrame, atr_period: int = 20) -> Tuple[Optional[float], Optional[pd.Series]]:
        if df is None or df.empty:
            return None, None
        if not all(c in df.columns for c in ['high', 'low', 'close']):
            return None, None
        d = df[['high', 'low', 'close']].copy()
        d['pc'] = d['close'].shift(1)
        d['h_l'] = d['high'] - d['low']
        d['h_pc'] = (d['high'] - d['pc']).abs()
        d['l_pc'] = (d['low'] - d['pc']).abs()
        tr = d[['h_l', 'h_pc', 'l_pc']].max(axis=1)
        if len(tr.dropna()) < atr_period:
            return None, tr
        atr = float(tr.tail(atr_period).mean())
        return atr, tr

    def get_universal_grid_bounds(self, df_daily: pd.DataFrame, k: float = 1.5, box_days: int = 30, atr_days: int = 20) -> Dict[str, Optional[float]]:
        df = self._normalize_daily(df_daily)
        if df.empty or len(df) < box_days:
            return {'lower': None, 'upper': None}

        lookback = df.tail(box_days)
        hh = float(lookback['high'].max())
        ll = float(lookback['low'].min())

        atr, _ = self._calc_tr_atr_sma(df, atr_period=atr_days)
        if atr is None:
            return {'lower': None, 'upper': None}

        upper = hh + k * atr
        lower = ll - k * atr

        last_close = float(df['close'].iloc[-1]) if df['close'].iloc[-1] is not None else None
        atr_ratio = None
        if last_close and last_close > 0:
            atr_ratio = atr / last_close

        vol_type = None
        if atr_ratio is not None:
            if atr_ratio < 0.02:
                vol_type = '低波蓝筹'
            elif atr_ratio < 0.04:
                vol_type = '标准白马'
            else:
                vol_type = '高波妖股'

        return {
            'lower': float(np.round(lower, 2)),
            'upper': float(np.round(upper, 2)),
            'hh': float(np.round(hh, 2)),
            'll': float(np.round(ll, 2)),
            'atr': float(np.round(atr, 4)),
            'atr_ratio': None if atr_ratio is None else float(np.round(atr_ratio, 6)),
            'vol_type': vol_type,
        }

    def _grid_backtest_t1_close(
        self,
        df: pd.DataFrame,
        step: float,
        bottom: float,
        top: float,
        initial_shares: int = 0,
        reserve_shares: int = 0,
        trade_lot: int = 100,
    ) -> Dict[str, float]:
        """
        网格回测引擎（T+1，考虑日内高低价，含手续费）
        简化版：不计算具体的累计收益资金曲线，只计算最终收益率用于评分
        """
        if df.empty:
            return {'return_pct': 0.0, 'trade_count': 0.0}

        step = float(step)
        bottom = float(bottom)
        top = float(top)
        trade_lot = int(trade_lot)
        
        # 假设初始状态
        price0 = float(df['close'].iloc[0])
        # 初始假设持有一定底仓以便卖出，或者假设全现金 starting cash
        # 这里为了评估 param 优劣，假设初始全现金 = 估算的需要的资金
        # 或者 假设我们有足够的现金和底仓
        
        # 逻辑调整：为了通用评分，我们模拟从 price0 开始，
        # 如果 price0 在网格内，我们假设持有 base_shares + available cash
        # 但更简单的评估是：只看网格产生的波动收益 (Grid PnL) + 基础持仓盈亏
        
        cash = 0.0
        shares = initial_shares
        last_trade_price = price0
        
        # 修正 last_trade_price 到网格格子上 (Grid Snap)
        # 也可以不修正，直接以 close 为准。grid_lookback_advisor 是动态 adjust
        if last_trade_price < bottom: last_trade_price = bottom
        if last_trade_price > top: last_trade_price = top

        lots: List[Lot] = []
        if shares > 0:
            lots.append(Lot(shares=shares, cost_price=price0, buy_index=-1))

        buy_count = 0
        sell_count = 0
        commission_total = 0.0
        
        # Fee settings
        commission_rate = 0.0001
        min_commission = 5.0
        stamp_tax_rate = 0.001 # sell only

        for i in range(1, len(df)):
            day_open = float(df['open'].iloc[i])
            day_high = float(df['high'].iloc[i])
            day_low = float(df['low'].iloc[i])
            day_close = float(df['close'].iloc[i])
            
            # T+1 rule check
            def sellable_shares():
                s = 0
                for lt in lots:
                    # buy_index < i means bought before today
                    if lt.buy_index < i: 
                        s += lt.shares
                return s

            is_bullish = day_close >= day_open

            def try_buy():
                nonlocal cash, shares, buy_count, last_trade_price, commission_total
                # logic: if low <= last_trade_price - step
                # iterative buy down
                # while loop to catch plunge
                curr_price = day_low
                if curr_price < bottom: return # limited by bottom? or buy at bottom? advisor script logic: if price < bottom, don't buy below bottom usually? 
                # actually check constraints.
                # In advisor: if price < bottom: price = None (don't buy below bottom)
                
                # Check how many grids we crossed down
                # theoretical target price
                while last_trade_price - step >= curr_price and last_trade_price - step >= bottom:
                    exec_price = last_trade_price - step
                    cost = exec_price * trade_lot
                    fee = max(cost * commission_rate, min_commission)
                    cash -= (cost + fee)
                    shares += trade_lot
                    commission_total += fee
                    lots.append(Lot(shares=trade_lot, cost_price=exec_price, buy_index=i))
                    buy_count += 1
                    last_trade_price = exec_price

            def try_sell():
                nonlocal cash, shares, sell_count, last_trade_price, commission_total
                curr_price = day_high
                if curr_price > top: return 
                
                while last_trade_price + step <= curr_price and last_trade_price + step <= top:
                    # Check if we have sellable shares
                    avail = sellable_shares()
                    if avail < trade_lot:
                        break
                        
                    exec_price = last_trade_price + step
                    
                    # FIFO logic
                    needed = trade_lot
                    for lt in lots:
                        if needed <= 0: break
                        if lt.buy_index >= i or lt.shares <= 0: continue
                        take = min(lt.shares, needed)
                        lt.shares -= take
                        needed -= take
                    
                    # Remove empty lots
                    lots[:] = [lt for lt in lots if lt.shares > 0]
                    
                    revenue = exec_price * trade_lot
                    fee = max(revenue * commission_rate, min_commission) + (revenue * stamp_tax_rate)
                    cash += (revenue - fee)
                    shares -= trade_lot
                    commission_total += fee
                    sell_count += 1
                    last_trade_price = exec_price

            if is_bullish:
                try_buy()
                try_sell()
            else:
                try_sell()
                try_buy()
                
            # boundary reset check
            if day_close < bottom: last_trade_price = day_close
            if day_close > top: last_trade_price = day_close

        # Calculate final return
        last_price = float(df['close'].iloc[-1])
        final_assets = cash + shares * last_price
        initial_assets = initial_shares * price0 
        
        # If started with 0 shares, assets = cash (negative if bought more than sold) + shares_value
        # This PnL calculation is absolute PnL
        pnl = final_assets - initial_assets
        
        # Approximated return pct relative to "required capital" is hard to guess perfectly without full simulation per step.
        # But for optimization comparison, pure PnL is usually fine if steps are comparable.
        # However, smaller step uses more capital? 
        # Let's standardize by price0 * 1000 (assumed capital)
        base_cap = price0 * 1000 + 1e-5
        ret_pct = (pnl / base_cap) * 100.0
        
        return {
            'return_pct': ret_pct,
            'trade_count': buy_count + sell_count
        }

    def _optimize_step(self, df: pd.DataFrame, lower: float, upper: float, trade_lot: int = 100) -> Tuple[float, Dict]:
        """
        寻找最优步长
        """
        last_close = float(df['close'].iloc[-1])
        if last_close <= 0:
            return 0.0, {'return_pct': 0, 'trade_count': 0}

        # ⭐ 修改：使用与 grid_lookback_advisor.py 一致的固定步长范围
        # 原逻辑：基于股价百分比（0.5%~5%），导致与测试工具结果不一致
        # 新逻辑：固定范围 0.5元~3.0元，步长0.1元
        step_min = 0.5
        step_max = 3.0
        step_inc = 0.1
        
        steps = np.arange(step_min, step_max + 1e-9, step_inc)
        steps = np.round(steps, 2)
        steps = steps[steps > 0]
        
        if len(steps) == 0:
             return round((upper - lower) * 0.025, 2), {'return_pct': 0, 'trade_count': 0}

        best_step = steps[0]
        best_res = None

        # 初始持仓假设：持有到底仓能覆盖大概一半的网格所需的量，或者简单点，
        # 假设持有 10 * trade_lot
        initial_shares = 10 * trade_lot 

        for st in steps:
            res = self._grid_backtest_t1_close(
                df, 
                step=st, 
                bottom=lower, 
                top=upper, 
                initial_shares=initial_shares, 
                reserve_shares=0, 
                trade_lot=trade_lot
            )
            
            if best_res is None:
                best_res = res
                best_step = st
                continue
            
            # 优选逻辑：收益率优先，相差不大(0.1%)时选交易次数多的（活跃），
            # 或者选交易次数适中的？Advisor logic:
            # if r > best: update
            # if abs(diff) < small and trade > best: update (more trades = more grid profit theoretically if stable)
            
            if res['return_pct'] > best_res['return_pct']:
                best_res = res
                best_step = st
            elif abs(res['return_pct'] - best_res['return_pct']) < 0.1:
                # 收益差不多时
                # 优先选择交易次数在合理区间的 (例如 10-100次)
                # Advisor simple logic: more trades is better if return is same (means captured more volatility)
                if res['trade_count'] > best_res['trade_count']:
                    best_res = res
                    best_step = st
                    
        return float(best_step), best_res
