from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class GridConfig:
    """网格配置数据模型"""
    code: str
    upper: float
    lower: float
    step: float
    base_price: float
    trade_num: int
    created_at: str
    updated_at: str
    
    def validate(self) -> None:
        """验证数据完整性"""
        if self.upper <= self.lower:
            raise ValueError("网格上沿必须大于下沿")
        if self.step <= 0:
            raise ValueError("网格步长必须大于0")
        if self.lower <= 0:
            raise ValueError("网格下沿必须大于0")
        if not self.code or len(self.code) != 6:
            raise ValueError("股票代码必须是6位数字")


@dataclass
class GridAlert:
    """网格提醒数据模型（运行时计算，不存储）"""
    config: GridConfig
    current_price: float
    next_buy_price: float
    next_sell_price: float
    alert_status: str
    next_buy_num: Optional[int] = None
    next_sell_num: Optional[int] = None
    next_buy_amount: Optional[float] = None
    next_sell_amount: Optional[float] = None
    stock_name: Optional[str] = None
    
    def to_dict(self) -> dict:
        """转换为字典格式（用于 API 响应）"""
        return {
            'code': self.config.code,
            'name': self.stock_name or self.config.code,
            'upper': self.config.upper,
            'lower': self.config.lower,
            'step': self.config.step,
            'base_price': self.config.base_price,
            'current_price': self.current_price,
            'next_buy_price': self.next_buy_price,
            'next_sell_price': self.next_sell_price,
            'alert_status': self.alert_status,
            'created_at': self.config.created_at,
            'updated_at': self.config.updated_at,
            'trade_num': self.config.trade_num,
            'next_buy_num': self.next_buy_num,
            'next_sell_num': self.next_sell_num,
            'next_buy_amount': self.next_buy_amount,
            'next_sell_amount': self.next_sell_amount
        }
