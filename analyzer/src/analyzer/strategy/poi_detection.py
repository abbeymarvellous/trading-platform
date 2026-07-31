"""Pure POI-detection functions. No I/O, no MT5, no state -- given a candle
history (oldest-first) and pre-computed ATR series, return POIs / break /
rejection events. Safe to reuse from the live scheduler, tests, or a future
backtester.

Design note: the six POI types in the spec collapse to three *raw*
detectors (OCL, resistance key level, support key level) plus one generic
break-then-rejection layer reused for all of RBS, SBR and Inverse OCL:

  - a broken RESISTANCE_KEY_LEVEL -> RBS
  - a broken SUPPORT_KEY_LEVEL    -> SBR
  - a broken OCL                  -> INVERSE_OCL

`detect_break` and `find_rejection` are the shared primitives; see
`flip_poi_after_break` for how a break event turns a raw POI into its
flipped counterpart.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from .models import (
    FLIPPED_TYPE,
    BreakEvent,
    Candle,
    CandleColor,
    Direction,
    POI,
    POITolerance,
    POIType,
    RejectionEvent,
    Timeframe,
)


def _tolerance_at(
    atr_values: Sequence[Optional[float]], index: int, tolerance: POITolerance, reference_price: float,
) -> Optional[float]:
    # atr_pct/price_pct are raw fractions (0.1 = 10%, 0.000125 = 0.0125%,
    # see POITolerance) -- no /100 here, by design, for either mode.
    if tolerance.mode == "price_pct":
        return reference_price * tolerance.price_pct
    atr = atr_values[index]
    if atr is None:
        return None
    return atr * tolerance.atr_pct


def detect_ocls(
    candles: Sequence[Candle],
    atr_values: Sequence[Optional[float]],
    tolerance: POITolerance,
    timeframe: Timeframe,
) -> List[POI]:
    """Two same-direction candles with a genuine small gap, in the
    continuing trend direction, between candle1.close and candle2.open --
    NOT mere alignment within a tolerance band on either side. A bearish
    pair must gap DOWN (candle2 opens below candle1's close); a bullish
    pair must gap UP (candle2 opens above candle1's close). Candle bodies
    overlapping back into candle1's range is disqualifying even if the
    overlap is tiny -- that is price re-entering the prior candle's
    territory, not a level being left behind.

    The magnitude cap itself (gap <= tolerance) is governed by `tolerance`
    (ATR-scaled or price-percentage, see POITolerance) -- shared with
    `_detect_key_level`. Only the directionality requirement above is
    OCL's own, separate rule."""
    results: List[POI] = []
    for i in range(1, len(candles)):
        c1, c2 = candles[i - 1], candles[i]
        if c1.color == CandleColor.DOJI or c2.color == CandleColor.DOJI:
            continue
        if c1.color != c2.color:
            continue
        reference_price = (c1.close + c2.open) / 2
        tolerance_value = _tolerance_at(atr_values, i, tolerance, reference_price)
        if tolerance_value is None:
            continue
        gap = (c1.close - c2.open) if c1.color == CandleColor.BEARISH else (c2.open - c1.close)
        if gap <= 0 or gap > tolerance_value:
            continue
        direction = Direction.SELL if c1.color == CandleColor.BEARISH else Direction.BUY
        results.append(
            POI(
                type=POIType.OCL,
                direction=direction,
                alignment_price=reference_price,
                zone_high=max(c1.high, c2.high),
                zone_low=min(c1.low, c2.low),
                formed_at=c2.time,
                formed_index=i,
                timeframe=timeframe,
                source_candles=(c1, c2),
                tolerance=tolerance_value,
            )
        )
    return results


def _detect_key_level(
    candles: Sequence[Candle],
    atr_values: Sequence[Optional[float]],
    tolerance: POITolerance,
    timeframe: Timeframe,
    first_color: CandleColor,
    second_color: CandleColor,
    poi_type: POIType,
    direction: Direction,
) -> List[POI]:
    results: List[POI] = []
    for i in range(1, len(candles)):
        c1, c2 = candles[i - 1], candles[i]
        if c1.color != first_color or c2.color != second_color:
            continue
        reference_price = (c1.close + c2.open) / 2
        tolerance_value = _tolerance_at(atr_values, i, tolerance, reference_price)
        if tolerance_value is None:
            continue
        # Wicks are irrelevant to this check -- only the body edges
        # (c1.close, c2.open) matter.
        if abs(c1.close - c2.open) > tolerance_value:
            continue
        results.append(
            POI(
                type=poi_type,
                direction=direction,
                alignment_price=reference_price,
                zone_high=max(c1.high, c2.high),
                zone_low=min(c1.low, c2.low),
                formed_at=c2.time,
                formed_index=i,
                timeframe=timeframe,
                source_candles=(c1, c2),
                tolerance=tolerance_value,
            )
        )
    return results


def detect_resistance_key_levels(
    candles: Sequence[Candle],
    atr_values: Sequence[Optional[float]],
    tolerance: POITolerance,
    timeframe: Timeframe,
) -> List[POI]:
    """Bullish candle closes into a bearish candle's open near a swing high."""
    return _detect_key_level(
        candles, atr_values, tolerance, timeframe,
        first_color=CandleColor.BULLISH, second_color=CandleColor.BEARISH,
        poi_type=POIType.RESISTANCE_KEY_LEVEL, direction=Direction.SELL,
    )


def detect_support_key_levels(
    candles: Sequence[Candle],
    atr_values: Sequence[Optional[float]],
    tolerance: POITolerance,
    timeframe: Timeframe,
) -> List[POI]:
    """Bearish candle closes into a bullish candle's open near a swing low."""
    return _detect_key_level(
        candles, atr_values, tolerance, timeframe,
        first_color=CandleColor.BEARISH, second_color=CandleColor.BULLISH,
        poi_type=POIType.SUPPORT_KEY_LEVEL, direction=Direction.BUY,
    )


def detect_break(poi: POI, candles_after: Sequence[Candle], start_index: int) -> Optional[BreakEvent]:
    """Scan candles strictly after `poi` formed for a confirmed body-close
    break beyond `poi.alignment_price`. Wicks never count, regardless of
    how far they extend.

    `start_index` is the absolute index (into the full candle series) of
    candles_after[0], used only to compute the swing extreme / absolute
    break index for the returned event.
    """
    running_extreme: Optional[float] = None
    for offset, c in enumerate(candles_after):
        if poi.direction == Direction.SELL:
            # Resistance-like POI (RESISTANCE_KEY_LEVEL or bearish OCL):
            # breaks upward.
            running_extreme = c.high if running_extreme is None else max(running_extreme, c.high)
            if c.close > poi.alignment_price:
                return BreakEvent(
                    poi=poi,
                    break_candle=c,
                    break_index=start_index + offset,
                    new_direction=Direction.BUY,
                    swing_extreme=running_extreme,
                )
        else:
            # Support-like POI (SUPPORT_KEY_LEVEL or bullish OCL): breaks
            # downward.
            running_extreme = c.low if running_extreme is None else min(running_extreme, c.low)
            if c.close < poi.alignment_price:
                return BreakEvent(
                    poi=poi,
                    break_candle=c,
                    break_index=start_index + offset,
                    new_direction=Direction.SELL,
                    swing_extreme=running_extreme,
                )
    return None


def detect_invalidation(poi: POI, candles_after: Sequence[Candle], start_index: int) -> Optional[BreakEvent]:
    """QMR formation. `poi` is the already-flipped RBS/SBR. Invalidation
    is a pure sweep -- wick or body, either counts, and it doesn't matter
    how the sweeping candle's own body ultimately closes -- past
    `poi.zone_low`/`zone_high`, the full combined range of the two
    ORIGINAL candles that formed the pre-flip key level. `flip_poi_after_break`
    preserves these unchanged from the pre-flip POI, so
    `poi.zone_low`/`zone_high` already ARE that original range -- no
    separate lookup needed. There is no separate body-close requirement
    -- "the invalidation candle must fully close before the QMR entry
    can be placed" is a no-lookahead timing constraint (already
    guaranteed by every candle passed in here having already closed),
    not a directional constraint on how it closes.

    The returned `BreakEvent.swing_extreme` is NOT the depth of this
    invalidation sweep -- it's the peak/trough reached in `poi`'s OWN
    direction (the fakeout continuation leg, up to and including the
    sweeping candle itself), which is what QMR's SL is measured from.
    `new_direction` is `poi.direction.opposite`: the failed continuation
    means the QMR trade fades `poi`'s own direction, back toward the
    original pre-break bias `poi.origin` was itself confirming (e.g. an
    invalidated RBS -- itself BUY -- produces a SELL QMR).
    """
    fakeout_extreme: Optional[float] = None
    for offset, c in enumerate(candles_after):
        if poi.direction == Direction.BUY:
            # RBS: expected to hold and continue UP. Track the peak of
            # that continuation; invalidation is a sweep back DOWN
            # through the original candles' low.
            fakeout_extreme = c.high if fakeout_extreme is None else max(fakeout_extreme, c.high)
            if c.low <= poi.zone_low:
                return BreakEvent(
                    poi=poi,
                    break_candle=c,
                    break_index=start_index + offset,
                    new_direction=poi.direction.opposite,
                    swing_extreme=fakeout_extreme,
                )
        else:
            # SBR: expected to hold and continue DOWN. Track the trough;
            # invalidation is a sweep back UP through the original
            # candles' high.
            fakeout_extreme = c.low if fakeout_extreme is None else min(fakeout_extreme, c.low)
            if c.high >= poi.zone_high:
                return BreakEvent(
                    poi=poi,
                    break_candle=c,
                    break_index=start_index + offset,
                    new_direction=poi.direction.opposite,
                    swing_extreme=fakeout_extreme,
                )
    return None


def flip_poi_after_break(break_event: BreakEvent) -> POI:
    """Turn a broken raw POI into its flipped counterpart: a broken
    RESISTANCE_KEY_LEVEL becomes RBS, a broken SUPPORT_KEY_LEVEL becomes
    SBR, a broken OCL becomes INVERSE_OCL. The level price and zone are
    unchanged; only direction and bookkeeping (formed_at/index, origin)
    flip to reflect the new structure."""
    poi = break_event.poi
    return POI(
        type=FLIPPED_TYPE[poi.type],
        direction=break_event.new_direction,
        alignment_price=poi.alignment_price,
        zone_high=poi.zone_high,
        zone_low=poi.zone_low,
        formed_at=break_event.break_candle.time,
        formed_index=break_event.break_index,
        timeframe=poi.timeframe,
        source_candles=poi.source_candles,
        tolerance=poi.tolerance,
        origin=poi,
    )


def _rejection_extreme(direction: Direction, confirmation_candle: Candle) -> float:
    # The confirmation candle's own wick extreme in the direction it
    # reversed FROM -- a BUY rejection wicked down before closing back
    # up (its low), a SELL rejection wicked up before closing back down
    # (its high). See RejectionEvent.rejection_extreme.
    return confirmation_candle.low if direction == Direction.BUY else confirmation_candle.high


def mitigation_bounds(poi: POI) -> Tuple[float, float]:
    """Returns (mitigation_high, mitigation_low) -- the wick-overlap zone
    a candle must touch before its own body-close can confirm a
    rejection of `poi`. Bounded by `poi.alignment_price` itself on the
    near side -- for EVERY poi, raw or flipped -- never by the far edge
    of the two-candle formation zone (zone_high for a BUY-direction poi,
    zone_low for SELL).

    This was previously narrowed only for flipped POIs (RBS/SBR/inverse
    OCL), on the theory that a raw, never-broken POI's own two-candle
    zone genuinely represents a legitimate first test anywhere within
    it. That theory doesn't survive contact with real data: a raw POI's
    zone spans BOTH of its forming candles' wicks, which straddle
    alignment_price on either side -- the far side (zone_high for BUY)
    is just as much "territory price was already in while forming the
    level" as a flipped POI's own far zone half is, not a genuine
    subsequent retest. A candle whose wick stays well above
    alignment_price (for BUY) can still trivially overlap that far
    portion of a raw zone and get treated as a same-candle "rejection"
    with no real pullback at all -- the exact same failure mode the
    flipped-only narrowing was built to close, just still open here.

    This also matches every hand-written unit test for find_rejection
    itself (test_poi_detection.py), which has always constructed
    mitigation_high == level_price for a BUY-direction case -- the
    intended near-side bound was always the level, universally, not a
    wider zone edge; the raw/flipped distinction was the actual bug."""
    if poi.direction == Direction.BUY:
        return poi.alignment_price, poi.zone_low
    return poi.zone_high, poi.alignment_price


def find_rejection(
    level_price: float,
    direction: Direction,
    mitigation_high: float,
    mitigation_low: float,
    candles: Sequence[Candle],
    start_index: int,
) -> Optional[RejectionEvent]:
    """Find the first "mitigate-then-close-back" rejection.

    A candle "mitigates" once its wick range touches [mitigation_low,
    mitigation_high]. From that candle onward (same candle allowed), the
    first candle whose ENTIRE BODY -- both open and close -- already sits
    on the expected side of `level_price` confirms the rejection.
    `direction` is the direction expected AFTER the rejection (BUY = open
    and close both above level_price, SELL = both below). A candle whose
    body straddles the level (e.g. opens on the wrong side, closes back
    on the correct one) does NOT confirm -- close alone is not enough,
    confirmed universal by the strategy owner against real chart cases
    (e.g. the 2026-06-11 01:00 SBR candle: O=34492.59 above a
    34461.75 SELL level, C=34394.63 below -- fails on open despite
    closing correctly).
    """
    mitigation_candle: Optional[Candle] = None
    mitigation_index: Optional[int] = None

    for offset, c in enumerate(candles):
        idx = start_index + offset
        if mitigation_candle is None:
            if c.high >= mitigation_low and c.low <= mitigation_high:
                mitigation_candle = c
                mitigation_index = idx
            else:
                continue

        confirmed = (
            (c.open > level_price and c.close > level_price) if direction == Direction.BUY
            else (c.open < level_price and c.close < level_price)
        )
        if confirmed:
            return RejectionEvent(
                level_price=level_price,
                direction=direction,
                mitigation_candle=mitigation_candle,
                mitigation_index=mitigation_index,
                confirmation_candle=c,
                confirmation_index=idx,
                rejection_extreme=_rejection_extreme(direction, c),
            )
    return None


def find_latest_rejection(
    level_price: float,
    direction: Direction,
    mitigation_high: float,
    mitigation_low: float,
    candles: Sequence[Candle],
    start_index: int,
) -> Optional[RejectionEvent]:
    """Like `find_rejection`, but a POI is never "used up" by its first
    rejection: the mitigation flag re-arms after every confirmed
    close-back, so a fresh touch-and-reject cycle later in the same
    candle range is its own, equally valid, independent RejectionEvent.
    Returns the LAST such cycle found, not the first -- this is what
    lets a rejection that must confirm on a specific, later candle (a
    Daily bias's "today only" check) or a same-POI Rule B candidate (a
    fresh rejection off the exact same structure that already rejected
    once before) be detected even when an earlier, already-resolved
    cycle exists further back in the same candle range.

    Same whole-body requirement as `find_rejection` -- both open and
    close must already sit on the expected side of `level_price`, not
    just the close. See that function's own docstring for the real case
    that proved close-alone insufficient.
    """
    mitigation_candle: Optional[Candle] = None
    mitigation_index: Optional[int] = None
    latest: Optional[RejectionEvent] = None

    for offset, c in enumerate(candles):
        idx = start_index + offset
        if mitigation_candle is None:
            if c.high >= mitigation_low and c.low <= mitigation_high:
                mitigation_candle = c
                mitigation_index = idx
            else:
                continue

        confirmed = (
            (c.open > level_price and c.close > level_price) if direction == Direction.BUY
            else (c.open < level_price and c.close < level_price)
        )
        if confirmed:
            latest = RejectionEvent(
                level_price=level_price,
                direction=direction,
                mitigation_candle=mitigation_candle,
                mitigation_index=mitigation_index,
                confirmation_candle=c,
                confirmation_index=idx,
                rejection_extreme=_rejection_extreme(direction, c),
            )
            mitigation_candle = None
            mitigation_index = None

    return latest
