from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import datetime
from typing import Optional, Sequence

from .models import Candle


def first_index_at_or_after(candles: Sequence[Candle], moment: datetime) -> int:
    """Index of the first candle whose time is >= moment. Returns
    len(candles) if none qualify (candles assumed sorted ascending)."""
    times = [c.time for c in candles]
    return bisect_left(times, moment)


def last_index_at_or_before(candles: Sequence[Candle], moment: datetime) -> Optional[int]:
    """Index of the last candle whose OWN OPEN time is <= moment -- i.e.
    "where in this series does `moment` fall", with no claim about
    whether that candle has actually closed yet. None if no candle
    qualifies (moment is before the series even starts).

    This is deliberately the plain, un-gated lookup -- for finding a
    bookkeeping position within a timeline (e.g. "which M5 candle is
    `as_of_time` at/after, so a fill/resolution scan can start from the
    next one"), not for deciding what data is safe to feed into strategy
    logic. Use `last_closed_index_at_or_before` instead for that -- see
    its own docstring for why the two are NOT interchangeable despite
    looking similar."""
    times = [c.time for c in candles]
    idx = bisect_right(times, moment) - 1
    return idx if idx >= 0 else None


def last_closed_index_at_or_before(candles: Sequence[Candle], moment: datetime) -> Optional[int]:
    """Index of the last candle actually *closed* as of `moment`. None if
    no candle qualifies (moment is before the series even starts, or only
    the still-forming first candle is available). This is what the
    backtester uses to truncate a candle series to "what would have been
    visible at this point in simulated time" -- the entire no-lookahead
    guarantee rests on always slicing candles as `candles[:index+1]`
    using this.

    `Candle.time` is each bar's OPEN time (see data/mt5_client.py), not
    its close time -- a candle is only genuinely closed once a LATER
    candle has actually begun at or before `moment`. Comparing `moment`
    directly against candles[idx].time (the old, buggy version) instead
    answered "which candle had already OPENED by moment", which for the
    most recent qualifying candle is always true up to one full bar-
    period early -- e.g. a Daily candle would be treated as closed for
    the entire 24h it's still forming. This self-derives real bar
    spacing from the data rather than hardcoding each timeframe's
    duration, so it stays correct across D1/H4/H1/M5 and any irregular
    gaps (weekends, DST) without a timeframe parameter."""
    times = [c.time for c in candles]
    idx = bisect_right(times, moment) - 1
    if idx < 0:
        return None
    if idx + 1 >= len(candles) or times[idx + 1] > moment:
        idx -= 1
    return idx if idx >= 0 else None
