# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any, Optional


def safe_float(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def fmt_price(v: Any) -> str:
    x = safe_float(v)
    return f"{x:.2f}" if x is not None else "-"


def fmt_pct(v: Any) -> str:
    x = safe_float(v)
    if x is None:
        return "-"
    sign = "+" if x > 0 else ""
    return f"{sign}{x:.2f}%"


def is_positive(v: Any) -> bool:
    x = safe_float(v)
    return bool(x is not None and x > 0)


def is_negative(v: Any) -> bool:
    x = safe_float(v)
    return bool(x is not None and x < 0)

