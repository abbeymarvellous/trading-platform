"""Main loop: fetch config, iterate this process's assigned pairs, derive
state, diff against the ledger, dispatch notifications/signals/SCOB
add-ons, sleep, repeat.

UNVERIFIED: this is the one module that ties every tested pure function
(derive_pair_cycles, plan_dispatch, derive_scob_signals, reset resolution,
the ledger) together with live I/O (MT5 candle fetches, HTTP calls). Each
piece it calls is unit-tested in isolation; the imperative sequencing
here -- error handling per pair, ledger read/write ordering, SCOB dedup
bookkeeping -- has not been run end-to-end against a real terminal or
backend. Review the per-pair flow in `process_pair`/`process_scobs`
carefully and test against your real setup before trusting it in
production. In particular:

  - The weekend-close handling here is a simplification: it treats "the
    market is reported closed right now" as *the* weekend-close boundary,
    rather than predicting when it will close in advance. Since a signal
    emitted mid-week needs its expiry_time computed before the actual
    closure happens, this under-shoots slightly (a closed-market check
    can only ever confirm a closure already in progress). Good enough to
    avoid ever holding a stale weekend order open, but not a precise
    "closes at 22:00 Friday" prediction -- the spec's own suggested
    detection method (trade_mode / tick gaps) has this same limitation.
  - Every per-pair and per-event/signal POST is wrapped so one failure
    doesn't take down the whole cycle -- confirm the logging here is
    actually reaching wherever you monitor this process before relying
    on "it'll just log and retry next cycle" as your safety net.
  - `process_scobs` is now the sole enforcer of `scob_stacking_risk_cap_pct`
    (the EA dropped SCOB-specific cap enforcement; its only client-side
    backstop is the account-wide `max_total_risk_pct` check). Enforcement
    is necessarily approximate -- see `ASSUMED_SCOB_RISK_PCT` -- since the
    analyzer has no visibility into any real subscriber's actual risk %.
  - Step 4's "stop-out cancels every other pending order for the pair"
    is BEST-EFFORT here, not a true cancellation: the backend has no
    endpoint for the analyzer to cancel a pending signal once it's been
    delivered to a subscriber's EA (checked directly against
    `backend_client.py` and the Laravel routes -- only `expiry_time` and
    one-time-per-subscriber delivery gate what the EA ever sees; there's
    no cancellable status anywhere). Once `pair_stopped_out` is set, this
    process simply stops sending any FURTHER signal for that pair for the
    rest of the reset window -- an already-delivered pending order can
    still fill on the EA side regardless. A real "cancel this order"
    command, delivered the same way the existing TP-update mechanism
    already piggybacks onto the `/ea/pending-signals` poll (with the EA
    calling OrderDelete on receipt), would close this gap -- backend + EA
    work, out of scope here.
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import datetime
from typing import Dict, Optional, Sequence

from .backend_client import BackendClient
from .config import PlatformConfig, resolve_platform_config
from .data.candle_construction import construct_d1_series, construct_h4_series
from .data.mt5_client import Mt5Client
from .strategy.entry import has_stopped_out
from .strategy.ledger import CycleRecord, Ledger, PairLedgerRecord
from .strategy.models import Candle, EmittedSignalInfo, H4Resolution, PairConfig, ReasoningTrail, SignalDraft, Timeframe, TrackedCycle
from .strategy.reset import compute_expiry_time, is_new_reset, resolve_reset_at
from .strategy.scob import ScobSignal, derive_scob_signals
from .strategy.state_deriver import build_locked_structure_ref, derive_pair_cycles
from .strategy.dispatch import plan_dispatch

logger = logging.getLogger(__name__)

DEFAULT_CANDLE_COUNTS: Dict[Timeframe, int] = {
    # D1/H4 are no longer fetched natively -- see candle_construction's
    # own module docstring for why (MT5's native D1/H4 bars are a
    # different, phase-shifted partition of the tick stream than the
    # TradingView grid the strategy was actually built against). Both are
    # now derived from H1, so H1's own count has to cover BOTH their
    # lookback needs, not just its own:
    #   - Daily needs poi_lookback_candles (default 50) D1 candles, plus
    #     13 more for ATR(14) warmup at the lookback boundary -- the
    #     previous native D1 fetch count (100) already comfortably covers
    #     this (100 >= 50+13), so 100 D1 candles is the real target, not
    #     just the bare minimum. 100 D1 candles = 100*24 = 2400 H1 bars.
    #   - H4 has no equivalent lookback constant of its own (Rule A/B/C's
    #     candidate search is bounded by daily_rejection_h4_index, not a
    #     configured H4 lookback) -- matching the previous native H4
    #     fetch depth (500 candles) preserves the same anchor-search range
    #     as before. 500 H4 candles = 500*4 = 2000 H1 bars.
    #   - D1's requirement (2400) dominates H4's (2000). Adding margin for
    #     the grid-snap's own edge loss at the oldest boundary (up to one
    #     full D1 period, 24h): 2400 + 24 = 2424, rounded up to 2500 for
    #     clean margin.
    Timeframe.H1: 2500,
    Timeframe.M5: 300,
}

# Standard hypothetical per-trade risk %, used ONLY for SCOB stacking-cap
# math -- the analyzer has no visibility into any real subscriber's
# actual risk %, so this is a documented approximation (matching the
# backtester's own default assumption, run_backtest.py's --risk-pct).
# The EA no longer enforces scob_stacking_risk_cap_pct itself (its only
# client-side backstop now is the account-wide max_total_risk_pct check),
# so this is what actually stops further SCOB add-ons from being sent
# for a parent once assumed cumulative risk would exceed the pair's
# resolved cap -- see process_scobs.
ASSUMED_SCOB_RISK_PCT = 0.01


def run_forever(
    backend: BackendClient,
    mt5_client: Mt5Client,
    ledger: Ledger,
    broker_source: str,  # "deriv" | "forex_com"
    cycle_interval_seconds: float = 60.0,
    config_refresh_interval_seconds: float = 300.0,
    candle_counts: Optional[Dict[Timeframe, int]] = None,
) -> None:
    """Runs forever. Never raises -- every failure mode (config fetch,
    MT5 connection, a single pair's processing, a single POST) is caught
    and logged so the process keeps retrying next cycle rather than
    dying, per the spec's non-functional requirement."""
    counts = candle_counts or DEFAULT_CANDLE_COUNTS
    cached_config: Optional[PlatformConfig] = None
    last_config_fetch = 0.0

    while True:
        now = time.monotonic()

        if cached_config is None or (now - last_config_fetch) >= config_refresh_interval_seconds:
            try:
                cached_config = resolve_platform_config(backend.fetch_config())
                last_config_fetch = now
            except Exception:
                logger.exception("Failed to refresh config from backend")
                if cached_config is None:
                    time.sleep(cycle_interval_seconds)
                    continue

        try:
            backend.post_health_check(broker_source, datetime.utcnow())
        except Exception:
            logger.exception("Health-check POST failed")

        if not cached_config.is_analyzer_enabled(broker_source):
            logger.info("%s analyzer disabled via admin toggle; skipping this cycle", broker_source)
            time.sleep(cycle_interval_seconds)
            continue

        if not mt5_client.ensure_connected():
            logger.warning("MT5 terminal not reachable; will retry next cycle")
            time.sleep(cycle_interval_seconds)
            continue

        for pair_config in cached_config.pairs_for(broker_source):
            try:
                process_pair(pair_config, mt5_client, backend, ledger, counts)
            except Exception:
                logger.exception("Error processing pair %s", pair_config.symbol)

        time.sleep(cycle_interval_seconds)


def process_pair(
    pair_config: PairConfig,
    mt5_client: Mt5Client,
    backend: BackendClient,
    ledger: Ledger,
    candle_counts: Dict[Timeframe, int],
) -> None:
    record = ledger.get(pair_config.symbol)

    # Only H1 is fetched natively -- D1/H4 are derived from it on
    # TradingView's own grid, not MT5's native (differently phase-shifted)
    # D1/H4 bars. See candle_construction's own module docstring, and
    # DEFAULT_CANDLE_COUNTS' comment above for why H1's count has to cover
    # both D1's and H4's lookback needs now, not just its own.
    h1 = mt5_client.fetch_candles(pair_config.symbol, Timeframe.H1, candle_counts[Timeframe.H1])
    d1 = construct_d1_series(h1, pair_config.broker_source)
    h4 = construct_h4_series(h1, pair_config.broker_source)
    # Fetched once here and reused for BOTH the pair-level stop-out check
    # below and process_scobs -- not just for SCOB detection's own sake.
    # has_stopped_out's boundary check (`c.time <= signal.emitted_at`)
    # permanently skips whichever single candle straddles the emission
    # moment -- with H1 candles that's a real, up-to-59-minute blind spot
    # (a genuine SL touch during the post-emission portion of that
    # candle's span could go undetected forever, since no later candle
    # ever re-covers that same span). M5 shrinks the same structural gap
    # to at most ~4 minutes -- the best available without sub-candle tick
    # data. See has_stopped_out's own docstring.
    m5 = mt5_client.fetch_candles(pair_config.symbol, Timeframe.M5, candle_counts[Timeframe.M5])

    next_weekend_close_at = None
    if pair_config.broker_source == "forex_com":
        closed = mt5_client.is_market_closed(pair_config.symbol)
        if closed:
            next_weekend_close_at = datetime.utcnow()

    reset_at = resolve_reset_at(d1, forced_reset_at=next_weekend_close_at)
    if reset_at is None:
        logger.warning("No reset boundary derivable for %s (no D1 candles?)", pair_config.symbol)
        return

    if is_new_reset(record.reset_at, reset_at):
        ledger.clear(pair_config.symbol, reset_at)
        record = ledger.get(pair_config.symbol)

    tracked_cycles = [
        TrackedCycle(key_level_type=c.key_level_type, key_level_formed_at=c.key_level_formed_at, last_signal=c.last_signal)
        for c in record.cycles
    ]

    multi_state = derive_pair_cycles(
        symbol=pair_config.symbol, as_of_time=datetime.utcnow(),
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=pair_config, reset_at=reset_at,
        tracked_cycles=tracked_cycles, pair_stopped_out=record.pair_stopped_out,
        already_day_killed=record.day_killed,
        next_weekend_close_at=next_weekend_close_at,
    )
    if multi_state.day_killed is not None:
        record = replace(record, day_killed=True)

    # Looked up at dispatch time below to capture EXACTLY which H4
    # structure a just-sent signal came from (see
    # EmittedSignalInfo.locked_structure's own docstring).
    resolutions_by_identity = {
        (c.key_level_type, c.key_level_formed_at): c.state.h4_resolution
        for c in multi_state.cycles
        if isinstance(c.state.h4_resolution, H4Resolution)
    }

    plan = plan_dispatch(multi_state, record)
    record = plan.updated_record

    if plan.daily_setup_event:
        try:
            backend.post_pair_event(pair_config.id, "daily_setup_sighted")
        except Exception:
            logger.exception("Failed to POST daily_setup_sighted event for %s", pair_config.symbol)

    updated_cycles = {(c.key_level_type, c.key_level_formed_at): c for c in record.cycles}

    for cycle_plan in plan.cycles:
        identity = (cycle_plan.key_level_type, cycle_plan.key_level_formed_at)
        cycle_record = cycle_plan.updated_cycle_record

        for event_type in cycle_plan.events_to_fire:
            try:
                backend.post_pair_event(pair_config.id, event_type)
            except Exception:
                logger.exception(
                    "Failed to POST %s event for %s (cycle formed %s)",
                    event_type, pair_config.symbol, cycle_plan.key_level_formed_at,
                )

        if cycle_plan.signal_to_send is not None:
            try:
                created = backend.post_signal(cycle_plan.signal_to_send)
                dispatched_at = datetime.utcnow()
                resolution = resolutions_by_identity.get(identity)
                emitted = EmittedSignalInfo(
                    entry_type=cycle_plan.signal_to_send.entry_type,
                    direction=cycle_plan.signal_to_send.direction,
                    entry_price=cycle_plan.signal_to_send.entry_price,
                    sl_price=cycle_plan.signal_to_send.sl_price,
                    tp_price=cycle_plan.signal_to_send.tp_price,
                    emitted_at=dispatched_at,
                    reset_at=reset_at,
                    # The exact H4 structure this signal actually came
                    # from -- see EmittedSignalInfo.locked_structure's
                    # own docstring.
                    locked_structure=build_locked_structure_ref(resolution) if resolution is not None else None,
                    # Live dispatch has no separate fill-delay concept --
                    # the signal is derived and posted in the same breath,
                    # so derived_at and emitted_at are the same instant
                    # here (unlike the backtester's simulated fill delay).
                    # Kept for reporting; no longer used for the freeze
                    # itself (see locked_structure).
                    derived_at=dispatched_at,
                    signal_id=created["id"],
                )
                cycle_record = replace(cycle_record, last_signal=emitted)
            except Exception:
                logger.exception(
                    "Failed to POST signal for %s (cycle formed %s)",
                    pair_config.symbol, cycle_plan.key_level_formed_at,
                )

        updated_cycles[identity] = cycle_record

    record = replace(record, cycles=list(updated_cycles.values()))
    ledger.save(pair_config.symbol, record)

    # Best-effort stop-out cross-cancellation (see this module's own
    # docstring for why it can only ever be "stop sending anything more
    # for this pair," never a true cancellation of an already-delivered
    # order): if ANY cycle's own filled signal has now hit its SL, mark
    # the whole pair stopped out before any SCOB processing below.
    if not record.pair_stopped_out:
        for cycle_record in record.cycles:
            if cycle_record.last_signal is not None and cycle_record.last_signal.reset_at == reset_at:
                if has_stopped_out(cycle_record.last_signal, m5):
                    record = replace(record, pair_stopped_out=True)
                    ledger.save(pair_config.symbol, record)
                    break

    if record.pair_stopped_out:
        return

    for cycle_record in record.cycles:
        if cycle_record.last_signal is not None and cycle_record.last_signal.reset_at == reset_at:
            try:
                process_scobs(pair_config, backend, ledger, record, cycle_record, m5)
            except Exception:
                logger.exception(
                    "Error processing SCOBs for %s (cycle formed %s)",
                    pair_config.symbol, cycle_record.key_level_formed_at,
                )


def process_scobs(
    pair_config: PairConfig,
    backend: BackendClient,
    ledger: Ledger,
    record: PairLedgerRecord,
    cycle_record: CycleRecord,
    m5_candles: Sequence[Candle],
) -> None:
    # m5_candles is fetched once by the caller (process_pair) and reused
    # here for both this parent-level stop-out check and SCOB detection
    # itself -- see process_pair's own comment on why M5, not H1.
    parent = cycle_record.last_signal
    if parent is None or has_stopped_out(parent, m5_candles):
        return

    if not m5_candles:
        return
    current_price = m5_candles[-1].close

    scobs = derive_scob_signals(parent, m5_candles, current_price)
    new_scobs = [s for s in scobs if _sweep_time(m5_candles, s) not in cycle_record.emitted_scob_times]

    # scob_stacking_risk_cap_pct arrives from config as a whole-number
    # percentage (e.g. "3" meaning 3%) -- the same 0-100 convention as
    # the EA's own max_total_risk_pct -- while ASSUMED_SCOB_RISK_PCT is a
    # fraction (0.01 = 1%). Normalize before comparing, or the cap ends
    # up ~100x too permissive.
    cap_fraction = pair_config.scob_stacking_risk_cap_pct / 100

    emitted_times = set(cycle_record.emitted_scob_times)
    scob_addon_count = parent.scob_addon_count
    scob_risk_used_pct = parent.scob_risk_used_pct
    for scob in new_scobs:
        # Parent's own committed risk + add-on risk already used + this
        # candidate -- stop entirely once that would exceed the pair's
        # resolved cap (per-pair override else global default, already
        # applied in pair_config). Every candidate carries the same
        # assumed risk, so once one is rejected, every later one in this
        # cycle would be too -- `break`, not `continue`.
        would_be_total = ASSUMED_SCOB_RISK_PCT + scob_risk_used_pct + ASSUMED_SCOB_RISK_PCT
        if would_be_total > cap_fraction:
            break

        draft = SignalDraft(
            pair_id=pair_config.id, pair_symbol=pair_config.symbol, direction=scob.direction,
            entry_price=scob.entry_price, sl_price=parent.sl_price, tp_price=parent.tp_price,
            entry_type="SCOB_addon", parent_signal_id=parent.signal_id,
            expiry_time=compute_expiry_time(record.reset_at, pair_config.broker_source),
            reasoning=ReasoningTrail(entry_model_used="SCOB_addon"),
        )
        try:
            backend.post_signal(draft)
            emitted_times.add(_sweep_time(m5_candles, scob))
            scob_addon_count += 1
            scob_risk_used_pct += ASSUMED_SCOB_RISK_PCT
        except Exception:
            logger.exception("Failed to POST SCOB add-on for %s", pair_config.symbol)

    if emitted_times != set(cycle_record.emitted_scob_times) or scob_addon_count != parent.scob_addon_count:
        updated_parent = replace(parent, scob_addon_count=scob_addon_count, scob_risk_used_pct=scob_risk_used_pct)
        updated_cycle = replace(cycle_record, last_signal=updated_parent, emitted_scob_times=frozenset(emitted_times))
        # Re-read fresh before merging: another cycle's own SCOB pass
        # earlier in this same process_pair call may have already saved
        # its own update, and this must not clobber that.
        fresh = ledger.get(pair_config.symbol)
        identity = (cycle_record.key_level_type, cycle_record.key_level_formed_at)
        merged_cycles = [
            updated_cycle if (c.key_level_type, c.key_level_formed_at) == identity else c
            for c in fresh.cycles
        ]
        ledger.save(pair_config.symbol, replace(fresh, cycles=merged_cycles))


def _sweep_time(m5_candles: Sequence[Candle], scob: ScobSignal) -> datetime:
    return m5_candles[scob.sweep_candle_index].time
