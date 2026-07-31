"""The walk-forward backtest engine. Re-derives state with `derive_pair_state`
-- the exact same function the live analyzer uses -- at every closed 1H
candle, on data truncated to that moment. No separate/simplified strategy
logic lives here; this module is glue + trade-outcome simulation only.

M5 fetching is lazy: `run_backtest`'s `m5` argument accepts either a
plain, fully-materialized `Sequence[Candle]` (auto-wrapped in
`StaticM5Source`, e.g. in tests) or an object exposing
`get_range(date_from, date_to) -> List[Candle]` (`data_pipeline.LazyM5Cache`
in production). Whenever a signal goes active, `_resolve_main_trade`
fetches a small M5 window around that moment and grows it only if the
trade is still open at the window's edge -- so a multi-year backtest
never requests anywhere near the full M5 range in one call, which is
what trips MT5's history-depth/IPC limit for that timeframe (D1/H4/H1
never approach it, so they stay eagerly fetched upfront).

No-lookahead guarantee: the ENTIRE guarantee rests on always truncating
each timeframe's candle list to `candles[:index+1]` where `index` comes
from `last_closed_index_at_or_before(candles, as_of_time)` before it's
ever passed into `derive_pair_state` or any POI-detection function. There
is no other mechanism preventing lookahead -- every pure function in
`strategy/` will happily use whatever candles you hand it, future or not.
If you ever see a candle list passed in without going through this
truncation first, that's a lookahead bug.

Dedup/locking while walking forward: this reuses the exact same
`PairLedgerRecord`/`plan_dispatch` machinery the live scheduler uses,
just kept in memory instead of SQLite (a single backtest run never
restarts mid-way, so there's nothing to persist across process
restarts). This is what makes calling `derive_pair_state` on every H1
close cheap and correct rather than re-signaling the same structure
every cycle -- exactly mirroring how the live scheduler behaves.

Spread/slippage convention (a documented, configurable simplification --
see SpreadModel in models.py):
  - Entry fill: BUY -> entry_price + spread + slippage (worse/higher);
    SELL -> entry_price - spread - slippage (worse/lower). The full
    round-trip spread cost is charged once, at entry.
  - TP exit: fills at exactly tp_price -- a clean limit-style exit.
  - SL exit: BUY -> sl_price - slippage; SELL -> sl_price + slippage
    (stops can gap; TPs are not modeled as gapping).
  - R-multiples are computed against the STRATEGY's original
    entry/SL prices (before any cost adjustment) as the "1R" unit, so
    costs show up as realistic R-multiple erosion (e.g. a clean TP hit
    might realize 2.9R instead of an idealized 3.0R) rather than
    distorting what "1R" means run to run.
  - If a single candle's wick could plausibly hit BOTH SL and TP (a
    wide/gapping bar), SL is assumed to hit first -- the conservative,
    standard convention, to avoid overstating performance.

SCOB stacking risk cap: unlike the live analyzer (which always emits
every valid SCOB and leaves cap enforcement to the EA, since it has no
visibility into any real subscriber's risk %), the backtester assumes
one fixed hypothetical risk % globally and so CAN and DOES enforce the
cap itself here -- see `simulate_scob_addons`. This does not touch
`strategy/scob.py`'s emission logic at all, which still surfaces every
valid SCOB; the backtester simply stops *counting fills* for additional
SCOBs once simulated cumulative risk would exceed
`scob_stacking_risk_cap_pct`, recording them with
exit_reason="capped_excluded" for visibility in the trade log.
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from ..strategy.ledger import CycleRecord, PairLedgerRecord
from ..strategy.models import Candle, Direction, EmittedSignalInfo, H4Resolution, PairConfig, SignalDraft, TrackedCycle
from ..strategy.dispatch import plan_dispatch
from ..strategy.reset import is_new_reset, resolve_reset_at
from ..strategy.scob import derive_scob_signals
from ..strategy.state_deriver import build_locked_structure_ref, derive_pair_cycles
from ..strategy.time_utils import last_closed_index_at_or_before, last_index_at_or_before
from .models import BacktestResult, SimulatedTrade, SpreadModel

logger = logging.getLogger(__name__)

# How often (wall-clock, not candle count) run_backtest logs a progress
# heartbeat. Time-based rather than count-based: most H1 iterations are
# fast (pure in-memory state derivation), but any iteration where a
# signal goes active can trigger a real MT5 round-trip (lazy M5 fetch --
# see module docstring), so a fixed candle-count interval could still go
# quiet for a long stretch if several slow iterations land back to back.
# A single pair with thousands of H1 candles and hundreds of signals can
# otherwise run 20-30+ minutes with zero output, indistinguishable from
# a hang.
_PROGRESS_LOG_INTERVAL_SECONDS = 30.0

# Growing-window M5 fetch pacing (see module docstring): a signal's
# initial window is small (covers the ~24h pending-fill period plus a
# typical quick resolution in one MT5 call); if the trade is filled but
# still open at the window's edge, the window grows by this factor and
# is re-fetched/re-simulated, repeating until resolved or history_end.
_M5_LOOKBACK = timedelta(hours=6)
_M5_INITIAL_WINDOW = timedelta(days=3)
_M5_WINDOW_GROWTH_FACTOR = 5


def _entry_fill_price(direction: Direction, entry_price: float, spread: SpreadModel) -> float:
    if direction == Direction.BUY:
        return entry_price + spread.spread_price + spread.slippage_price
    return entry_price - spread.spread_price - spread.slippage_price


def _sl_exit_price(direction: Direction, sl_price: float, spread: SpreadModel) -> float:
    if direction == Direction.BUY:
        return sl_price - spread.slippage_price
    return sl_price + spread.slippage_price


def _r_multiple(direction: Direction, entry_price: float, sl_price: float, fill_price: float, exit_price: float) -> float:
    r_unit = abs(entry_price - sl_price)
    signed_pnl = (exit_price - fill_price) if direction == Direction.BUY else (fill_price - exit_price)
    return signed_pnl / r_unit


def _simulate_fill(
    direction: Direction, entry_price: float, expiry_time,
    m5_candles: Sequence[Candle], start_index: int, spread: SpreadModel,
) -> Tuple[Optional[int], Optional[float]]:
    """Walks m5_candles[start_index:] for the first wick-touch of
    entry_price (a pure limit order, per spec). Returns (fill_index,
    fill_price), or (None, None) if expiry_time is reached first."""
    for i in range(start_index, len(m5_candles)):
        c = m5_candles[i]
        if c.time > expiry_time:
            return None, None
        touched = c.low <= entry_price if direction == Direction.BUY else c.high >= entry_price
        if touched:
            return i, _entry_fill_price(direction, entry_price, spread)
    return None, None


def _simulate_resolution(
    direction: Direction, sl_price: float, tp_price: float,
    m5_candles: Sequence[Candle], start_index: int, spread: SpreadModel,
) -> Tuple[Optional[int], Optional[float], Optional[str]]:
    """Walks m5_candles[start_index:] (inclusive of the fill candle) for
    the first SL or TP touch. SL wins on an ambiguous same-candle hit
    (conservative convention). Returns (exit_index, exit_price,
    "sl"|"tp"), or (None, None, None) if the data runs out first (still
    open at the end of the available history)."""
    for i in range(start_index, len(m5_candles)):
        c = m5_candles[i]
        if direction == Direction.BUY:
            sl_hit = c.low <= sl_price
            tp_hit = c.high >= tp_price
        else:
            sl_hit = c.high >= sl_price
            tp_hit = c.low <= tp_price
        if sl_hit:
            return i, _sl_exit_price(direction, sl_price, spread), "sl"
        if tp_hit:
            return i, tp_price, "tp"
    return None, None, None


def simulate_main_trade(
    draft: SignalDraft, m5_candles: Sequence[Candle], search_start_index: int, spread: SpreadModel,
) -> SimulatedTrade:
    """Simulates one signal's full lifecycle: pending -> fill -> SL/TP,
    or pending -> expired unfilled."""
    trade = SimulatedTrade(
        pair_symbol=draft.pair_symbol, entry_type=draft.entry_type, direction=draft.direction,
        entry_price=draft.entry_price, sl_price=draft.sl_price, tp_price=draft.tp_price,
        signal_time=m5_candles[search_start_index].time if search_start_index < len(m5_candles) else draft.expiry_time,
        expiry_time=draft.expiry_time, reasoning=draft.reasoning, config_label="default",
    )

    fill_index, fill_price = _simulate_fill(
        draft.direction, draft.entry_price, draft.expiry_time, m5_candles, search_start_index, spread,
    )
    if fill_index is None:
        trade.exit_reason = "expired_unfilled"
        return trade

    trade.filled_at = m5_candles[fill_index].time
    trade.fill_price = fill_price

    exit_index, exit_price, exit_reason = _simulate_resolution(
        draft.direction, draft.sl_price, draft.tp_price, m5_candles, fill_index, spread,
    )
    if exit_index is None:
        return trade  # still open at the end of available data

    trade.exit_time = m5_candles[exit_index].time
    trade.exit_price = exit_price
    trade.exit_reason = exit_reason
    trade.r_multiple = _r_multiple(draft.direction, draft.entry_price, draft.sl_price, fill_price, exit_price)
    return trade


def simulate_scob_addons(
    parent_signal: EmittedSignalInfo,
    parent_trade: SimulatedTrade,
    m5_candles: Sequence[Candle],
    spread: SpreadModel,
    risk_pct: float,
    scob_stacking_risk_cap_pct: float,
) -> List[SimulatedTrade]:
    """Re-scans for SCOBs at every M5 candle from the parent's fill
    onward (mirroring the live scheduler's incremental re-scan + dedup
    pattern), simulating each one's own fill against the parent's SL/TP.
    Stops COUNTING further fills once cumulative simulated risk would
    exceed the cap -- see module docstring.

    `scob_stacking_risk_cap_pct` arrives from config as a whole-number
    percentage (e.g. "3" meaning 3%) -- the same 0-100 convention as the
    EA's own max_total_risk_pct -- while `risk_pct` here is a fraction
    (e.g. 0.01 meaning 1%, per --risk-pct's own convention). They have to
    be normalized to the same scale before comparing, or the cap is
    effectively ~100x too permissive."""
    if parent_trade.filled_at is None:
        return []

    # Position lookups within already-fixed M5 tick data, not a
    # strategy-data-visibility gate -- see time_utils.last_index_at_or_before
    # vs. last_closed_index_at_or_before's own docstrings for why these
    # two helpers are not interchangeable.
    start_index = last_index_at_or_before(m5_candles, parent_trade.filled_at)
    if start_index is None:
        return []

    resolved_index = (
        last_index_at_or_before(m5_candles, parent_trade.exit_time)
        if parent_trade.exit_time is not None else len(m5_candles) - 1
    )

    cap_fraction = scob_stacking_risk_cap_pct / 100

    addons: List[SimulatedTrade] = []
    seen_sweep_times = set()
    cumulative_risk_pct = risk_pct  # the parent's own 1R already committed

    for i in range(start_index, resolved_index + 1):
        current_price = m5_candles[i].close
        found = derive_scob_signals(parent_signal, m5_candles[: i + 1], current_price)
        for scob in found:
            sweep_time = m5_candles[scob.sweep_candle_index].time
            if sweep_time in seen_sweep_times:
                continue
            seen_sweep_times.add(sweep_time)

            would_be_total = cumulative_risk_pct + risk_pct
            if would_be_total > cap_fraction:
                addons.append(SimulatedTrade(
                    pair_symbol=parent_trade.pair_symbol, entry_type="SCOB_addon", direction=scob.direction,
                    entry_price=scob.entry_price, sl_price=parent_signal.sl_price, tp_price=parent_signal.tp_price,
                    signal_time=sweep_time, expiry_time=parent_trade.expiry_time, exit_reason="capped_excluded",
                ))
                continue
            cumulative_risk_pct = would_be_total

            draft = SignalDraft(
                pair_id=0, pair_symbol=parent_trade.pair_symbol, direction=scob.direction,
                entry_price=scob.entry_price, sl_price=parent_signal.sl_price, tp_price=parent_signal.tp_price,
                entry_type="SCOB_addon", expiry_time=parent_trade.expiry_time,
                reasoning=parent_trade.reasoning,
            )
            addon_trade = simulate_main_trade(draft, m5_candles, scob.confirmation_candle_index, spread)
            addons.append(addon_trade)

    return addons


class StaticM5Source:
    """Adapts a plain, fully-materialized M5 candle list to the same
    `get_range(date_from, date_to)` interface `data_pipeline.LazyM5Cache`
    exposes, so `run_backtest` can accept either. Used to auto-wrap a
    plain `Sequence[Candle]` (tests, or any caller that already has the
    whole M5 series in memory) -- not part of the lazy-fetch path
    itself."""

    def __init__(self, candles: Sequence[Candle]):
        self._candles = candles

    def get_range(self, date_from: datetime, date_to: datetime) -> List[Candle]:
        return [c for c in self._candles if date_from <= c.time <= date_to]


def _as_m5_source(m5: Sequence[Candle]) -> Tuple[object, Optional[datetime]]:
    """Passes through anything already exposing `get_range` (i.e.
    `LazyM5Cache`); wraps a plain list in `StaticM5Source` and infers a
    `history_end` from its last candle (only used when the caller didn't
    pass `history_end` explicitly -- production callers always do)."""
    if hasattr(m5, "get_range"):
        return m5, None
    candles = list(m5)
    return StaticM5Source(candles), (candles[-1].time if candles else None)


def _resolve_main_trade(
    draft: SignalDraft, m5_source, as_of_time: datetime, history_end: datetime, spread: SpreadModel,
) -> Optional[Tuple[SimulatedTrade, Sequence[Candle]]]:
    """Fetches M5 in a small window around `as_of_time` and simulates the
    signal's lifecycle; if the trade filled but isn't resolved yet
    (still open at the window's edge) and more history remains before
    `history_end`, grows the window and re-simulates from the same start
    index, repeating until resolved or `history_end` is reached. Preserves
    the exact fill/SL/TP/expiry semantics of a single pass over the full
    M5 series -- only how much of it gets fetched, and when, changes.
    Returns None if there's no M5
    data at or before `as_of_time` yet (mirrors the old
    "m5_start_index is None -> skip this signal" behavior)."""
    window_start = as_of_time - _M5_LOOKBACK
    window_span = _M5_INITIAL_WINDOW
    while True:
        window_end = min(as_of_time + window_span, history_end)
        window = m5_source.get_range(window_start, window_end)
        # Position lookup, not a strategy-data-visibility gate -- see
        # last_index_at_or_before's own docstring.
        start_index = last_index_at_or_before(window, as_of_time)
        if start_index is None:
            return None
        trade = simulate_main_trade(draft, window, start_index + 1, spread)
        if trade.exit_reason is not None or window_end >= history_end:
            return trade, window
        window_span *= _M5_WINDOW_GROWTH_FACTOR


def _pair_stopped_out_asof(stopped_out_at: Optional[datetime], as_of_time: datetime) -> bool:
    """True only if an earlier cycle's own SL exit genuinely happened (in
    M5/real time) at or before `as_of_time` -- never merely because it
    was *discovered* (resolved synchronously) at an earlier point in the
    H1 walk. See run_backtest's own docstring for why this is the fix
    for cross-cycle temporal leakage."""
    return stopped_out_at is not None and stopped_out_at <= as_of_time


def run_backtest(
    pair_config: PairConfig,
    d1_candles: Sequence[Candle],
    h4_candles: Sequence[Candle],
    h1_candles: Sequence[Candle],
    m5: Sequence[Candle],
    spread: SpreadModel,
    config_label: str = "default",
    risk_pct: float = 0.01,
    history_end: Optional[datetime] = None,
) -> BacktestResult:
    """The outer walk-forward loop: iterates h1_candles chronologically
    (the finest timeframe the Daily->4H->1H cascade itself resolves on),
    re-deriving state fresh at every closed H1 candle from data truncated
    to that moment. Step 4: multiple cycles (one Stage 2->3 pipeline per
    active 4H structure -- see state_deriver.derive_pair_cycles) can be
    live for a pair at once; each one's own genuinely new signal (per the
    same ledger-diff dedup the live scheduler uses) is simulated
    independently against M5 data, including its own SCOB add-ons.

    Cross-cycle stop-out cancellation is timestamp-gated, not merely
    order-of-discovery-gated: each cycle's FULL trade lifecycle (fill or
    expire, then SL/TP/still-open) is still resolved synchronously the
    moment its own signal is created -- that part is fine as-is, since a
    trade's own SL/TP/fill outcome only ever depends on ITS OWN future M5
    data, never another cycle's. What changed is how that resolved
    outcome gates OTHER cycles: `_pair_stopped_out_asof` compares the
    REAL exit timestamp of the earliest-known stop-out against each
    later signal-creation decision's own `as_of_time`, so a stop-out only
    ever suppresses a cycle whose own signal is created at or after that
    stop-out's true (M5-time) moment -- never one created earlier just
    because it happened to be *discovered* later while walking H1
    candles forward. This also means two cycles whose own signals are
    created on the exact same H1 close can never suppress each other
    (neither's real exit time can ever be <= the other's own creation
    instant), which the old immediate-sticky-flag version got wrong.

    `m5` accepts a plain candle list or a lazy source (see module
    docstring); `history_end` caps how far the lazy window-growth loop
    will fetch, defaulting to the plain list's last candle time when one
    is given (test/static-list backward compatibility) or to the last H1
    candle's time otherwise."""
    trades: List[SimulatedTrade] = []
    record = PairLedgerRecord()
    stopped_out_at: Optional[datetime] = None

    m5_source, inferred_history_end = _as_m5_source(m5)
    effective_history_end = history_end or inferred_history_end or (h1_candles[-1].time if h1_candles else None)

    total_h1 = len(h1_candles)
    run_started_at = time.monotonic()
    last_progress_log_at = run_started_at
    # config_label distinguishes repeat runs of the same symbol during a
    # --sweep/--entry-preference-comparison (run_backtest is called once
    # per grid value) -- without it those runs' progress lines would look
    # identical to each other.
    run_label = pair_config.symbol if config_label == "default" else f"{pair_config.symbol} [{config_label}]"
    logger.info("%s: starting walk-forward backtest over %d H1 candles", run_label, total_h1)

    for h1_index in range(total_h1):
        now = time.monotonic()
        if now - last_progress_log_at >= _PROGRESS_LOG_INTERVAL_SECONDS:
            logger.info(
                "%s: processed %d/%d H1 candles (%.0f%%), %d trade(s) so far, %.0fs elapsed",
                run_label, h1_index, total_h1,
                100 * h1_index / total_h1 if total_h1 else 100.0,
                len(trades), now - run_started_at,
            )
            last_progress_log_at = now

        as_of_time = h1_candles[h1_index].time
        # h1_candles[h1_index] is included FULLY (open through close) in
        # h1_slice below -- state derivation is correctly told "this H1
        # candle has already closed." The M5 fill-check window must
        # respect that same fact: a signal produced from data that only
        # exists once this H1 candle closes cannot be filled using M5
        # sub-candles from EARLIER in that same candle's own span, before
        # its close is real. `as_of_time` (this candle's OPEN) is fine for
        # the D1/H4/H1 truncation below (verified: last_closed_index_at_or_before
        # resolves identically either way at every boundary checked, since
        # coarser closes essentially never land inside a single H1 span)
        # -- it is NOT fine as the M5 fill-check bound, so that gets its
        # own, later value.
        m5_as_of_time = as_of_time + timedelta(hours=1)
        d1_index = last_closed_index_at_or_before(d1_candles, as_of_time)
        h4_index = last_closed_index_at_or_before(h4_candles, as_of_time)
        if d1_index is None or h4_index is None:
            continue

        d1_slice = d1_candles[: d1_index + 1]
        h4_slice = h4_candles[: h4_index + 1]
        h1_slice = h1_candles[: h1_index + 1]

        reset_at = resolve_reset_at(d1_slice)
        if reset_at is None:
            continue

        if is_new_reset(record.reset_at, reset_at):
            record = PairLedgerRecord(reset_at=reset_at)
            stopped_out_at = None

        tracked_cycles = [
            TrackedCycle(
                key_level_type=c.key_level_type, key_level_formed_at=c.key_level_formed_at,
                last_signal=c.last_signal if c.last_signal is not None and c.last_signal.reset_at == reset_at else None,
            )
            for c in record.cycles
        ]

        multi_state = derive_pair_cycles(
            symbol=pair_config.symbol, as_of_time=as_of_time,
            d1_candles=d1_slice, h4_candles=h4_slice, h1_candles=h1_slice,
            config=pair_config, reset_at=reset_at,
            tracked_cycles=tracked_cycles, pair_stopped_out=_pair_stopped_out_asof(stopped_out_at, as_of_time),
            already_day_killed=record.day_killed,
        )
        if multi_state.day_killed is not None:
            record = replace(record, day_killed=True)

        # Looked up at dispatch time below to capture EXACTLY which H4
        # structure a just-sent signal came from (see
        # EmittedSignalInfo.locked_structure's own docstring) -- keyed
        # the same way tracked cycles/cycle plans already are.
        resolutions_by_identity: Dict[Tuple, H4Resolution] = {
            (c.key_level_type, c.key_level_formed_at): c.state.h4_resolution
            for c in multi_state.cycles
            if isinstance(c.state.h4_resolution, H4Resolution)
        }

        plan = plan_dispatch(multi_state, record)
        record = plan.updated_record

        updated_cycles: Dict[Tuple, CycleRecord] = {
            (c.key_level_type, c.key_level_formed_at): c for c in record.cycles
        }
        for cycle_plan in plan.cycles:
            identity = (cycle_plan.key_level_type, cycle_plan.key_level_formed_at)
            cycle_record = cycle_plan.updated_cycle_record

            if cycle_plan.signal_to_send is not None and not _pair_stopped_out_asof(stopped_out_at, as_of_time):
                draft = cycle_plan.signal_to_send
                resolved = _resolve_main_trade(draft, m5_source, m5_as_of_time, effective_history_end, spread)
                if resolved is not None:
                    main_trade, m5_window = resolved
                    main_trade.config_label = config_label
                    trades.append(main_trade)
                    main_trade_index = len(trades) - 1

                    resolution = resolutions_by_identity.get(identity)
                    emitted = EmittedSignalInfo(
                        entry_type=draft.entry_type, direction=draft.direction, entry_price=draft.entry_price,
                        sl_price=draft.sl_price, tp_price=draft.tp_price,
                        emitted_at=main_trade.filled_at or as_of_time, reset_at=reset_at,
                        # The exact H4 structure this signal actually
                        # came from -- see EmittedSignalInfo.locked_structure's
                        # own docstring for why resolve_h4_validation's
                        # freeze needs this, not a re-derivable timestamp.
                        # Always present in practice: `draft` can only
                        # exist if `derive_pair_state` reached SIGNAL_SENT,
                        # which requires an H4Resolution for this same
                        # identity to have been derived first.
                        locked_structure=build_locked_structure_ref(resolution) if resolution is not None else None,
                        # THIS call's own as_of_time -- the moment the
                        # signal was actually decided, regardless of
                        # whether/when the resulting pending order goes
                        # on to fill. Kept for reporting; no longer used
                        # for the freeze itself (see locked_structure).
                        derived_at=as_of_time,
                    )
                    cycle_record = replace(cycle_record, last_signal=emitted)

                    if main_trade.exit_reason == "sl" and main_trade.exit_time is not None:
                        if stopped_out_at is None or main_trade.exit_time < stopped_out_at:
                            stopped_out_at = main_trade.exit_time

                    if main_trade.filled_at is not None:
                        addon_trades = simulate_scob_addons(
                            emitted, main_trade, m5_window, spread, risk_pct, pair_config.scob_stacking_risk_cap_pct,
                        )
                        for addon in addon_trades:
                            addon.config_label = config_label
                            addon.parent_trade_index = main_trade_index
                        trades.extend(addon_trades)

            updated_cycles[identity] = cycle_record

        record = replace(record, cycles=list(updated_cycles.values()))

    logger.info(
        "%s: finished walk-forward backtest over %d H1 candles, %d trade(s) total, %.0fs elapsed",
        run_label, total_h1, len(trades), time.monotonic() - run_started_at,
    )
    return BacktestResult(pair_symbol=pair_config.symbol, config_label=config_label, trades=trades)
