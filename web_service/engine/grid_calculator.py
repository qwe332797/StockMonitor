from typing import List, Optional
import numpy as np


class GridCalculator:
    """
    自适应动态网格策略 (ADGS v2.0) - 网格计算器
    
    核心原则：
    1. 网格线基于 base_price 固定生成，不随当前价格变动
    2. 只有在触发重置条件时才重新计算所有参数
    3. 运行时只需找到最近的未成交网格线
    """
    
    @staticmethod
    def generate_fixed_grid_lines(
        base_price: float,
        step: float,
        lower_bound: float,
        upper_bound: float
    ) -> dict:
        """
        基于基准价生成固定的网格线
        
        Args:
            base_price: 基准价（策略初始化时的锚定价格）
            step: 网格步长（绝对值）
            lower_bound: 网格下沿
            upper_bound: 网格上沿
            
        Returns:
            {
                'buy_lines': [价格列表，从高到低],  # 买入网格线
                'sell_lines': [价格列表，从低到高],  # 卖出网格线
                'base_price': 基准价
            }
        """
        buy_lines = []   # 向下的买入线
        sell_lines = []  # 向上的卖出线
        max_loops = 5000 # 安全熔断，防止死循环
        
        # 向下生成买入线：base_price - step, base_price - 2*step, ...
        current = base_price - step
        count = 0
        while current >= lower_bound:
            buy_lines.append(round(current, 2))
            current -= step
            count += 1
            if count > max_loops:
                break
        
        # 向上生成卖出线：base_price + step, base_price + 2*step, ...
        current = base_price + step
        count = 0
        while current <= upper_bound:
            sell_lines.append(round(current, 2))
            current += step
            count += 1
            if count > max_loops:
                break
        
        # 买入线从高到低排序（方便找最近的）
        buy_lines.sort(reverse=True)
        
        # 卖出线从低到高排序（方便找最近的）
        sell_lines.sort()
        
        return {
            'buy_lines': buy_lines,
            'sell_lines': sell_lines,
            'base_price': base_price
        }
    
    @staticmethod
    def find_nearest_grid_line(current_price: float, grid_lines: List[float], direction: str) -> Optional[float]:
        """
        找到最近的网格线
        
        Args:
            current_price: 当前价格
            grid_lines: 网格线列表
            direction: 'buy' 或 'sell'
            
        Returns:
            最近的网格线价格，如果没有则返回 None
        """
        if not grid_lines:
            return None
        
        if direction == 'buy':
            # 买入：找第一条低于当前价的线
            for line in grid_lines:
                if line < current_price:
                    return line
            return None
        elif direction == 'sell':
            # 卖出：找第一条高于当前价的线
            for line in grid_lines:
                if line > current_price:
                    return line
            return None
        else:
            return None
    
    @staticmethod
    def calculate_next_buy_price(
        current_price: float,
        base_price: float,
        step: float,
        lower_bound: float
    ) -> float:
        """
        计算下一次买入价格（基于固定网格）
        
        Args:
            current_price: 当前价格
            base_price: 基准价
            step: 网格步长
            lower_bound: 网格下沿
            
        Returns:
            下一次买入价格
        """
        # 生成网格 (只关心下半部分，upper_bound 设为 base_price 即可截断上半部分生成)
        grid = GridCalculator.generate_fixed_grid_lines(base_price, step, lower_bound, base_price)
        
        # 找到最近的买入线
        next_buy = GridCalculator.find_nearest_grid_line(current_price, grid['buy_lines'], 'buy')
        
        if next_buy is None:
            # 如果没有可用的买入线，返回下沿
            return lower_bound
        
        return next_buy
    
    @staticmethod
    def calculate_next_sell_price(
        current_price: float,
        base_price: float,
        step: float,
        upper_bound: float
    ) -> float:
        """
        计算下一次卖出价格（基于固定网格）
        
        Args:
            current_price: 当前价格
            base_price: 基准价
            step: 网格步长
            upper_bound: 网格上沿
            
        Returns:
            下一次卖出价格
        """
        # 生成网格 (只关心上半部分，lower_bound 设为 base_price 即可截断下半部分生成)
        grid = GridCalculator.generate_fixed_grid_lines(base_price, step, base_price, upper_bound)
        
        # 找到最近的卖出线
        next_sell = GridCalculator.find_nearest_grid_line(current_price, grid['sell_lines'], 'sell')
        
        if next_sell is None:
            # 如果没有可用的卖出线，返回上沿
            return upper_bound
        
        return next_sell
    
    @staticmethod
    def determine_alert_status(
        current_price: float,
        next_buy_price: float,
        next_sell_price: float
    ) -> str:
        """
        判断提醒状态
        
        Args:
            current_price: 当前价格
            next_buy_price: 下一次买入价
            next_sell_price: 下一次卖出价
            
        Returns:
            "buy" | "sell" | "none"
        """
        if current_price <= next_buy_price:
            return "buy"
        elif current_price >= next_sell_price:
            return "sell"
        else:
            return "none"

    @staticmethod
    def calculate_next_buy_amount(price: float, quantity: int) -> float:
        """计算下次买入金额"""
        return round(price * quantity, 2)

    @staticmethod
    def calculate_next_sell_amount(price: float, quantity: int) -> float:
        """计算下次卖出金额"""
        return round(price * quantity, 2)
    
    @staticmethod
    def calculate_distance_to_next_level(current_price: float, target_price: float) -> float:
        """计算距离下一个触发点的距离"""
        return round(abs(target_price - current_price), 2)
