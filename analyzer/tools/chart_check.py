#!/usr/bin/env python
"""chart_check.py -- reconcile a TradingView (Lagos/WAT) chart reading against
this repo's cached MT5 candle data, for manual trade verification.

Background (confirmed empirically against real candle data, across
Volatility 75 Index, Volatility 25 Index, and GBPUSD):

  - Daily bars use a session-rollover convention: WAT = cache-naive + 3h.
  - Intraday bars (H1/H4/M5) use a plain UTC grid: WAT = cache-naive + 1h.
    (These are DIFFERENT offsets -- do not apply the Daily rule to intraday
    timeframes or vice versa.)
  - The TradingView grid ITSELF is broker-conditional, not one universal
    constant -- see `analyzer.data.candle_construction`'s own module
    docstring for the full picture:
      * Deriv synthetics: fixed anchor, no DST (24/7 instruments).
      * forex.com/Exness pairs: DST-DEPENDENT anchor (confirmed via a
        one-hour shift between a July and a January GBPUSD reading) --
        this tool now requires --broker-source so it can pick the right
        one.
  - MT5's native H4 grid is fixed at cache-naive 00/04/08/12/16/20,
    structurally different from TradingView's grid in either broker case
    -- they partition the SAME underlying tick stream differently. Same
    logic applies to D1.

This tool imports its actual grid-construction logic (`snap_to_grid`,
`construct_series`) directly from `analyzer.data.candle_construction` --
the same module production code (`data_pipeline.py`, `scheduler.py`) now
uses to build the D1/H4 candles the live strategy actually runs on. There
is deliberately no separate copy of this logic here to drift out of sync.

This tool does NOT try to make the two grids coincide (they structurally
can't). Instead, for a given WAT timestamp it shows you both:
  (a) the RECONSTRUCTED candle -- what TradingView shows, and what the
      strategy now actually runs on;
  (b) the NATIVE MT5 candle(s) -- what the strategy USED to run on before
      this fix, kept here purely for comparison/debugging (native D1/H4
      fetches remain available on Mt5Client for exactly this reason, even
      though production code no longer consumes them for strategy
      purposes).

Usage:
  python chart_check.py --symbol "Volatility 75 Index" --broker-source deriv --wat "2026-06-24 02:00" --timeframe H4
  python chart_check.py --symbol "Volatility 75 Index" --broker-source deriv --wat "2026-06-24" --timeframe D1
  python chart_check.py --symbol "GBPUSD" --broker-source forex_com --wat "2026-07-20 18:00" --timeframe H4

--timeframe H1 needs no reconstruction (a straight 1h-shifted lookup is
always valid, and doesn't depend on --broker-source); H4/D1 are
reconstructed from H1 as described above.
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from analyzer.data.candle_construction import construct_series, snap_to_grid  # noqa: E402
from analyzer.strategy.models import Candle, Timeframe  # noqa: E402

DAILY_OFFSET_HOURS = 3   # WAT = cache-naive + 3h (Daily session-rollover convention)
INTRADAY_OFFSET_HOURS = 1  # WAT = cache-naive + 1h (plain UTC grid: H1/H4/M5)

_TIMEFRAME_BY_NAME = {"D1": Timeframe.D1, "H4": Timeframe.H4, "H1": Timeframe.H1}
_SPAN_HOURS = {"D1": 24, "H4": 4, "H1": 1}


def _color(c: Candle) -> str:
    if c.close > c.open:
        return "bullish"
    if c.close < c.open:
        return "bearish"
    return "doji"


def _fmt(c: Optional[Candle]) -> str:
    if c is None:
        return "NO CANDLE at this exact timestamp"
    return f"{c.time}  O={c.open} H={c.high} L={c.low} C={c.close}  ({_color(c)})"


def safe_symbol(symbol: str) -> str:
    return symbol.replace(" ", "_").replace("/", "_")


def load_csv(path: Path) -> List[Candle]:
    rows = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            rows.append(Candle(
                time=datetime.fromisoformat(row["time"]),
                open=float(row["open"]), high=float(row["high"]),
                low=float(row["low"]), close=float(row["close"]),
            ))
    return rows


def wat_to_cache_naive(wat: datetime, timeframe: str) -> datetime:
    offset = DAILY_OFFSET_HOURS if timeframe == "D1" else INTRADAY_OFFSET_HOURS
    return wat - timedelta(hours=offset)


def native_overlapping(native_by_time: Dict[datetime, Candle], native_span_hours: int,
                        window_start: datetime, window_hours: int) -> List[Candle]:
    """Every native candle (D1 or H4) whose own [time, time+native_span) window
    overlaps [window_start, window_start+window_hours)."""
    window_end = window_start + timedelta(hours=window_hours)
    result = []
    for t, c in sorted(native_by_time.items()):
        c_end = t + timedelta(hours=native_span_hours)
        if t < window_end and c_end > window_start:
            result.append(c)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbol", required=True, help='e.g. "Volatility 75 Index"')
    parser.add_argument("--broker-source", required=True, choices=["deriv", "forex_com"],
                         help="Which grid convention applies -- see module docstring")
    parser.add_argument("--wat", required=True, help='WAT timestamp, e.g. "2026-06-24 02:00" or "2026-06-24" for D1')
    parser.add_argument("--timeframe", required=True, choices=["D1", "H4", "H1"])
    parser.add_argument("--cache-dir", default="backtest_cache")
    args = parser.parse_args()

    cache_dir = Path(args.cache_dir)
    sym = safe_symbol(args.symbol)

    wat = datetime.fromisoformat(args.wat)
    cache_naive = wat_to_cache_naive(wat, args.timeframe)
    offset = DAILY_OFFSET_HOURS if args.timeframe == "D1" else INTRADAY_OFFSET_HOURS

    print(f"Symbol:           {args.symbol}  (broker_source={args.broker_source})")
    print(f"WAT input:        {wat}  (timeframe {args.timeframe})")
    print(f"Conversion rule:  WAT = cache-naive + {offset}h  ->  cache-naive = {cache_naive}")
    print()

    h1_path = cache_dir / f"{sym}_H1.csv"
    if not h1_path.exists():
        print(f"ERROR: no H1 cache found at {h1_path}")
        return
    h1_candles = load_csv(h1_path)
    h1_by_time = {c.time: c for c in h1_candles}

    if args.timeframe == "H1":
        c = h1_by_time.get(cache_naive.replace(minute=0, second=0, microsecond=0))
        print("=== H1: direct lookup (no reconstruction needed) ===")
        print(f"  {_fmt(c)}")
        return

    timeframe = _TIMEFRAME_BY_NAME[args.timeframe]
    span_hours = _SPAN_HOURS[args.timeframe]

    # Reconstructed (TradingView-equivalent) candle -- same
    # snap_to_grid/construct_series production code data_pipeline.py and
    # scheduler.py now actually run on.
    recon_start = snap_to_grid(cache_naive, timeframe, args.broker_source)
    series = construct_series(h1_candles, timeframe, args.broker_source)
    recon = next((c for c in series if c.time == recon_start), None)
    print(f"=== RECONSTRUCTED candle (what TradingView shows, and what the strategy now runs on) "
          f"-- {span_hours}x H1 aggregate from {recon_start} ===")
    print(f"  {_fmt(recon)}")
    print()

    # Native MT5 candle(s) overlapping the same window -- kept purely for
    # comparison; production code no longer consumes these.
    native_path = cache_dir / f"{sym}_{args.timeframe}.csv"
    if not native_path.exists():
        print(f"ERROR: no native {args.timeframe} cache found at {native_path}")
        return
    native_by_time = {c.time: c for c in load_csv(native_path)}
    overlapping = native_overlapping(native_by_time, span_hours, recon_start, span_hours)
    print(f"=== NATIVE MT5 {args.timeframe} candle(s) overlapping that window "
          f"(what the strategy used to run on, before this fix) ===")
    if not overlapping:
        print("  none found (out of cached range?)")
    else:
        for c in overlapping:
            print(f"  {_fmt(c)}")
        if len(overlapping) > 1:
            print(f"  NOTE: {len(overlapping)} native candles overlap this single TradingView-equivalent window --")
            print("  the two platforms' grids are phase-shifted, not aligned. A structure visible on one")
            print("  candle's boundary on TradingView will generally straddle two native MT5 candles here.")


if __name__ == "__main__":
    main()
