"""Minimal indicator math needed by POI detection. Deliberately dependency-free
(no pandas/numpy) so it stays trivially unit-testable and importable by a
future backtester without dragging in the live data pipeline.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from .models import Candle


def true_ranges(candles: Sequence[Candle]) -> List[float]:
    trs: List[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            trs.append(c.high - c.low)
            continue
        prev_close = candles[i - 1].close
        trs.append(max(c.high - c.low, abs(c.high - prev_close), abs(c.low - prev_close)))
    return trs


def atr_series(candles: Sequence[Candle], period: int = 14) -> List[Optional[float]]:
    """Wilder's ATR, aligned index-for-index with `candles`. Entries before
    `period` candles have accumulated are None."""
    trs = true_ranges(candles)
    atrs: List[Optional[float]] = [None] * len(candles)
    if len(candles) < period:
        return atrs

    atrs[period - 1] = sum(trs[:period]) / period
    for i in range(period, len(candles)):
        atrs[i] = (atrs[i - 1] * (period - 1) + trs[i]) / period
    return atrs
