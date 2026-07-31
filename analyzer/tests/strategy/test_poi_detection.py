import pytest

from analyzer.strategy.models import Direction, POITolerance, POIType, Timeframe
from analyzer.strategy.poi_detection import (
    detect_break,
    detect_invalidation,
    detect_ocls,
    detect_resistance_key_levels,
    detect_support_key_levels,
    find_latest_rejection,
    find_rejection,
    flip_poi_after_break,
    mitigation_bounds,
)

TF = Timeframe.D1
TOL = POITolerance(mode="atr", atr_pct=0.1, price_pct=0.000125)  # 10% of ATR, per spec
FLAT_ATR = [None, 1.0]  # tolerance = 0.1 for a 2-candle series


def test_ocl_detected_for_two_same_direction_candles_within_tolerance(make_candles):
    # both bullish; c1.close (110) vs c2.open (110.05) within 0.1 tolerance
    candles = make_candles([
        (100, 111, 99, 110),
        (110.05, 121, 109, 120),
    ])
    pois = detect_ocls(candles, FLAT_ATR, TOL, TF)
    assert len(pois) == 1
    poi = pois[0]
    assert poi.type == POIType.OCL
    assert poi.direction == Direction.BUY  # bullish OCL -> support-like


def test_ocl_rejected_when_directions_differ(make_candles):
    candles = make_candles([
        (100, 111, 99, 110),
        (110.05, 121, 95, 96),  # bearish
    ])
    assert detect_ocls(candles, FLAT_ATR, TOL, TF) == []


def test_ocl_rejected_outside_tolerance(make_candles):
    candles = make_candles([
        (100, 111, 99, 110),
        (115, 121, 109, 120),  # open is 5 away from close1, tolerance is 0.1
    ])
    assert detect_ocls(candles, FLAT_ATR, TOL, TF) == []


def test_ocl_uses_price_pct_tolerance_when_mode_is_price_pct(make_candles):
    # Same magnitude check (gap <= tolerance) as key levels below --
    # OCL's own directionality requirement (same color, one-sided gap) is
    # separate and untouched; only the size cap is mode-dependent. gap=0.5
    # against ATR=1.0 (10% -> tolerance 0.1) would reject; against a 1%
    # price-pct tolerance on a ~110 reference price (~1.1) it passes.
    price_pct_tol = POITolerance(mode="price_pct", atr_pct=0.1, price_pct=0.01)
    candles = make_candles([
        (100, 111, 99, 110),
        (110.5, 121, 109, 120),  # bullish, opens 0.5 above close1 -- gap up
    ])
    assert detect_ocls(candles, FLAT_ATR, TOL, TF) == []  # ATR mode rejects this gap
    pois = detect_ocls(candles, FLAT_ATR, price_pct_tol, TF)
    assert len(pois) == 1
    assert pois[0].type == POIType.OCL


def test_ocl_still_rejects_outside_price_pct_tolerance(make_candles):
    price_pct_tol = POITolerance(mode="price_pct", atr_pct=0.1, price_pct=0.01)
    candles = make_candles([
        (100, 111, 99, 110),
        (115, 121, 109, 120),  # gap of 5 -- well beyond 1% of a ~112 reference price
    ])
    assert detect_ocls(candles, FLAT_ATR, price_pct_tol, TF) == []


def test_resistance_key_level_bullish_then_bearish_aligned(make_candles):
    candles = make_candles([
        (100, 111, 99, 110),      # bullish, closes at 110
        (110.03, 112, 90, 95),    # bearish, opens at 110.03 ~= 110
    ])
    pois = detect_resistance_key_levels(candles, FLAT_ATR, TOL, TF)
    assert len(pois) == 1
    assert pois[0].type == POIType.RESISTANCE_KEY_LEVEL
    assert pois[0].direction == Direction.SELL
    # zone spans the full wick range of both candles
    assert pois[0].zone_high == 112
    assert pois[0].zone_low == 90


def test_support_key_level_bearish_then_bullish_aligned(make_candles):
    candles = make_candles([
        (110, 112, 99, 100),      # bearish, closes at 100
        (100.02, 115, 90, 114),   # bullish, opens at 100.02 ~= 100
    ])
    pois = detect_support_key_levels(candles, FLAT_ATR, TOL, TF)
    assert len(pois) == 1
    assert pois[0].type == POIType.SUPPORT_KEY_LEVEL
    assert pois[0].direction == Direction.BUY


def test_resistance_key_level_uses_price_pct_tolerance_when_mode_is_price_pct(make_candles):
    # Same gap=0.5-vs-ATR=1.0 shape as the OCL price-pct test above: ATR
    # mode (tolerance=0.1) rejects it, a 1% price-pct tolerance on a ~110
    # reference price (~1.1) accepts it.
    price_pct_tol = POITolerance(mode="price_pct", atr_pct=0.1, price_pct=0.01)
    candles = make_candles([
        (100, 111, 99, 110),      # bullish, closes at 110
        (110.5, 112, 90, 95),     # bearish, opens at 110.5
    ])
    assert detect_resistance_key_levels(candles, FLAT_ATR, TOL, TF) == []  # ATR mode rejects this gap
    pois = detect_resistance_key_levels(candles, FLAT_ATR, price_pct_tol, TF)
    assert len(pois) == 1
    assert pois[0].type == POIType.RESISTANCE_KEY_LEVEL


def test_key_level_still_rejects_outside_price_pct_tolerance(make_candles):
    price_pct_tol = POITolerance(mode="price_pct", atr_pct=0.1, price_pct=0.01)
    candles = make_candles([
        (100, 111, 99, 110),
        (115, 112, 90, 95),  # opens 5 away from close1 -- well beyond 1% of a ~112.5 reference price
    ])
    assert detect_resistance_key_levels(candles, FLAT_ATR, price_pct_tol, TF) == []


def test_key_level_requires_correct_color_order(make_candles):
    # two bullish candles should never register as a resistance key level
    candles = make_candles([
        (100, 111, 99, 110),
        (110.02, 121, 109, 120),
    ])
    assert detect_resistance_key_levels(candles, FLAT_ATR, TOL, TF) == []


def test_break_ignores_wick_beyond_level_requires_body_close(make_candles):
    formation = make_candles([
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(formation, FLAT_ATR, TOL, TF)[0]

    after = make_candles([
        (95, 120, 94, 96),   # wick pokes far above the level but closes back below: no break
        (96, 130, 95, 125),  # body closes above the level: confirmed break
    ])
    event = detect_break(poi, after, start_index=2)
    assert event is not None
    assert event.break_candle.close == 125
    assert event.new_direction == Direction.BUY
    # swing extreme is the furthest wick reached across both candles scanned
    assert event.swing_extreme == 130


def test_break_returns_none_when_never_confirmed(make_candles):
    formation = make_candles([
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(formation, FLAT_ATR, TOL, TF)[0]

    after = make_candles([
        (95, 130, 94, 96),   # big wick, no body close beyond
        (96, 111, 95, 97),
    ])
    assert detect_break(poi, after, start_index=2) is None


def test_flip_poi_after_break_resistance_becomes_rbs(make_candles):
    formation = make_candles([
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    after = make_candles([(96, 130, 95, 125)])
    event = detect_break(poi, after, start_index=2)

    flipped = flip_poi_after_break(event)
    assert flipped.type == POIType.RBS
    assert flipped.direction == Direction.BUY
    assert flipped.alignment_price == poi.alignment_price
    assert flipped.origin is poi


def test_flip_poi_after_break_support_becomes_sbr(make_candles):
    formation = make_candles([
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
    ])
    poi = detect_support_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    after = make_candles([(99, 100, 60, 70)])  # body closes below alignment_price
    event = detect_break(poi, after, start_index=2)

    flipped = flip_poi_after_break(event)
    assert flipped.type == POIType.SBR
    assert flipped.direction == Direction.SELL


def test_flip_poi_after_break_ocl_becomes_inverse_ocl(make_candles):
    formation = make_candles([
        (100, 111, 99, 110),
        (110.05, 121, 109, 120),
    ])
    poi = detect_ocls(formation, FLAT_ATR, TOL, TF)[0]
    assert poi.direction == Direction.BUY
    after = make_candles([(119, 120, 90, 95)])  # body close below alignment_price
    event = detect_break(poi, after, start_index=2)

    flipped = flip_poi_after_break(event)
    assert flipped.type == POIType.INVERSE_OCL
    assert flipped.direction == Direction.SELL


def test_find_rejection_requires_mitigation_before_confirmation(make_candles):
    # level at 100, expected direction BUY after rejection (support-style)
    candles = make_candles([
        (105, 106, 104, 105),   # never touches the zone: closing above 100 here must NOT count
        (101, 102, 99, 99.8),   # touches zone (low=99 <= mitigation_high=100), closes below level: no confirm yet
        (100.5, 108, 99, 107),  # confirms: OPEN and close both back above level 100
    ])
    event = find_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is not None
    assert event.mitigation_index == 1
    assert event.confirmation_index == 2
    assert event.rejection_extreme == 99  # BUY rejection: the confirmation candle's own low


def test_find_rejection_same_candle_mitigation_and_confirmation(make_candles):
    candles = make_candles([
        (101, 102, 99, 101.5),  # touches zone AND closes back above level, same candle
    ])
    event = find_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=5,
    )
    assert event is not None
    assert event.mitigation_index == 5
    assert event.confirmation_index == 5


def test_find_rejection_returns_none_without_confirmation(make_candles):
    candles = make_candles([
        (101, 102, 99, 99.5),  # touches zone but closes back below level -- no confirmation
    ])
    event = find_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is None


def test_find_rejection_a_straddling_body_does_not_confirm_close_alone_is_not_enough(make_candles):
    # Regression for the whole-body rejection rule: a candle whose body
    # straddles the level (opens on the WRONG side, closes on the
    # correct one) must NOT confirm, even though its close alone would
    # satisfy the old bare-crossing check. Real case that proved this:
    # the 2026-06-11 01:00 SBR candle (O=34492.59 above a 34461.75 SELL
    # level, C=34394.63 below) -- confirmed invalid by the strategy owner
    # despite closing on the correct side.
    candles = make_candles([
        (101, 102, 99, 99.8),   # touches zone, no confirm yet
        (99.5, 108, 99, 107),   # STRADDLES: open=99.5 (wrong side, below 100), close=107 (correct side) -- must NOT confirm
    ])
    event = find_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is None


def test_find_rejection_a_fully_correct_side_body_still_confirms(make_candles):
    # The positive counterpart to the straddling-body test above -- a
    # candle whose ENTIRE body (open and close) already sits on the
    # correct side still confirms normally. Not a regression by itself,
    # but pairs with the straddling case to prove the fix distinguishes
    # the two rather than rejecting everything.
    candles = make_candles([
        (101, 102, 99, 99.8),   # touches zone, no confirm yet
        (100.5, 108, 99, 107),  # fully correct side: open=100.5 and close=107, both above 100
    ])
    event = find_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is not None
    assert event.confirmation_index == 1


def test_find_latest_rejection_returns_the_first_when_only_one_cycle_exists(make_candles):
    # Same shape as find_rejection's own basic case -- with a single
    # mitigate-then-confirm cycle, find_latest_rejection must agree with
    # find_rejection exactly.
    candles = make_candles([
        (101, 102, 99, 99.8),   # touches zone, no confirm yet
        (100.5, 108, 99, 107),  # confirms: OPEN and close both back above level 100
    ])
    event = find_latest_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is not None
    assert event.mitigation_index == 0
    assert event.confirmation_index == 1


def test_find_latest_rejection_re_arms_after_a_confirmed_cycle_and_returns_the_later_one(make_candles):
    # A POI is never "used up": after the first cycle confirms, a fresh
    # touch of the zone opens a brand new, independent cycle, and its own
    # later confirmation is what gets returned -- not the first one.
    candles = make_candles([
        (101, 102, 99, 99.8),      # 0: touches zone
        (100.5, 108, 99, 107),     # 1: confirms cycle #1 (open and close both above 100)
        (107, 108, 106, 107.5),    # 2: away from the zone, irrelevant
        (107.5, 108, 99, 99.6),    # 3: re-touches the zone -- cycle #2 begins
        (100.5, 110, 99, 109),     # 4: confirms cycle #2 (open and close both above 100)
    ])
    event = find_latest_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is not None
    assert event.mitigation_index == 3
    assert event.confirmation_index == 4


def test_find_latest_rejection_returns_none_when_no_cycle_ever_confirms(make_candles):
    candles = make_candles([
        (101, 102, 99, 99.5),  # touches zone but closes back below level -- no confirmation
    ])
    event = find_latest_rejection(
        level_price=100, direction=Direction.BUY,
        mitigation_high=100, mitigation_low=98,
        candles=candles, start_index=0,
    )
    assert event is None


# Real Volatility 75 Index candles trade in the tens of thousands with
# open/close gaps of a few points to tens of points -- FLAT_ATR's implied
# tolerance (0.1) is calibrated for the small synthetic-test scale used
# elsewhere in this file and is far too tight here.
REAL_SCALE_ATR = [None, 2000.0]


# The following two real-data cases (both from a Volatility 75 Index
# backtest) show candle2 opening back INTO candle1's body -- overlapping
# bodies, not a genuine gap in the continuing trend direction -- yet both
# passed the old abs(diff) <= tolerance check (a symmetric alignment
# band with no directional requirement). Both must now be rejected.

def test_ocl_rejected_when_candle2_opens_back_into_candle1s_body_bearish(make_candles):
    # WAT June 30 / July 1, 2026 (cache-naive 06-29/06-30). July 1 opens
    # ABOVE June 30's close (48672.66 > 48666.64) -- overlapping back
    # into June 30's body instead of gapping further down.
    candles = make_candles([
        (49204.06, 49582.51, 46987.26, 48666.64),  # bearish
        (48672.66, 48800.65, 45271.42, 46446.40),  # bearish, opens above prior close
    ])
    assert detect_ocls(candles, REAL_SCALE_ATR, TOL, TF) == []


def test_ocl_rejected_when_candle2_opens_back_into_candle1s_body_bullish(make_candles):
    # Cache-naive 06-25/06-26, 2026 -- the exact pair the analyzer used to
    # confirm the WAT June 28, 2026 daily rejection. 06-26 opens BELOW
    # 06-25's close (43431.57 < 43443.12) -- overlapping back into
    # 06-25's body instead of gapping further up.
    candles = make_candles([
        (42736.83, 44998.98, 42508.52, 43443.12),  # bullish
        (43431.57, 44308.08, 42616.43, 43764.10),  # bullish, opens below prior close
    ])
    assert detect_ocls(candles, REAL_SCALE_ATR, TOL, TF) == []


def test_mitigation_bounds_is_narrowed_to_alignment_price_for_a_raw_poi_too(make_candles):
    # A raw (never-broken) POI's zone spans BOTH of its own forming
    # candles' wicks, straddling alignment_price on either side -- the
    # far side is just as much "territory price was already in while
    # forming the level" as a flipped POI's own far zone half is, not a
    # genuine subsequent retest. The near-side bound is alignment_price
    # itself, same as for a flipped POI -- there is no raw/flipped
    # distinction in the fixed behavior.
    candles = make_candles([
        (100, 111, 99, 110),
        (110.03, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(candles, FLAT_ATR, TOL, TF)[0]
    assert poi.origin is None
    assert mitigation_bounds(poi) == (poi.zone_high, poi.alignment_price)


# The following three regression tests reproduce three real trades from a
# Volatility 75 Index backtest, reported and manually verified against the
# actual chart: in each, the analyzer flagged a "confirmed rejection" off
# a FLIPPED POI (RBS/inverse_ocl) where price never genuinely returned
# toward the level at all -- it only ever touched the STALE far half of
# the zone inherited unchanged from the pre-break raw POI (see
# mitigation_bounds's own docstring). All three trace to the same root
# cause: find_rejection/find_latest_rejection being called with the full,
# unnarrowed zone for an already-flipped POI. Real OHLC values throughout.

def test_trade_1_daily_rbs_2026_07_08_no_longer_confirms_a_spurious_same_candle_rejection(make_candles):
    # Volatility 75 Index, Daily. Resistance key level forms 2026-07-03/
    # 07-04 (alignment 50116.35), breaks up 07-07, and the analyzer
    # flagged 07-08 as a confirmed RBS rejection -- but 07-08's own low
    # (50561.09) never came anywhere near 50116.35; it only overlapped
    # the OLD zone's stale upper half (up to zone_high 51373.15).
    formation = make_candles([
        (49242.45, 51373.15, 49230.86, 50120.22),  # 2026-07-03, bullish
        (50112.48, 50892.11, 48432.32, 49418.39),  # 2026-07-04, bearish
    ])
    key_level = detect_resistance_key_levels(formation, REAL_SCALE_ATR, TOL, TF)[0]
    assert key_level.alignment_price == pytest.approx(50116.35)
    assert (key_level.zone_low, key_level.zone_high) == (48432.32, 51373.15)

    after_formation = make_candles([
        (49428.94, 50295.88, 48433.64, 49473.38),  # 07-05
        (49468.86, 50577.86, 48214.79, 49285.78),  # 07-06
        (49268.55, 51500.38, 48611.09, 51193.27),  # 07-07: breaks (close > 50116.35)
    ])
    break_event = detect_break(key_level, after_formation, start_index=100)
    assert break_event is not None
    rbs = flip_poi_after_break(break_event)
    assert rbs.type == POIType.RBS and rbs.direction == Direction.BUY

    spurious_candle = make_candles([
        (51193.01, 51594.85, 50561.09, 51439.27),  # 07-08: the flagged (wrong) rejection candle
    ])

    # The bug, made explicit: the OLD unnarrowed zone wrongly confirms.
    buggy = find_rejection(rbs.alignment_price, rbs.direction, rbs.zone_high, rbs.zone_low, spurious_candle, start_index=200)
    assert buggy is not None  # this is what the analyzer actually did, before the fix

    # The fix: narrowed to the near-side half, this candle never
    # genuinely returns to the level, so no rejection is found.
    fixed = find_rejection(rbs.alignment_price, rbs.direction, *mitigation_bounds(rbs), candles=spurious_candle, start_index=200)
    assert fixed is None


def test_inverse_ocl_no_longer_confirms_a_spurious_same_candle_rejection(make_candles):
    # Synthetic (not a real trade) -- this replaces a former regression
    # test built on a real 2025-09-15 Volatility 75 Index trade, whose own
    # "real" OCL formation candles turned out to have a -0.20 overlap
    # (invalid, not a genuine gap) once detect_ocls started requiring a
    # genuine directional gap -- see the OCL-gap-requirement fix. That
    # real pair can no longer form an OCL at all, so it can't exercise the
    # logic this test targets (mitigation_bounds/find_rejection
    # narrowing, unrelated to the gap requirement); this synthetic
    # example reproduces the same narrowing mechanism instead, with a
    # formation gap that IS valid so detect_ocls actually finds it.
    formation = make_candles([
        (100, 111, 99, 110),      # bullish
        (110.05, 121, 109, 120),  # bullish, gap of +0.05 above candle 1's close -- valid
    ])
    ocl = detect_ocls(formation, FLAT_ATR, TOL, TF)[0]
    assert ocl.alignment_price == pytest.approx(110.025)
    assert (ocl.zone_low, ocl.zone_high) == (99, 121)

    after_formation = make_candles([
        (119, 120, 90, 95),  # breaks (close < 110.025)
    ])
    break_event = detect_break(ocl, after_formation, start_index=2)
    assert break_event is not None
    inverse_ocl = flip_poi_after_break(break_event)
    assert inverse_ocl.type == POIType.INVERSE_OCL and inverse_ocl.direction == Direction.SELL

    # This candle's high (105) never reaches back up to alignment_price
    # (110.025) -- it only overlaps the OLD zone's stale lower half (down
    # to zone_low 99), a region that was already "below the level" while
    # the raw OCL was still forming, not a genuine subsequent retest.
    spurious_candle = make_candles([
        (104, 105, 95, 102),
    ])

    buggy = find_rejection(inverse_ocl.alignment_price, inverse_ocl.direction, inverse_ocl.zone_high, inverse_ocl.zone_low, spurious_candle, start_index=200)
    assert buggy is not None  # this is what the analyzer actually did, before the fix

    fixed = find_rejection(inverse_ocl.alignment_price, inverse_ocl.direction, *mitigation_bounds(inverse_ocl), candles=spurious_candle, start_index=200)
    assert fixed is None


def test_trade_3_h4_rbs_2026_06_24_no_longer_mislabeled_as_original(make_candles):
    # Volatility 75 Index, 4H. Resistance key level forms 2026-06-24
    # 00:00/04:00 (alignment 39668.215), breaks up at 16:00, and the
    # analyzer labeled the 20:00 candle a confirmed "original" rejection
    # -- but 20:00's own low (39724.08) never came back down to
    # 39668.215; it only overlapped the OLD zone's stale upper half (up
    # to zone_high 39902.14). Price never returns to this level again
    # afterward (it only rallies further), so disqualifying this
    # spurious candle is what actually opens the door for Rule C to
    # search further along, instead of "original" claiming the race by
    # a false positive before Rule C ever gets a chance to run.
    formation = make_candles([
        (39096.45, 39688.85, 38839.11, 39673.33),  # 2026-06-24 00:00, bullish
        (39663.10, 39902.14, 38962.39, 39055.53),  # 2026-06-24 04:00, bearish
    ])
    key_level = detect_resistance_key_levels(formation, REAL_SCALE_ATR, TOL, Timeframe.H4)[0]
    assert key_level.alignment_price == pytest.approx(39668.215)
    assert (key_level.zone_low, key_level.zone_high) == (38839.11, 39902.14)

    after_formation = make_candles([
        (39048.17, 39270.58, 38587.62, 39019.62),  # 08:00
        (39017.57, 39355.85, 38177.04, 38572.17),  # 12:00
        (38570.41, 40116.52, 38512.89, 40085.37),  # 16:00: breaks (close > 39668.215)
    ])
    break_event = detect_break(key_level, after_formation, start_index=100)
    assert break_event is not None
    rbs = flip_poi_after_break(break_event)

    spurious_candle = make_candles([
        (40085.70, 40827.28, 39724.08, 40827.28),  # 20:00: the flagged (wrong) "original" candle
    ])

    buggy = find_rejection(rbs.alignment_price, rbs.direction, rbs.zone_high, rbs.zone_low, spurious_candle, start_index=200)
    assert buggy is not None  # this is what the analyzer actually did, before the fix

    fixed = find_rejection(rbs.alignment_price, rbs.direction, *mitigation_bounds(rbs), candles=spurious_candle, start_index=200)
    assert fixed is None


def test_detect_invalidation_is_a_pure_sweep_for_sbr(make_candles):
    # SBR (direction SELL, i.e. resistance-now, from a broken support):
    # invalidation is a pure sweep -- wick or body, either counts -- past
    # the ORIGINAL support candles' own zone_high. There is no separate
    # body-close-through-alignment_price requirement: a sweep confirms
    # regardless of where that same candle's body ends up closing.
    formation = make_candles([
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
    ])
    poi = detect_support_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    breakout = detect_break(poi, make_candles([(99, 100, 60, 70)]), start_index=2)
    sbr = flip_poi_after_break(breakout)  # direction SELL (resistance now), alignment ~100.01, zone [90, 115]
    assert sbr.type == POIType.SBR
    assert sbr.direction == Direction.SELL

    # Closes back above alignment (102 > 100.01) but never swept (high 105 < zone_high 115) -- no invalidation.
    rebreak_only = make_candles([(95, 105, 94, 102)])
    assert detect_invalidation(sbr, rebreak_only, start_index=3) is None

    # Swept (high 120 >= zone_high 115) -- confirms immediately, even
    # though this candle's body closes BELOW alignment (98 < 100.01,
    # the "wrong" side by the old rule). new_direction fades SBR's own
    # SELL back to BUY; swing_extreme is this candle's own low (94) --
    # the fakeout trough, not the sweep's own reach (120).
    swept_with_wrong_side_close = make_candles([(95, 120, 94, 98)])
    invalidation = detect_invalidation(sbr, swept_with_wrong_side_close, start_index=3)
    assert invalidation is not None
    assert invalidation.break_index == 3
    assert invalidation.new_direction == Direction.BUY
    assert invalidation.swing_extreme == 94


def test_detect_invalidation_is_a_pure_sweep_for_rbs(make_candles):
    # Mirror of the above for RBS (direction BUY, from a broken
    # resistance): a wick poking below alignment_price without also
    # sweeping past the original candles' zone_low must NOT confirm --
    # the level itself, not just its body-close rigor, still matters.
    # But once the sweep does happen, the close is irrelevant.
    formation = make_candles([
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    breakout = detect_break(poi, make_candles([(96, 130, 95, 125)]), start_index=2)
    rbs = flip_poi_after_break(breakout)  # direction BUY (support now), alignment ~110.01, zone [90, 112]

    # Wick pokes down but stays above zone_low(90) -- no sweep, no invalidation, regardless of the close.
    no_sweep = make_candles([(125, 126, 95, 120)])
    assert detect_invalidation(rbs, no_sweep, start_index=3) is None

    # Sweeps past zone_low(90) -- confirms, fading BUY to SELL, even
    # though this candle's own close (108) sits on the "wrong" side.
    swept = make_candles([(125, 126, 85, 108)])
    invalidation = detect_invalidation(rbs, swept, start_index=3)
    assert invalidation is not None
    assert invalidation.break_index == 3
    assert invalidation.new_direction == Direction.SELL
    assert invalidation.swing_extreme == 126  # the fakeout peak (this candle's own high)


def test_detect_invalidation_accumulates_swing_extreme_across_candles(make_candles):
    formation = make_candles([
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
    ])
    poi = detect_support_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    breakout = detect_break(poi, make_candles([(99, 100, 60, 70)]), start_index=2)
    sbr = flip_poi_after_break(breakout)  # direction SELL, alignment ~100.01, zone [90, 115]

    after = make_candles([
        (95, 105, 80, 102),    # trough (80) reached here, but not yet swept (high 105 < zone_high 115) -- no confirm despite close > alignment
        (102, 120, 85, 105),   # sweeps here (120 >= 115) and closes above alignment (105 > 100.01) -- confirms, using the trough from BOTH candles
    ])
    invalidation = detect_invalidation(sbr, after, start_index=3)
    assert invalidation is not None
    assert invalidation.break_index == 4
    assert invalidation.swing_extreme == 80  # the lower of the two candles' lows (80 vs 85), not just the confirming candle's own


def test_detect_invalidation_returns_none_when_never_reached(make_candles):
    formation = make_candles([
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    poi = detect_resistance_key_levels(formation, FLAT_ATR, TOL, TF)[0]
    breakout = detect_break(poi, make_candles([(96, 130, 95, 125)]), start_index=2)
    rbs = flip_poi_after_break(breakout)

    after = make_candles([(125, 130, 111, 128)])  # low stays above 110.01, no sweep, no re-break
    assert detect_invalidation(rbs, after, start_index=3) is None
