"""Historical data pipeline: pulls ~2-3 years of D1/H4/H1 candles (cheap;
a few thousand bars each) plus a lazy, on-demand M5 source per pair from
the two central MT5 terminals, caching locally as CSV (one of the two
formats the spec explicitly allows -- parquet's own added dependency,
pyarrow, was too network-flaky to install reliably in this build
environment, so CSV was the pragmatic choice here; switching back to
parquet later is a one-line change in save/load if desired) so repeated
backtest runs don't re-fetch from MT5 every time -- only when explicitly
refreshed (`force_refresh=True`), per spec.

M5 is deliberately NOT pulled upfront: `copy_rates_range` for the full
multi-year M5 range (~315k bars/symbol for 3 years) hits an MT5
history-depth/IPC limit that D1/H4/H1 never approach. Per the strategy,
M5 is only ever consulted in narrow windows while a signal is active
(pending-fill, in-drawdown SCOB scanning, walking to SL/TP) -- see
`LazyM5Cache` below and `simulator.py`'s window-growth loop, which fetch
M5 in small, bounded, on-demand ranges instead.

UNVERIFIED beyond the cache read/write logic: the actual MT5 fetch calls
(`Mt5Client.fetch_candles_range`) inherit the same caveats as
`data/mt5_client.py` -- no live terminal available in this build
environment. The orchestration logic here (sequencing, cache-hit
skipping, per-pair error isolation) is tested against a fake client
stand-in instead.

Sequential single-connection-per-process constraint (same as the live
analyzer, per spec): connects to the Deriv terminal, pulls/simulates all
synthetic pairs, disconnects; then connects to the forex.com-linked
terminal and does the same for forex pairs. Never both connections open
at once -- the MetaTrader5 package holds one connection per process.
Since M5 now fetches lazily *during* a pair's simulation rather than
entirely upfront, the connection has to stay open for that pair's whole
simulation, not just its fetch -- see `iter_pair_history`, a generator
that yields one pair at a time while its broker's connection is held
open, instead of returning one big pre-fetched dict.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

import pandas as pd

from ..data.candle_construction import construct_d1_series, construct_h4_series
from ..data.mt5_client import Mt5Client
from ..strategy.models import Candle, Timeframe
from .models import PairHistoricalData

logger = logging.getLogger(__name__)

_TIMEFRAME_CACHE_SUFFIX = {
    Timeframe.D1: "D1",
    Timeframe.H4: "H4",
    Timeframe.H1: "H1",
    Timeframe.M5: "M5",
}

# Defense-in-depth cap on any single MT5 fetch_candles_range call for M5,
# independent of how the caller paces its window growth -- no on-demand
# M5 fetch here ever spans more than this many days in one MT5 call.
MAX_M5_CHUNK_DAYS = 120


@dataclass
class PairSpec:
    symbol: str
    broker_source: str  # "deriv" | "forex_com"


def _cache_path(cache_dir: Path, symbol: str, timeframe: Timeframe) -> Path:
    safe_symbol = symbol.replace(" ", "_").replace("/", "_")
    return cache_dir / f"{safe_symbol}_{_TIMEFRAME_CACHE_SUFFIX[timeframe]}.csv"


def _ranges_cache_path(cache_dir: Path, symbol: str) -> Path:
    safe_symbol = symbol.replace(" ", "_").replace("/", "_")
    return cache_dir / f"{safe_symbol}_M5_ranges.json"


def save_candles_to_cache(candles: Sequence[Candle], cache_dir: Path, symbol: str, timeframe: Timeframe) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame([
        {"time": c.time, "open": c.open, "high": c.high, "low": c.low, "close": c.close}
        for c in candles
    ])
    df.to_csv(_cache_path(cache_dir, symbol, timeframe), index=False)


def load_candles_from_cache(cache_dir: Path, symbol: str, timeframe: Timeframe) -> Optional[List[Candle]]:
    path = _cache_path(cache_dir, symbol, timeframe)
    if not path.exists():
        return None
    df = pd.read_csv(path, parse_dates=["time"])
    return [
        Candle(time=row.time.to_pydatetime(), open=row.open, high=row.high, low=row.low, close=row.close)
        for row in df.itertuples()
    ]


def _load_covered_ranges(cache_dir: Path, symbol: str) -> List[Tuple[datetime, datetime]]:
    path = _ranges_cache_path(cache_dir, symbol)
    if not path.exists():
        return []
    raw = json.loads(path.read_text())
    return sorted((datetime.fromisoformat(s), datetime.fromisoformat(e)) for s, e in raw)


def _save_covered_ranges(cache_dir: Path, symbol: str, covered: Sequence[Tuple[datetime, datetime]]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _ranges_cache_path(cache_dir, symbol)
    path.write_text(json.dumps([[s.isoformat(), e.isoformat()] for s, e in covered]))


def _split_into_chunks(date_from: datetime, date_to: datetime, max_days: int) -> List[Tuple[datetime, datetime]]:
    """Splits [date_from, date_to] into consecutive sub-ranges no wider
    than `max_days`, so a single MT5 call never requests a span large
    enough to risk the same history-depth/IPC limit this whole lazy
    scheme exists to avoid."""
    step = timedelta(days=max_days)
    chunks: List[Tuple[datetime, datetime]] = []
    cursor = date_from
    while cursor < date_to:
        chunk_end = min(cursor + step, date_to)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end
    return chunks or [(date_from, date_to)]


class LazyM5Cache:
    """On-demand, interval-tracked M5 candle cache for one symbol, bound
    to a live MT5 connection.

    `get_range(date_from, date_to)` fetches only the sub-ranges not
    already covered (by an earlier call this run, or a prior run's disk
    cache), merges them into an in-memory candle list plus a disjoint
    covered-interval list, persists both to disk, and returns the
    requested slice. A multi-year backtest never needs to know M5's
    history-depth limit exists: every actual MT5 call is for a small
    window around a signal's active period (see simulator.py), and
    `MAX_M5_CHUNK_DAYS` caps it further regardless of caller behavior.

    Persists using the same per-timeframe CSV as D1/H4/H1
    (`save_candles_to_cache`/`load_candles_from_cache`) plus a
    `{symbol}_M5_ranges.json` sidecar recording covered intervals.
    """

    def __init__(self, mt5_client: Mt5Client, symbol: str, cache_dir: Path, force_refresh: bool = False):
        self._client = mt5_client
        self._symbol = symbol
        self._cache_dir = cache_dir
        if force_refresh:
            self._candles: List[Candle] = []
            self._covered: List[Tuple[datetime, datetime]] = []
        else:
            self._candles = load_candles_from_cache(cache_dir, symbol, Timeframe.M5) or []
            self._covered = _load_covered_ranges(cache_dir, symbol)

    def get_range(self, date_from: datetime, date_to: datetime) -> List[Candle]:
        missing = self._missing_subranges(date_from, date_to)
        fetched_any = False
        for gap_from, gap_to in missing:
            for chunk_from, chunk_to in _split_into_chunks(gap_from, gap_to, MAX_M5_CHUNK_DAYS):
                logger.info("Fetching %s/M5 on demand (%s to %s)", self._symbol, chunk_from, chunk_to)
                candles = self._client.fetch_candles_range(self._symbol, Timeframe.M5, chunk_from, chunk_to)
                self._merge_candles(candles)
                fetched_any = True
            self._merge_covered(gap_from, gap_to)
        if fetched_any:
            self._persist()
        return [c for c in self._candles if date_from <= c.time <= date_to]

    def _missing_subranges(self, date_from: datetime, date_to: datetime) -> List[Tuple[datetime, datetime]]:
        """Standard interval subtraction: [date_from, date_to] minus the
        already-covered (sorted, disjoint) intervals."""
        missing: List[Tuple[datetime, datetime]] = []
        cursor = date_from
        for start, end in self._covered:
            if end < cursor:
                continue
            if start > date_to:
                break
            if start > cursor:
                missing.append((cursor, min(start, date_to)))
            cursor = max(cursor, end + timedelta(microseconds=1))
            if cursor > date_to:
                break
        if cursor <= date_to:
            missing.append((cursor, date_to))
        return missing

    def _merge_candles(self, new_candles: Sequence[Candle]) -> None:
        if not new_candles:
            return
        by_time = {c.time: c for c in self._candles}
        for c in new_candles:
            by_time[c.time] = c
        self._candles = [by_time[t] for t in sorted(by_time)]

    def _merge_covered(self, start: datetime, end: datetime) -> None:
        intervals = sorted(self._covered + [(start, end)])
        merged: List[Tuple[datetime, datetime]] = []
        for s, e in intervals:
            if merged and s <= merged[-1][1] + timedelta(microseconds=1):
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        self._covered = merged

    def _persist(self) -> None:
        save_candles_to_cache(self._candles, self._cache_dir, self._symbol, Timeframe.M5)
        _save_covered_ranges(self._cache_dir, self._symbol, self._covered)


def fetch_pair_history(
    mt5_client: Mt5Client,
    symbol: str,
    broker_source: str,
    cache_dir: Path,
    years: float = 3.0,
    force_refresh: bool = False,
) -> PairHistoricalData:
    """One symbol's D1/H4/H1 history -- plus a `LazyM5Cache` bound to
    `mt5_client` for on-demand M5 windows (M5 is deliberately NOT fetched
    here; see module docstring).

    Only H1 is ever fetched/cached natively from MT5 now -- D1 and H4 are
    derived from it via `candle_construction`, on TradingView's own grid
    (which the strategy was actually developed and validated on), not
    MT5's native D1/H4 bars (a structurally different, phase-shifted
    partition of the same tick data -- see candle_construction's own
    module docstring for why this isn't optional). This also means D1/H4
    are no longer separately cached: caching only H1 means there's a
    single source of truth on disk, with no risk of a stale D1/H4 cache
    silently drifting out of sync with a refreshed H1 one. Native D1/H4
    fetches remain available on `mt5_client` itself for comparison/
    debugging tooling (see tools/chart_check.py) -- just never consumed
    here."""
    date_to = datetime.now(timezone.utc).replace(tzinfo=None)  # naive, matching Candle.time's convention elsewhere
    date_from = date_to - timedelta(days=int(years * 365))

    h1 = None if force_refresh else load_candles_from_cache(cache_dir, symbol, Timeframe.H1)
    if h1 is None:
        logger.info("Fetching %s/H1 from MT5 (%s to %s)", symbol, date_from, date_to)
        h1 = mt5_client.fetch_candles_range(symbol, Timeframe.H1, date_from, date_to)
        save_candles_to_cache(h1, cache_dir, symbol, Timeframe.H1)

    d1 = construct_d1_series(h1, broker_source)
    h4 = construct_h4_series(h1, broker_source)

    return PairHistoricalData(
        symbol=symbol,
        d1=d1, h4=h4, h1=h1,
        m5=LazyM5Cache(mt5_client, symbol, cache_dir, force_refresh=force_refresh),
        history_end=date_to,
    )


def iter_pair_history(
    pairs: List[PairSpec],
    deriv_terminal_path: str,
    forex_terminal_path: str,
    cache_dir: Path,
    years: float = 3.0,
    force_refresh: bool = False,
    client_factory=Mt5Client,
) -> Iterator[Tuple[str, PairHistoricalData]]:
    """Sequential per spec: connect to Deriv, then for each of its pairs
    yield `(symbol, PairHistoricalData)` while that connection is still
    open, then disconnect once they're all yielded; repeat for the
    forex.com-linked terminal. One pair failing doesn't stop the rest;
    one broker failing to connect doesn't stop the other.

    Unlike the old `fetch_all_history` (removed), this does not return a
    pre-fetched dict: M5 (`data.m5`, a `LazyM5Cache`) fetches lazily
    on-demand during simulation using this same connection, so callers
    MUST do their simulation work for a pair inside the loop body --
    i.e. `for symbol, data in iter_pair_history(...): run_backtest(...)`
    -- before the generator advances to the next pair (or disconnects,
    at the end of a broker's pairs). `client_factory` defaults to the
    real Mt5Client; tests substitute a fake to exercise this
    orchestration without a live terminal."""
    for broker_source, terminal_path in (("deriv", deriv_terminal_path), ("forex_com", forex_terminal_path)):
        symbols = [p.symbol for p in pairs if p.broker_source == broker_source]
        if not symbols:
            continue

        client = client_factory(terminal_path)
        if not client.connect():
            logger.error(
                "Could not connect to the %s terminal at %s -- skipping its %d pair(s)",
                broker_source, terminal_path, len(symbols),
            )
            continue
        try:
            for symbol in symbols:
                try:
                    yield symbol, fetch_pair_history(client, symbol, broker_source, cache_dir, years, force_refresh)
                except Exception:
                    logger.exception("Failed to fetch history for %s", symbol)
        finally:
            client.shutdown()
