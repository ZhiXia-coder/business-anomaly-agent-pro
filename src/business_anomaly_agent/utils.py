from typing import Optional

import pandas as pd


def safe_float(value) -> Optional[float]:
    try:
        if value is None or pd.isna(value):
            return None
        return float(value)
    except Exception:
        return None


def pct(value: Optional[float]) -> str:
    if value is None:
        return "N/A"
    return f"{value * 100:.2f}%"


def number(value: Optional[float]) -> str:
    if value is None:
        return "N/A"
    return f"{value:,.2f}"
