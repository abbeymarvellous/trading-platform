"""Reset-boundary logic (see spec's "Reset logic" section).

Deliberately split along the same line as the rest of this package: the
*detection* of a live weekend/holiday closure requires actually talking to
MT5 (`symbol_info(symbol).trade_mode`, or watching for tick/candle data to
stop arriving) -- that's the data layer's job (`data/mt5_client.py`, not
built yet), not something derivable from a closed set of OHLC candles.
Everything here is pure: it takes whatever the data layer already
determined (as a plain optional timestamp) and combines it with the
candle-derived daily boundary. No wall-clock hour is ever hardcoded here,
which is what keeps this DST- and broker-quirk-agnostic per the spec.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional, Sequence

from .models import Candle


def compute_daily_reset_at(d1_candles: Sequence[Candle]) -> Optional[datetime]:
    """The daily reset boundary implied purely by candle data: the CLOSE
    time of the most recently closed Daily candle -- i.e. the start of
    the trading day whose bias that candle's own rejection just set (per
    spec: "today's rejection sets tomorrow's bias, never today's"). A new
    reset is detected by the caller noticing this has advanced since the
    last cycle (see `is_new_reset`) -- not by comparing against a fixed
    clock time, which is what correctly handles DST/broker quirks.

    `d1_candles[-1]` is that candle's own OPEN time (see
    time_utils.last_closed_index_at_or_before's own docstring on why
    Candle.time is always open, never close) -- adding 24h gets its
    close. This is a fixed bar-duration, not a hardcoded wall-clock hour:
    every Daily candle spans exactly 24h regardless of what hour it
    itself opens at, so this stays broker/DST-quirk-agnostic exactly like
    the rest of this module. Without this +24h, a signal derived from
    `d1_candles[-1]`'s own now-confirmed rejection would be created no
    earlier than this candle's true close -- i.e. exactly at what would
    otherwise be its own `reset_at`, giving `compute_expiry_time` (reset_at
    + 24h) a legitimate window instead of expiring the instant it's created."""
    if not d1_candles:
        return None
    return d1_candles[-1].time + timedelta(hours=24)


def resolve_reset_at(
    d1_candles: Sequence[Candle],
    forced_reset_at: Optional[datetime] = None,
) -> Optional[datetime]:
    """Combines the candle-derived daily boundary with an optional forced
    reset (e.g. a forex weekend closure the data layer already detected
    live via MT5). Whichever is more recent wins -- a forced reset that's
    older than the last daily candle is stale and ignored."""
    daily = compute_daily_reset_at(d1_candles)
    if daily is None:
        return forced_reset_at
    if forced_reset_at is None:
        return daily
    return max(daily, forced_reset_at)


def is_new_reset(previous_reset_at: Optional[datetime], current_reset_at: Optional[datetime]) -> bool:
    """Whether the effective reset boundary has advanced since the last
    cycle. This is what the ledger uses to decide whether to clear any
    pending candidate/signal state for a pair -- "fresh analysis starts
    from Daily next cycle" per spec."""
    if current_reset_at is None:
        return False
    if previous_reset_at is None:
        return True
    return current_reset_at > previous_reset_at


def compute_expiry_time(
    reset_at: datetime,
    broker_source: str,
    next_weekend_close_at: Optional[datetime] = None,
) -> datetime:
    """A pending limit order expires at the pair's *next* reset. Since
    Daily candles are inherently ~24h apart in server time, the next one
    is estimated as `reset_at + 24h` -- derived from the actually observed
    boundary rather than a hardcoded wall-clock hour, so it inherits
    whatever DST/quirk adjustment the broker's own candle timestamps
    already reflect.

    For forex pairs, `next_weekend_close_at` (again, MT5-detected by the
    data layer, not computed here) can bring the expiry forward to
    whichever comes first -- daily reset or weekend close -- per spec.
    Synthetic pairs (broker_source == "deriv") trade 24/7 and never pass
    this.
    """
    next_daily_reset = reset_at + timedelta(hours=24)
    if broker_source == "forex_com" and next_weekend_close_at is not None:
        return min(next_daily_reset, next_weekend_close_at)
    return next_daily_reset
