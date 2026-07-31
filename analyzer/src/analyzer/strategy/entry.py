"""Step 3: the 1H entry. Pure functions, same philosophy as
`state_deriver.py` -- given candle history plus the resolved 4H context,
derive whichever entry (if any) is currently valid.

QMR vs SBR/RBS are two INDEPENDENT 1H searches, not two branches of one
search: `_try_qmr_entry` looks for a counter-trend "left shoulder"
structure (the OPPOSITE type from the main cascade), which only becomes
a trade once it breaks and then gets invalidated -- flipping back to the
day's actual bias. `_plain_rbs_sbr_entry` is the main cascade's own
bias-matching structure, unchanged regardless of QMR. `derive_h1_entry`
tries QMR first when preferred, falling back to the plain search when no
QMR pattern is present (see its own docstring for the exact priority).
`direction` on the result always equals `daily_bias_direction`, for
every entry type -- see `EntryPlan.direction`.

QMR's timing window: `h4_rejection_h1_index` (computed by the caller via
`state_deriver._find_reversal_h1_index`) is the 1H index of the candle
immediately AFTER whichever finer-grained sub-candle actually touched the
4H rejection's own extreme price -- NOT the confirming 4H candle's own
start time, and not its close either. The extreme can be reached
mid-candle, well before that same 4H candle finishes forming, so a QMR
invalidation may complete before the 4H rejection candle itself has
fully closed -- only "at or after price reversed from the extreme"
matters, never "after the whole candle closed." Because the caller's
index already IS that post-reversal point, `_try_qmr_entry` uses it as
an AT-OR-AFTER bound directly, with no further "+1". The counter-trend
anchor's invalidation must land at or after that point (spec's Case A/B
both collapse to this single bound -- Case B, where the anchor forms
after the reversal, satisfies it automatically since its own formation,
let alone its invalidation, is already later) and at or before this
cycle's own bias-matching 1H breakout (`_find_plain_h1_structure`) -- the
only thing actually gated on that breakout is order SUBMISSION, but that
means the invalidation pattern itself has to have already completed by
then, or there's nothing valid left to submit.

The zone-width-too-wide rule is handled here too; SCOB stacking and
reset-driven expiry are separate follow-up modules.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .indicators import atr_series
from .models import (
    BreakEvent,
    Candle,
    Direction,
    EmittedSignalInfo,
    POI,
    POITolerance,
    Timeframe,
)
from .poi_detection import (
    detect_break,
    detect_invalidation,
    detect_ocls,
    detect_resistance_key_levels,
    detect_support_key_levels,
    flip_poi_after_break,
)


@dataclass
class EntryPlan:
    entry_type: str  # "QMR" | "SBR" | "RBS" (backend entry_type enum)
    direction: Direction  # ALWAYS == daily_bias_direction, for every entry_type -- RBS/SBR directly (it's anchored to the bias-matching structure), QMR by construction (its counter-trend anchor's invalidation flips back to the bias -- see _try_qmr_entry).
    entry_price: float
    sl_price: float
    tp_price: float  # floor target, RR 1:3
    suggested_extended_tp: Optional[float]
    risk_reward_ratio: float
    zone_width_status: str  # "normal_edge" | "wide_50pct_midpoint"
    entry_model_reason: str
    h1_key_level: POI
    h1_breakout: BreakEvent


def find_h1_key_level_before(
    daily_bias_direction: Direction,
    h1_candles: Sequence[Candle],
    atr_h1: Sequence[Optional[float]],
    tolerance: POITolerance,
    before_index: int,
) -> Optional[POI]:
    """The last 1H key level formed before the confirmed 4H rejection --
    an unbounded backward search for the nearest matching-type level, not
    depth-limited like the Daily lookback (per spec, these form often
    enough that the nearest one is always what's wanted)."""
    if daily_bias_direction == Direction.BUY:
        levels = detect_resistance_key_levels(h1_candles, atr_h1, tolerance, Timeframe.H1)
    else:
        levels = detect_support_key_levels(h1_candles, atr_h1, tolerance, Timeframe.H1)

    prior = [p for p in levels if p.formed_index < before_index]
    if not prior:
        return None
    return max(prior, key=lambda p: p.formed_index)


def has_h1_breakout(
    daily_bias_direction: Direction,
    h1_candles: Sequence[Candle],
    tolerance: POITolerance,
    h4_rejection_h1_index: int,
) -> bool:
    """Whether the 1H key level has broken out yet, independent of QMR/
    zone-width/SL-TP/gate concerns -- `derive_h1_entry` conflates "no
    breakout yet" with "blocked by a prior stop-out" and "no key level
    found" (all return None), which is exactly the distinction the
    orchestration layer needs for the admin "1H breakout occurred"
    notification (Stage.H4_REJECTION vs Stage.H1_BREAKOUT)."""
    atr_h1 = atr_series(h1_candles, period=14)
    key_level = find_h1_key_level_before(daily_bias_direction, h1_candles, atr_h1, tolerance, h4_rejection_h1_index)
    if key_level is None:
        return False
    return detect_break(key_level, h1_candles[key_level.formed_index + 1:], key_level.formed_index + 1) is not None


def _zone_entry(
    edge_price: float, zone_low: float, zone_high: float,
    zone_width_atr_multiplier: float, atr_value: Optional[float],
) -> Tuple[float, str]:
    # zone_width_atr_multiplier is a plain multiplier (1.5 = 1.5x ATR, see
    # PairConfig.zone_width_atr_multiplier) -- not a percentage, no /100.
    height = zone_high - zone_low
    if atr_value is not None and height > zone_width_atr_multiplier * atr_value:
        return (zone_low + zone_high) / 2, "wide_50pct_midpoint"
    return edge_price, "normal_edge"


def _find_suggested_extended_tp(
    h4_candles: Sequence[Candle], tolerance: POITolerance, direction: Direction, floor_tp: float,
) -> Optional[float]:
    """Best-effort "further downstream structure" target: the nearest
    opposite-direction 4H POI beyond the floor TP, if any exist in the
    visible history. Nullable by design -- the spec only asks for this
    "where identifiable"; the EA/dashboard never auto-applies it anyway."""
    atr_h4 = atr_series(h4_candles, period=14)
    opposite = direction.opposite
    candidates: List[float] = [
        p.alignment_price
        for p in (
            detect_ocls(h4_candles, atr_h4, tolerance, Timeframe.H4)
            + detect_resistance_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4)
            + detect_support_key_levels(h4_candles, atr_h4, tolerance, Timeframe.H4)
        )
        if p.direction == opposite
    ]
    if direction == Direction.BUY:
        beyond = [p for p in candidates if p > floor_tp]
        return min(beyond) if beyond else None
    beyond = [p for p in candidates if p < floor_tp]
    return max(beyond) if beyond else None


def has_stopped_out(signal: EmittedSignalInfo, h1_candles: Sequence[Candle]) -> bool:
    """Whether price has touched `signal`'s SL since it was emitted --
    the "no re-entry after a stop-out" gate is keyed off this, not off a
    specific price level (blocks ANY new 1H entry on the pair for the
    rest of the reset window, per clarified spec)."""
    for c in h1_candles:
        if c.time <= signal.emitted_at:
            continue
        if signal.direction == Direction.BUY and c.low <= signal.sl_price:
            return True
        if signal.direction == Direction.SELL and c.high >= signal.sl_price:
            return True
    return False


def _finalize_entry_plan(
    trade_direction: Direction, entry_price: float, sl_price: float, entry_type: str,
    zone_width_status: str, reason: str, key_level: POI, break_event: BreakEvent,
    h4_candles: Sequence[Candle], tolerance: POITolerance,
) -> EntryPlan:
    risk = entry_price - sl_price if trade_direction == Direction.BUY else sl_price - entry_price
    tp_price = entry_price + 3 * risk if trade_direction == Direction.BUY else entry_price - 3 * risk
    risk_reward_ratio = abs(tp_price - entry_price) / abs(entry_price - sl_price)
    suggested_extended_tp = _find_suggested_extended_tp(h4_candles, tolerance, trade_direction, tp_price)
    return EntryPlan(
        entry_type=entry_type,
        direction=trade_direction,
        entry_price=entry_price,
        sl_price=sl_price,
        tp_price=tp_price,
        suggested_extended_tp=suggested_extended_tp,
        risk_reward_ratio=risk_reward_ratio,
        zone_width_status=zone_width_status,
        entry_model_reason=reason,
        h1_key_level=key_level,
        h1_breakout=break_event,
    )


def _find_plain_h1_structure(
    daily_bias_direction: Direction,
    h1_candles: Sequence[Candle],
    atr_h1: Sequence[Optional[float]],
    tolerance: POITolerance,
    h4_rejection_h1_index: int,
) -> Optional[Tuple[POI, BreakEvent]]:
    """The bias-matching 1H key level and its own confirmed breakout --
    the exact structure `_plain_rbs_sbr_entry` builds its entry from.
    QMR needs this structure's `break_index` as the upper bound on its
    own invalidation window (see `_try_qmr_entry`); recomputed here
    rather than threaded through, since it's cheap and this cycle's
    entry search is never even invoked before this breakout has already
    happened (`has_h1_breakout` gates that upstream)."""
    key_level = find_h1_key_level_before(daily_bias_direction, h1_candles, atr_h1, tolerance, h4_rejection_h1_index)
    if key_level is None:
        return None
    break_event = detect_break(key_level, h1_candles[key_level.formed_index + 1:], key_level.formed_index + 1)
    if break_event is None:
        return None
    return key_level, break_event


def _try_qmr_entry(
    daily_bias_direction: Direction,
    h1_candles: Sequence[Candle],
    h4_candles: Sequence[Candle],
    atr_h1: Sequence[Optional[float]],
    tolerance: POITolerance,
    zone_width_atr_multiplier: float,
    sl_buffer_pct: float,
    h4_rejection_h1_index: int,
    plain_breakout_index: int,
) -> Optional[EntryPlan]:
    """QMR's anchor is deliberately the COUNTER-trend structure -- the
    "left shoulder": a temporary move against the day's confirmed bias,
    found by searching the OPPOSITE type from what the main cascade
    searches for (a resistance level, normally only searched for on a
    BUY-bias day, is what a SELL-bias day's QMR anchors to). Only once
    that counter-trend structure breaks in its OWN direction and then
    gets invalidated does it flip back to `daily_bias_direction` -- which
    is why every QMR signal, unlike the counter-trend structure it's
    anchored to, always ends up matching the daily bias.

    The invalidation itself has to land inside a specific window:
    AT OR AFTER `h4_rejection_h1_index` (price must have already reversed
    from the 4H rejection extreme -- `h4_rejection_h1_index` is already
    the first index AFTER that reversal, see `_find_reversal_h1_index`,
    so no further "+1" belongs here), and at or before `plain_breakout_index`
    (this cycle's own bias-matching 1H breakout) -- order submission is
    gated on that breakout, which means the pattern has to have already
    finished by then, not merely be gated to start there.

    Returns None if no counter-trend key level exists, it hasn't broken
    yet, or it hasn't been invalidated within that window (the caller
    falls back to the plain bias-matching entry in any of those cases).
    """
    counter_key_level = find_h1_key_level_before(
        daily_bias_direction.opposite, h1_candles, atr_h1, tolerance, h4_rejection_h1_index,
    )
    if counter_key_level is None:
        return None

    break_event = detect_break(
        counter_key_level, h1_candles[counter_key_level.formed_index + 1:], counter_key_level.formed_index + 1,
    )
    if break_event is None:
        return None

    counter_structure = flip_poi_after_break(break_event)  # direction == daily_bias_direction.opposite

    invalidation_start = max(break_event.break_index + 1, h4_rejection_h1_index)
    invalidation_end = plain_breakout_index + 1  # inclusive of plain_breakout_index itself ("at or before")
    if invalidation_start >= invalidation_end:
        return None  # no room left in the valid window at all

    invalidation = detect_invalidation(
        counter_structure, h1_candles[invalidation_start:invalidation_end], invalidation_start,
    )
    if invalidation is None:
        return None

    current_atr = atr_h1[-1] if atr_h1 else None
    # sl_buffer_pct is a raw fraction (0.05 = 5%, see PairConfig.sl_buffer_pct) -- no /100 here, by design.
    buffer = sl_buffer_pct * current_atr if current_atr is not None else 0.0

    trade_direction = invalidation.new_direction  # == daily_bias_direction, always, by construction
    entry_price, zone_width_status = _zone_entry(
        counter_structure.alignment_price,
        *sorted((counter_structure.alignment_price, invalidation.swing_extreme)),
        zone_width_atr_multiplier, current_atr,
    )
    sl_price = (
        invalidation.swing_extreme + buffer if counter_structure.direction == Direction.BUY
        else invalidation.swing_extreme - buffer
    )
    reason = (
        f"QMR formed after the counter-trend {counter_structure.type.value.upper()} was invalidated -- "
        f"confirming {trade_direction.value.upper()}, the day's bias; entry_model_preference is QMR."
    )
    return _finalize_entry_plan(
        trade_direction, entry_price, sl_price, "QMR", zone_width_status, reason,
        counter_key_level, break_event, h4_candles, tolerance,
    )


def _plain_rbs_sbr_entry(
    daily_bias_direction: Direction,
    entry_model_preference: str,
    key_level: POI,
    break_event: BreakEvent,
    h4_candles: Sequence[Candle],
    atr_h1: Sequence[Optional[float]],
    tolerance: POITolerance,
    zone_width_atr_multiplier: float,
    sl_buffer_pct: float,
) -> EntryPlan:
    """The main cascade's own bias-matching entry -- entirely unchanged
    from before QMR existed. Used whenever the pair prefers SBR_RBS
    outright, or prefers QMR but no valid QMR pattern is currently
    present (see _try_qmr_entry). `key_level`/`break_event` are the
    already-resolved bias-matching structure (see
    `_find_plain_h1_structure`) -- always present by the time this is
    called, since `derive_h1_entry` only calls it once that lookup has
    already succeeded."""
    sbr_rbs = flip_poi_after_break(break_event)  # direction == daily_bias_direction
    current_atr = atr_h1[-1] if atr_h1 else None
    buffer = sl_buffer_pct * current_atr if current_atr is not None else 0.0

    # SL anchors to the far edge of the two candles that FORMED the
    # level (their full combined body+wick range) -- but the zone
    # measured for the 50%-rule is entry-to-that-far-edge, NOT the full
    # two-candle range (zone_low to zone_high): entry (alignment_price)
    # typically sits partway inside that range, so using the full range
    # would overstate the zone's width.
    far_edge = sbr_rbs.zone_low if daily_bias_direction == Direction.BUY else sbr_rbs.zone_high
    entry_price, zone_width_status = _zone_entry(
        sbr_rbs.alignment_price,
        *sorted((sbr_rbs.alignment_price, far_edge)),
        zone_width_atr_multiplier, current_atr,
    )
    sl_price = far_edge - buffer if daily_bias_direction == Direction.BUY else far_edge + buffer
    entry_type = sbr_rbs.type.value.upper()  # "RBS" | "SBR"
    if entry_model_preference == "QMR":
        reason = f"No valid QMR pattern for this cycle; using the {entry_type} breakout directly."
    else:
        reason = f"entry_model_preference is SBR_RBS; using the {entry_type} breakout directly."

    return _finalize_entry_plan(
        daily_bias_direction, entry_price, sl_price, entry_type, zone_width_status, reason,
        key_level, break_event, h4_candles, tolerance,
    )


def derive_h1_entry(
    daily_bias_direction: Direction,
    entry_model_preference: str,  # "QMR" | "SBR_RBS"
    h1_candles: Sequence[Candle],
    h4_candles: Sequence[Candle],
    tolerance: POITolerance,
    zone_width_atr_multiplier: float,
    sl_buffer_pct: float,
    h4_rejection_h1_index: int,
    last_signal_this_reset: Optional[EmittedSignalInfo] = None,
) -> Optional[EntryPlan]:
    """Step 3. Returns None if this cycle's own bias-matching 1H
    structure hasn't broken out yet, or a prior signal from *this same
    reset window* has already stopped out (the caller is responsible for
    only passing a same-reset signal here -- this function doesn't
    itself compare reset windows).

    Two independent searches, tried in priority order when the pair
    prefers QMR: QMR's own counter-trend anchor first (_try_qmr_entry) --
    a completely separate 1H key-level search from the plain one, using
    the OPPOSITE direction, bounded to a specific timing window (see its
    own docstring) -- falling back to the plain bias-matching search
    (_plain_rbs_sbr_entry) if QMR's pattern isn't valid for this cycle.
    A pair preferring SBR_RBS only ever runs the plain search.
    """
    if last_signal_this_reset is not None and has_stopped_out(last_signal_this_reset, h1_candles):
        return None

    atr_h1 = atr_series(h1_candles, period=14)

    plain_structure = _find_plain_h1_structure(daily_bias_direction, h1_candles, atr_h1, tolerance, h4_rejection_h1_index)
    if plain_structure is None:
        return None  # still awaiting this cycle's own 1H breakout
    plain_key_level, plain_break_event = plain_structure

    if entry_model_preference == "QMR":
        qmr_plan = _try_qmr_entry(
            daily_bias_direction, h1_candles, h4_candles, atr_h1, tolerance,
            zone_width_atr_multiplier, sl_buffer_pct, h4_rejection_h1_index, plain_break_event.break_index,
        )
        if qmr_plan is not None:
            return qmr_plan

    return _plain_rbs_sbr_entry(
        daily_bias_direction, entry_model_preference, plain_key_level, plain_break_event, h4_candles, atr_h1,
        tolerance, zone_width_atr_multiplier, sl_buffer_pct,
    )
