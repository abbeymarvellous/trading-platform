"""Live MT5 terminal connection + candle fetching.

UNVERIFIED: written and reviewed without a live MT5 terminal available in
this build environment. The `MetaTrader5` package itself installs and
imports cleanly here (confirmed), and `mt5.initialize()` correctly
returns `False` with a descriptive `mt5.last_error()` rather than raising
when no terminal is reachable (also confirmed, via IPC timeout against a
non-running terminal) -- but nothing here has been exercised against a
real, logged-in terminal. Before relying on this in production:

  - Confirm `copy_rates_from_pos` returns bars in the field names assumed
    below (`time`/`open`/`high`/`low`/`close` -- standard per the MT5
    Python API docs, but never actually observed here).
  - Confirm the weekend-closure heuristic in `is_market_closed` actually
    matches how your forex.com-linked broker reports `trade_mode` outside
    trading hours -- the spec explicitly flags this as varying by broker,
    and `SYMBOL_TRADE_MODE_FULL` may not be the only "market open" value
    depending on your account/symbol config.
  - Confirm candle timestamps from your broker's server clock convert
    sensibly via `datetime.utcfromtimestamp` for your purposes -- MT5
    returns Unix timestamps in the terminal's server time, not
    necessarily true UTC.

Per the deployment topology: this class holds ONE connection to ONE
terminal (the `MetaTrader5` package is a single global connection per
Python process) -- run two separate OS processes (main_deriv.py /
main_forex.py), never two Mt5Client instances in the same process.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import List, Optional

import MetaTrader5 as mt5

from ..strategy.models import Candle, Timeframe

logger = logging.getLogger(__name__)

_TIMEFRAME_DURATION = {
    Timeframe.D1: timedelta(hours=24),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.M5: timedelta(minutes=5),
}

_TIMEFRAME_MAP = {
    Timeframe.D1: mt5.TIMEFRAME_D1,
    Timeframe.H4: mt5.TIMEFRAME_H4,
    Timeframe.H1: mt5.TIMEFRAME_H1,
    Timeframe.M5: mt5.TIMEFRAME_M5,
}


class Mt5ConnectionError(RuntimeError):
    pass


class Mt5Client:
    def __init__(self, terminal_path: str):
        self._terminal_path = terminal_path
        self._connected = False

    def connect(self) -> bool:
        ok = mt5.initialize(path=self._terminal_path)
        if not ok:
            logger.warning("mt5.initialize failed for %s: %s", self._terminal_path, mt5.last_error())
            self._connected = False
            return False
        self._connected = True
        logger.info("Connected to MT5 terminal at %s", self._terminal_path)
        return True

    def ensure_connected(self) -> bool:
        """Call at the top of every cycle. Reconnects on demand rather
        than assuming a prior successful connect() still holds -- a
        terminal restart, crash, or network blip should never crash this
        process, only cause it to retry (per spec's non-functional
        requirement)."""
        if self._connected and mt5.terminal_info() is not None:
            return True
        return self.connect()

    def shutdown(self) -> None:
        mt5.shutdown()
        self._connected = False

    def fetch_candles(self, symbol: str, timeframe: Timeframe, count: int) -> List[Candle]:
        """Last `count` closed bars, oldest first (matches every pure
        strategy function's expected candle ordering).

        Fetches `count + 1` from MT5 and drops the last one -- per MT5's
        own `copy_rates_from_pos` semantics, position 0 (the last element
        of the returned, oldest-first array) is ALWAYS the current,
        still-forming bar, unconditionally, for any timeframe. That's a
        structural guarantee of the API, not something to detect --
        without dropping it, this function's own docstring ("closed
        bars") was never actually true, and every consumer (the daily
        reset boundary, the Daily/H4/H1 cascade, candle_construction's
        own D1/H4 aggregation) would silently treat a bar that hasn't
        finished forming yet as if its final OHLC were already known."""
        mt5_timeframe = _TIMEFRAME_MAP[timeframe]
        rates = mt5.copy_rates_from_pos(symbol, mt5_timeframe, 0, count + 1)
        if rates is None:
            raise Mt5ConnectionError(
                f"copy_rates_from_pos returned None for {symbol}/{timeframe}: {mt5.last_error()}"
            )
        candles = [
            Candle(
                time=datetime.utcfromtimestamp(int(r["time"])),
                open=float(r["open"]), high=float(r["high"]),
                low=float(r["low"]), close=float(r["close"]),
            )
            for r in rates
        ]
        return candles[:-1] if candles else candles

    def fetch_candles_range(self, symbol: str, timeframe: Timeframe, date_from: datetime, date_to: datetime) -> List[Candle]:
        """All closed bars between date_from and date_to (inclusive),
        oldest first. For the backtester's one-time (or periodically
        refreshed) 2-3 year historical pull -- per Phase 5's spec, never
        used from the live continuous loop, which uses `fetch_candles`
        instead.

        `date_to` is commonly "now" at call time (see
        data_pipeline.fetch_pair_history), so the same still-forming-bar
        risk `fetch_candles` guards against can apply here too if the
        requested range's own end reaches into the current, not-yet-
        closed bar. Trims any trailing bar whose own period (per
        `timeframe`'s known duration) hasn't fully elapsed as of the
        actual current UTC time -- not merely `date_to`, since a caller
        could pass a `date_to` in the past for a historical-only backfill,
        where nothing needs trimming at all."""
        mt5_timeframe = _TIMEFRAME_MAP[timeframe]
        rates = mt5.copy_rates_range(symbol, mt5_timeframe, date_from, date_to)
        if rates is None:
            raise Mt5ConnectionError(
                f"copy_rates_range returned None for {symbol}/{timeframe}: {mt5.last_error()}"
            )
        candles = [
            Candle(
                time=datetime.utcfromtimestamp(int(r["time"])),
                open=float(r["open"]), high=float(r["high"]),
                low=float(r["low"]), close=float(r["close"]),
            )
            for r in rates
        ]
        if not candles:
            return candles
        duration = _TIMEFRAME_DURATION[timeframe]
        now = datetime.utcnow()
        if candles[-1].time + duration > now:
            candles = candles[:-1]
        return candles

    def is_market_closed(self, symbol: str) -> Optional[bool]:
        """Best-effort weekend/holiday closure detection per spec
        ("mt5.symbol_info(symbol).trade_mode"). Returns None if symbol
        info isn't available (e.g. bad symbol name, or not connected) --
        callers should treat None as "unknown", not "open"."""
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        return info.trade_mode != mt5.SYMBOL_TRADE_MODE_FULL
