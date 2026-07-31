"""SCOB (Single Candle Order Block) stacking -- confirmation entries added
onto an already-emitted 1H signal while price is in drawdown (between
entry and SL), watched on the 5-minute timeframe.

Pattern (confirmed convention): candle c2 sweeps the prior candle c1's
low (bullish) or high (bearish) -- body or wick, either counts, since a
candle's high/low IS its wick tip regardless of which part reached it --
then candle c3 closes beyond c2's OWN high/low with a body (the mini
BOS). c2 is the order block itself; entry is at its near edge (c2.high
for bullish, c2.low for bearish) -- the edge price broke away from,
expecting a retracement-and-continuation, not the sweep extreme itself.

Risk-cap enforcement lives OUTSIDE this module, in each caller
(`scheduler.process_scobs` live, `backtest.simulator.simulate_scob_addons`
for backtests) -- not here. This function stays a pure, stateless
detector: given a candle window, it returns every structurally valid
SCOB, full stop; it has no notion of risk % or how many have already
been committed. Cumulative-risk cap enforcement needs exactly that kind
of running state (how much has already been committed for THIS parent),
which is the caller's job -- it's what tracks `scob_addon_count`/
`scob_risk_used_pct` (via the ledger, live) or a per-call accumulator
(in the backtester).

Previously the EA was the only thing enforcing
`scob_stacking_risk_cap_pct` (the analyzer emitted every valid SCOB
unconditionally, since it had no visibility into any real subscriber's
actual risk %). The EA no longer does SCOB-specific cap enforcement --
account-wide `max_total_risk_pct` is its only client-side backstop now --
so the analyzer itself assumes a standard hypothetical per-trade risk %
(matching the backtester's own default assumption) purely for cap
math, and stops emitting further add-ons for a parent once that
assumed cumulative risk would exceed the pair's resolved
`scob_stacking_risk_cap_pct`. See `scheduler.process_scobs`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .models import Candle, Direction, EmittedSignalInfo


@dataclass
class ScobSignal:
    direction: Direction
    entry_price: float
    sweep_candle_index: int
    confirmation_candle_index: int


def is_in_drawdown_zone(parent: EmittedSignalInfo, current_price: float) -> bool:
    """Price must be strictly between the parent's entry and SL -- never
    outside that zone, per spec."""
    lo, hi = sorted((parent.entry_price, parent.sl_price))
    return lo < current_price < hi


def has_resolved(parent: EmittedSignalInfo, m5_candles: Sequence[Candle]) -> bool:
    """Whether price has already reached the parent's TP or SL since it
    was emitted -- SCOB watching stops once the setup has resolved."""
    for c in m5_candles:
        if c.time <= parent.emitted_at:
            continue
        if parent.direction == Direction.BUY:
            if c.low <= parent.sl_price or c.high >= parent.tp_price:
                return True
        else:
            if c.high >= parent.sl_price or c.low <= parent.tp_price:
                return True
    return False


def detect_scobs(direction: Direction, m5_candles: Sequence[Candle], start_index: int = 0) -> List[ScobSignal]:
    """Scan for every valid SCOB (in `direction`) whose sweep candle (c2)
    is at or after `start_index`. Multiple valid SCOBs can be found here
    -- each becomes its own add-on signal per spec."""
    results: List[ScobSignal] = []
    for i in range(max(start_index, 1), len(m5_candles) - 1):
        c1, c2, c3 = m5_candles[i - 1], m5_candles[i], m5_candles[i + 1]
        if direction == Direction.BUY:
            swept = c2.low < c1.low
            confirmed = c3.close > c2.high
            entry_price = c2.high
        else:
            swept = c2.high > c1.high
            confirmed = c3.close < c2.low
            entry_price = c2.low
        if swept and confirmed:
            results.append(ScobSignal(
                direction=direction,
                entry_price=entry_price,
                sweep_candle_index=i,
                confirmation_candle_index=i + 1,
            ))
    return results


def derive_scob_signals(
    parent: EmittedSignalInfo,
    m5_candles: Sequence[Candle],
    current_price: float,
) -> List[ScobSignal]:
    """Top-level entry point: only watches for SCOBs while the parent
    trade is open, in drawdown, and not yet resolved. Dedup against
    SCOBs already emitted for this parent is the ledger's job, not this
    (stateless) function's.

    `is_in_drawdown_zone(parent, current_price)` above only gates WHETHER
    to scan at all right now -- it says nothing about whether any
    INDIVIDUAL candidate `detect_scobs` goes on to find is itself a
    legitimate in-drawdown entry. `detect_scobs` re-scans the ENTIRE
    window back to `start_index` (fixed at `emitted_at`, never narrowed)
    on every call, purely on sweep+confirm geometry, with no notion of
    price level at all (see its own docstring) -- so a candidate whose
    own sweep/confirm candles happened during a COMPLETELY SEPARATE
    price excursion (e.g. one that ran price well above entry, into
    profit, before pulling back) can still turn up here, the moment
    `current_price` happens to dip BACK into the drawdown zone on some
    LATER, unrelated re-test. Filtering each candidate's own
    `entry_price` against the SAME drawdown zone below is what actually
    enforces "in drawdown" per candidate, not just per scan -- a real gap
    this session found via a live backtest (SCOB add-ons pricing in
    ABOVE a BUY parent's own entry, i.e. already in profit territory, not
    between entry and SL)."""
    if has_resolved(parent, m5_candles):
        return []
    if not is_in_drawdown_zone(parent, current_price):
        return []

    start_index: Optional[int] = next(
        (idx for idx, c in enumerate(m5_candles) if c.time > parent.emitted_at), None,
    )
    if start_index is None:
        return []

    candidates = detect_scobs(parent.direction, m5_candles, start_index=start_index)
    return [c for c in candidates if is_in_drawdown_zone(parent, c.entry_price)]
