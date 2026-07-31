"""Constructs Daily/H4 candles from H1 history, aligned to the grid the
strategy was actually developed and validated on (TradingView's), instead
of consuming MT5's native D1/H4 bars directly.

Background (see this session's own investigation, not restated here in
full): MT5's native D1/H4 bars and TradingView's own D1/H4 grid partition
the same underlying tick stream differently -- they are NOT the same
candles, just phase-shifted copies of them. A structure real and
detectable on one grid can be structurally invisible on the other. Since
the strategy's rules (key levels, OCLs, rejections) were defined against
TradingView's grid, that's the grid production code needs to run on --
MT5 native D1/H4 bars are no longer consumed for strategy purposes
anywhere in this codebase; H1 (which needs no reconstruction -- every
hour boundary is trivially valid on both grids) is the sole native input,
and D1/H4 are built from it here.

Grid anchor, confirmed empirically against real chart data (exact-OHLC
matching, not inference) for two Deriv synthetics and one forex.com pair:

  - Deriv synthetics (24/7, no real trading session): FIXED anchor.
    H4 grid = cache-naive hour % 4 == 1 (01/05/09/13/17/21).
    D1 grid = cache-naive hour == 21 (24h period, single anchor hour).
    Confirmed on Volatility 75 Index AND Volatility 25 Index independently
    -- same phase on both, supporting one shared Deriv-wide constant.

  - forex.com/Exness pairs (real trading sessions): DST-DEPENDENT anchor.
    Confirmed on GBPUSD H4: a July (US DST) reading resolves to cache-naive
    hour % 4 == 1 -- the SAME phase as Deriv, apparently coincidentally --
    while a January (US standard time) reading resolves to hour % 4 == 2,
    a clean 1-hour shift. This is the signature of a real-world session
    anchor (assumed NY close) that itself moves with US DST, rather than a
    fixed broker-clock offset. D1's own DST-dependence was NOT
    independently verified the same way (no separate D1 chart reads were
    taken) -- it's inferred from the H4 result on the reasoning that a
    broker's Daily candle and its intraday grid normally share one
    underlying session-rollover convention. If that inference turns out
    wrong, only _FOREX_D1_ANCHOR_HOUR below needs correcting -- nothing
    else in this module or its callers.

This module does NOT know or care about each broker's raw UTC offset --
it only needs "is this date inside the US DST window", which `zoneinfo`
resolves exactly (including real transition-day edge cases) without any
broker-specific calibration. The two empirically-measured anchor hours
(1 for DST, 2 for standard time) are then looked up directly.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

from ..strategy.models import Candle, Timeframe

_TIMEFRAME_SPAN_HOURS: Dict[Timeframe, int] = {Timeframe.D1: 24, Timeframe.H4: 4}

# Deriv: fixed, no DST -- confirmed on two independent synthetic pairs.
_DERIV_ANCHOR_HOUR: Dict[Timeframe, int] = {Timeframe.D1: 21, Timeframe.H4: 1}

# forex.com/Exness: DST-dependent -- confirmed on GBPUSD H4 (two seasonal
# reads, one-hour shift observed exactly as the US DST signature predicts).
# D1 values are the same numbers per the module docstring's inference note
# -- correct this pair alone if a future D1-specific check disagrees.
_FOREX_H4_ANCHOR_HOUR = {True: 1, False: 2}  # keyed by "is DST in effect"
_FOREX_D1_ANCHOR_HOUR = {True: 21, False: 22}  # inferred, not independently verified

_NY_ZONE = ZoneInfo("America/New_York")


def _is_us_dst(on_date: date) -> bool:
    """Whether US DST (and therefore the assumed NY-session anchor's
    1-hour shift) is in effect on `on_date`. Uses zoneinfo's own,
    correct transition-rule resolution -- no hardcoded transition dates
    here, so this stays correct for any year without maintenance."""
    probe = datetime(on_date.year, on_date.month, on_date.day, 12, 0, tzinfo=_NY_ZONE)
    return probe.dst() != timedelta(0)


def _anchor_hour(cache_naive_date: date, timeframe: Timeframe, broker_source: str) -> int:
    if broker_source == "deriv":
        return _DERIV_ANCHOR_HOUR[timeframe]
    if broker_source == "forex_com":
        is_dst = _is_us_dst(cache_naive_date)
        table = _FOREX_H4_ANCHOR_HOUR if timeframe == Timeframe.H4 else _FOREX_D1_ANCHOR_HOUR
        return table[is_dst]
    raise ValueError(f"unknown broker_source {broker_source!r} -- expected 'deriv' or 'forex_com'")


def snap_to_grid(cache_naive: datetime, timeframe: Timeframe, broker_source: str) -> datetime:
    """Floors `cache_naive` to the hour, then snaps DOWN to the nearest
    valid grid boundary for this timeframe and broker -- not just the
    nearest hour. Mirrors chart_check.py's own (fixed) snap_to_grid; kept
    in sync by chart_check.py importing this function directly rather
    than maintaining its own copy.

    The DST check is evaluated against `cache_naive`'s own date, which is
    a deliberate, known-imprecise choice right at the exact DST
    transition instant (a few hours, twice a year) -- see module
    docstring. Not worth resolving more precisely for how rarely it
    matters."""
    floored = cache_naive.replace(minute=0, second=0, microsecond=0)
    span_hours = _TIMEFRAME_SPAN_HOURS[timeframe]
    anchor = _anchor_hour(floored.date(), timeframe, broker_source)
    delta_hours = (floored.hour - anchor) % span_hours
    return floored - timedelta(hours=delta_hours)


def _aggregate(h1_by_time: Dict[datetime, Candle], start: datetime, span_hours: int) -> Optional[Candle]:
    """`span_hours` consecutive H1 bars starting at `start`, aggregated
    into one candle. None if any hour in the span is missing from
    `h1_by_time` -- including implicitly at the live edge, where the
    still-forming hour hasn't closed yet (see mt5_client.fetch_candles'
    own fix for why that hour is never even present here to begin with)."""
    bars = []
    for i in range(span_hours):
        bar = h1_by_time.get(start + timedelta(hours=i))
        if bar is None:
            return None
        bars.append(bar)
    return Candle(
        time=start, open=bars[0].open, high=max(b.high for b in bars),
        low=min(b.low for b in bars), close=bars[-1].close,
    )


def construct_series(h1_candles: Sequence[Candle], timeframe: Timeframe, broker_source: str) -> List[Candle]:
    """Builds the full D1 or H4 series from H1 history, grid-aligned per
    `broker_source`. Only emits a candle once EVERY one of its
    constituent H1 bars is present in `h1_candles` -- there is no
    separate "is this still forming" check here, because there's nothing
    to check: a window with a missing bar (whether missing because it
    genuinely hasn't happened yet, live, or because of a data gap) simply
    never produces a candle. This is what makes Item 3 (the live
    scheduler's own still-forming-bar bug) resolve as a side effect HERE
    specifically -- but only because `mt5_client.fetch_candles` itself
    was fixed to never hand this function a still-forming H1 bar in the
    first place (see its own docstring). Without that fix, this function
    would happily aggregate a still-forming H1 bar into a "closed" D1/H4
    candle -- it has no live-clock awareness of its own, deliberately,
    since it's meant to work identically for backtest (fully historical,
    no "still forming" concept at all) and live use.

    Deliberately does NOT snap once at the start and then step blindly by
    `span_hours` -- for forex.com pairs, the anchor hour itself changes
    across a DST transition (see module docstring), so a fixed periodic
    step silently drifts out of phase for the rest of the series past the
    first transition it crosses (caught by testing this against a real
    DST-boundary window, not assumed). Instead, every candidate hour is
    independently checked against ITS OWN date's anchor, so the series
    self-corrects across a transition with no carried state. This can
    produce a single slightly-short or slightly-overlapping window right
    at the actual transition date itself (a few hours, twice a year) --
    a known, minor, unavoidable-without-more-reference-data limitation,
    not silently wrong for the rest of the series afterward."""
    span_hours = _TIMEFRAME_SPAN_HOURS[timeframe]
    if not h1_candles:
        return []
    h1_by_time = {c.time: c for c in h1_candles}
    end = h1_candles[-1].time + timedelta(hours=1)

    series: List[Candle] = []
    t = h1_candles[0].time.replace(minute=0, second=0, microsecond=0)
    while t < end:
        anchor = _anchor_hour(t.date(), timeframe, broker_source)
        if (t.hour - anchor) % span_hours == 0:
            candle = _aggregate(h1_by_time, t, span_hours)
            if candle is not None:
                series.append(candle)
                t += timedelta(hours=span_hours)
                continue
        t += timedelta(hours=1)
    return series


def construct_h4_series(h1_candles: Sequence[Candle], broker_source: str) -> List[Candle]:
    return construct_series(h1_candles, Timeframe.H4, broker_source)


def construct_d1_series(h1_candles: Sequence[Candle], broker_source: str) -> List[Candle]:
    return construct_series(h1_candles, Timeframe.D1, broker_source)
