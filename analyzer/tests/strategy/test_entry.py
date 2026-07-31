from dataclasses import replace
from datetime import datetime

import pytest

from analyzer.strategy.entry import _try_qmr_entry, derive_h1_entry, find_h1_key_level_before, has_h1_breakout, has_stopped_out
from analyzer.strategy.indicators import atr_series
from analyzer.strategy.models import Candle, Direction, EmittedSignalInfo, POITolerance, POIType, RejectionEvent, Timeframe
from analyzer.strategy.poi_detection import detect_break, detect_invalidation, detect_resistance_key_levels, flip_poi_after_break
from analyzer.strategy.state_deriver import _find_reversal_index

TOL = POITolerance(mode="atr", atr_pct=0.1, price_pct=0.000125)
FLAT = [(100, 105, 95, 100)] * 14


def test_find_h1_key_level_before_picks_nearest_prior(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (90, 105, 89, 100),
        (100.02, 106, 70, 75),
    ])
    atr_h1 = atr_series(candles, period=14)
    level = find_h1_key_level_before(Direction.BUY, candles, atr_h1, TOL, before_index=18)
    assert level is not None
    assert level.formed_index == 17


def test_find_h1_key_level_before_returns_none_when_nothing_prior(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    atr_h1 = atr_series(candles, period=14)
    assert find_h1_key_level_before(Direction.BUY, candles, atr_h1, TOL, before_index=14) is None


def test_has_stopped_out_true_when_buy_sl_touched(make_candles):
    candles = make_candles([(100, 101, 99, 100)] * 5)
    signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=105, sl_price=99.5,
        tp_price=120, emitted_at=candles[0].time, reset_at=candles[0].time,
    )
    assert has_stopped_out(signal, candles) is True


def test_has_stopped_out_false_when_never_touched(make_candles):
    candles = make_candles([(100, 101, 99, 100)] * 5)
    signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=105, sl_price=50,
        tp_price=120, emitted_at=candles[0].time, reset_at=candles[0].time,
    )
    assert has_stopped_out(signal, candles) is False


def test_has_stopped_out_misses_a_touch_inside_the_h1_candle_straddling_emission():
    # The live scheduler safety gap this regression guards against: a
    # signal emitted mid-hour (14:23), with the genuine SL touch happening
    # LATER in that same hour's remaining minutes (14:30), not before.
    # `has_stopped_out`'s own boundary check (`c.time <= emitted_at`)
    # skips a candle by its OPEN time -- the single H1 candle spanning
    # 14:00-15:00 opens at 14:00 (<= 14:23), so it's skipped WHOLESALE,
    # permanently, even though its own close (91) and low (85) reflect
    # real price action that happened after emission too. No H1
    # granularity can ever fix this: the aggregate candle can't say WHEN
    # within its hour the low occurred. This is why the live scheduler
    # now uses M5 (see the companion test below) for this exact check
    # instead, not a code change to has_stopped_out itself.
    emitted_at = datetime(2026, 1, 1, 14, 23)
    signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=200.0, emitted_at=emitted_at, reset_at=datetime(2026, 1, 1),
    )
    # Real aggregate of the M5 path in the companion test below: open of
    # the first M5 candle, high/low across all of them, close of the last.
    h1_candle = [Candle(time=datetime(2026, 1, 1, 14, 0), open=102, high=106, low=85, close=91)]

    assert has_stopped_out(signal, h1_candle) is False  # the real stop-out at 14:30 goes undetected


def test_has_stopped_out_catches_the_same_real_touch_with_m5_granularity():
    # Same real price path as the H1 test above -- the exact scenario the
    # live scheduler fix (process_pair now fetching M5 for this check,
    # not H1) is meant to catch. The pre-emission M5 candles (14:00-14:20)
    # are skipped correctly; 14:25 is checked but doesn't touch (95 > 90);
    # 14:30 genuinely touches (85 <= 90) and is correctly detected.
    emitted_at = datetime(2026, 1, 1, 14, 23)
    signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=200.0, emitted_at=emitted_at, reset_at=datetime(2026, 1, 1),
    )
    m5_rows = [
        (14, 0, 102, 104, 100, 103),
        (14, 5, 103, 105, 101, 104),
        (14, 10, 104, 106, 102, 105),
        (14, 15, 105, 106, 103, 104),
        (14, 20, 104, 105, 102, 103),
        (14, 25, 103, 104, 95, 98),   # post-emission, dips near SL but doesn't touch (95 > 90)
        (14, 30, 98, 99, 85, 90),     # post-emission -- genuinely touches SL (85 <= 90)
        (14, 35, 90, 92, 88, 91),
    ]
    m5_candles = [
        Candle(time=datetime(2026, 1, 1, h, m), open=o, high=hi, low=lo, close=c)
        for h, m, o, hi, lo, c in m5_rows
    ]

    assert has_stopped_out(signal, m5_candles) is True


def test_h1_entry_none_when_no_key_level_before_index(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(Direction.BUY, "QMR", candles, h4, TOL, 1.5, 0.1, h4_rejection_h1_index=1)
    assert result is None


def test_h1_entry_none_when_no_breakout_yet(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (100, 108, 99, 105),  # never closes beyond 110.01
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(Direction.BUY, "QMR", candles, h4, TOL, 1.5, 0.1, h4_rejection_h1_index=16)
    assert result is None


def test_h1_entry_falls_back_to_rbs_when_no_qmr_counter_trend_anchor_exists(make_candles):
    # BUY-bias day: only a resistance level (the bias-matching, PLAIN
    # type) is present -- no support level (QMR's counter-trend anchor
    # type) exists anywhere in this candle set at all, so
    # _try_qmr_entry's own search comes back empty immediately, and
    # derive_h1_entry falls through to the plain search.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout
        (120, 130, 115, 128),     # 17: stays above 110.01 -- no invalidation
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.entry_type == "RBS"
    assert result.zone_width_status == "normal_edge"
    assert result.entry_price == pytest.approx(110.01)

    atr_h1 = atr_series(candles, period=14)
    expected_buffer = 0.1 * atr_h1[-1]
    assert result.sl_price == pytest.approx(90 - expected_buffer)
    assert result.risk_reward_ratio == pytest.approx(3.0)
    assert "No valid QMR" in result.entry_model_reason


def test_h1_entry_falls_back_to_plain_when_qmr_anchor_exists_but_never_invalidates(make_candles):
    # BUY-bias day: this time a counter-trend anchor (support -> SBR)
    # DOES exist and DOES break -- _try_qmr_entry gets as far as finding
    # and breaking it -- but it never gets invalidated (price just keeps
    # falling, never sweeps back up through it), so QMR still isn't a
    # real pattern here. Must still fall back to the plain (resistance)
    # search, not return None.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level (the PLAIN, bias-matching anchor)
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: plain breakout -> RBS
        (250, 251, 199, 200),     # 17: bearish -> counter-trend anchor c1 (support, far-away price band)
        (199.98, 260, 190, 255),  # 18: bullish -> counter-trend SUPPORT_KEY_LEVEL, alignment ~199.99
        (200, 201, 150, 155),     # 19: close 155 < 199.99 -> counter-trend anchor breaks -> SBR, but then...
        (155, 156, 100, 105),     # 20: ...just keeps falling, never sweeps back up through 199.99 -- no invalidation, ever
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.entry_type == "RBS"  # the plain search, not QMR
    assert result.entry_price == pytest.approx(110.01)
    assert "No valid QMR" in result.entry_model_reason


def test_h1_entry_qmr_takes_priority_over_a_coincidentally_present_plain_structure(make_candles):
    # BUY-bias day: a genuinely valid, fully-resolving QMR pattern
    # (counter-trend support -> SBR -> invalidated) AND a separately
    # valid, fully-resolving plain structure (resistance -> RBS, matching
    # the bias directly) both exist. Both key levels form before
    # h4_rejection_h1_index, QMR's invalidation lands strictly after it,
    # and the plain structure's OWN breakout happens at/after that
    # invalidation -- the full valid window per spec. QMR must win --
    # it's tried first and returns as soon as it resolves, never even
    # reaching the plain search -- even though the plain structure is
    # completely valid on its own (confirmed below by re-running with
    # SBR_RBS preference, which correctly picks it up instead).
    candles = make_candles(FLAT + [
        (300, 311, 299, 310),      # 14: plain resistance c1 (bullish) -- far-away price band
        (310.02, 312, 290, 295),   # 15: plain resistance c2 (bearish) -> alignment ~310.01, zone [290,312]
        (110, 111, 99, 100),       # 16: counter anchor c1 (support, bearish) -- QMR's counter-trend anchor
        (99.98, 112, 90, 110),     # 17: counter anchor c2 (support, bullish) -> alignment ~99.99, zone [90,112]
        (97, 98, 75, 80),          # 18: counter anchor breakout (close 80 < 99.99) -> counter SBR
        (80, 85, 65, 70),          # 19: fakeout continuation down
        (70, 75, 60, 65),          # 20: fakeout trough (60)
        (65, 130, 61, 125),        # 21: reversal -- sweeps above zone_high(112) -- QMR invalidation confirms
        (295, 296, 285, 320),      # 22: plain structure's OWN breakout (close 320 > 310.01), at/after invalidation(21)
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=18,
    )
    assert result is not None
    assert result.entry_type == "QMR"
    assert result.entry_price == pytest.approx(99.99)
    assert result.h1_key_level.type == POIType.SUPPORT_KEY_LEVEL

    # Confirm the coincidental plain structure really was valid on its
    # own -- it's what a pair preferring SBR_RBS outright would get.
    result_plain_only = derive_h1_entry(
        Direction.BUY, "SBR_RBS", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=18,
    )
    assert result_plain_only.entry_type == "RBS"
    assert result_plain_only.entry_price == pytest.approx(310.01)


def test_h1_entry_uses_qmr_when_invalidation_present_and_preference_is_qmr(make_candles):
    # SELL-bias day. QMR's anchor search looks for the OPPOSITE type from
    # the day's bias -- a resistance level (the "left shoulder": a
    # temporary counter-trend bullish structure) -- NOT a support level,
    # which is what the plain (bias-matching) search would use instead. A
    # plain support structure also exists (far-away price band, kept
    # clear of the counter-anchor's own range) since derive_h1_entry now
    # requires this cycle's own bias-matching breakout to exist before
    # attempting QMR at all -- matching how derive_pair_state only ever
    # calls this after has_h1_breakout has already confirmed it.
    #
    # The counter-trend level breaks UP into a counter-trend RBS (itself
    # BUY), fakeout continues UP (peak 140) before reversing -- the
    # reversal candle sweeps below the original two candles' zone_low
    # (90), confirming invalidation strictly after h4_rejection_h1_index.
    # Once invalidated, it flips back to SELL -- the day's actual bias.
    # Entry sits at the key level itself (110.01), NOT at the sweep's own
    # depth (80) -- and SL sits at the fakeout peak (140) + buffer,
    # correctly ABOVE entry for a sell. The plain structure's own
    # breakout (index 22) sits at/after the QMR invalidation (21), so
    # QMR's timing window is valid.
    candles = make_candles(FLAT + [
        (35, 36, 24, 25),          # 14: plain support c1 (bearish) -- far-away price band, well below the counter anchor's own
        (25.02, 40, 20, 35),       # 15: plain support c2 (bullish) -> alignment ~25.01, zone [20,40]
        (100, 111, 99, 110),       # 16: counter anchor c1 (resistance, bullish) -- QMR's counter-trend anchor, NOT the bias-matching type
        (110.02, 112, 90, 95),     # 17: counter anchor c2 (resistance, bearish) -> alignment ~110.01, zone [90, 112]
        (113, 125, 112, 120),      # 18: close 120 > 110.01 -> breakout -> counter-trend RBS (BUY)
        (120, 135, 119, 130),      # 19: fakeout continuation up
        (130, 140, 125, 135),      # 20: fakeout peak reached here (high 140)
        (90, 136, 80, 85),         # 21: reversal -- low 80 sweeps below zone_low (90) -- invalidation confirmed, strictly after h4_rejection_h1_index(18)
        (30, 31, 10, 15),          # 22: plain structure's OWN breakout (close 15 < 25.01), at/after invalidation(21)
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.SELL, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=18,
    )
    assert result is not None
    assert result.entry_type == "QMR"
    assert result.direction == Direction.SELL  # matches the day's bias -- always true for QMR, by construction
    assert result.h1_key_level.type == POIType.RESISTANCE_KEY_LEVEL  # anchored to the counter-trend type, not support
    assert result.zone_width_status == "normal_edge"
    assert result.entry_price == pytest.approx(110.01)

    atr_h1 = atr_series(candles, period=14)
    expected_buffer = 0.1 * atr_h1[-1]
    assert result.sl_price == pytest.approx(140 + expected_buffer)  # fakeout peak, not the sweep depth (80)
    assert result.risk_reward_ratio == pytest.approx(3.0)
    assert result.tp_price < result.entry_price  # SELL: target below entry
    assert "QMR formed" in result.entry_model_reason
    assert "SELL" in result.entry_model_reason


def test_h1_entry_uses_qmr_for_the_buy_side_mirror_case(make_candles):
    # BUY-bias day -- the mirror. QMR's anchor search looks for the
    # OPPOSITE type from the bias: a support level (counter-trend
    # bearish "left shoulder"), NOT resistance. A plain resistance
    # structure also exists (far-away price band) since this cycle's own
    # bias-matching breakout is now a prerequisite for even attempting
    # QMR (see the SELL-side test above for why).
    #
    # The counter-trend level breaks DOWN into a counter-trend SBR
    # (itself SELL), fakeout continues DOWN (trough 60) before
    # reversing -- sweeps above the original two candles' zone_high
    # (112), confirming invalidation strictly after h4_rejection_h1_index.
    # Once invalidated, it flips back to BUY -- the day's actual bias.
    # Entry at the key level; SL at the fakeout trough minus buffer,
    # correctly BELOW entry for a buy. The plain structure's own
    # breakout (index 22) sits at/after the QMR invalidation (21).
    candles = make_candles(FLAT + [
        (300, 311, 299, 310),      # 14: plain resistance c1 (bullish) -- far-away price band
        (310.02, 312, 290, 295),   # 15: plain resistance c2 (bearish) -> alignment ~310.01, zone [290,312]
        (110, 111, 99, 100),       # 16: counter anchor c1 (support, bearish) -- counter-trend anchor, NOT the bias-matching type
        (99.98, 112, 90, 110),     # 17: counter anchor c2 (support, bullish) -> alignment ~99.99, zone [90, 112]
        (97, 98, 75, 80),          # 18: close 80 < 99.99 -> breakout -> counter-trend SBR (SELL)
        (80, 85, 65, 70),          # 19: fakeout continuation down
        (70, 75, 60, 65),          # 20: fakeout trough reached here (low 60)
        (65, 130, 61, 125),        # 21: reversal -- high 130 sweeps above zone_high (112) -- invalidation confirmed, strictly after h4_rejection_h1_index(18)
        (295, 296, 285, 320),      # 22: plain structure's OWN breakout (close 320 > 310.01), at/after invalidation(21)
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=18,
    )
    assert result is not None
    assert result.entry_type == "QMR"
    assert result.direction == Direction.BUY  # matches the day's bias -- always true for QMR, by construction
    assert result.h1_key_level.type == POIType.SUPPORT_KEY_LEVEL  # anchored to the counter-trend type, not resistance
    assert result.entry_price == pytest.approx(99.99)

    atr_h1 = atr_series(candles, period=14)
    expected_buffer = 0.1 * atr_h1[-1]
    assert result.sl_price == pytest.approx(60 - expected_buffer)  # fakeout trough, not the sweep depth (130)
    assert result.risk_reward_ratio == pytest.approx(3.0)
    assert result.tp_price > result.entry_price  # BUY: target above entry


def test_qmr_invalidation_before_the_4h_rejection_extreme_is_stale_and_ignored(make_candles):
    # Case A from spec: if the counter-trend level forms before or at
    # the 4H rejection extreme, its invalidation must happen strictly
    # AFTER that point to count -- an entire break-invalidate cycle that
    # completes before price has even reversed from the 4H extreme is
    # stale, unrelated noise, not a genuine pattern for this cycle.
    # Tested directly against _try_qmr_entry (both boundary parameters
    # explicit) rather than through derive_h1_entry, since constructing a
    # second, real, colliding-free plain structure just to satisfy
    # derive_h1_entry's own prerequisite adds construction noise without
    # adding coverage -- the boundary logic itself doesn't care how
    # plain_breakout_index was obtained.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: counter anchor c1 (resistance)
        (110.02, 112, 90, 95),    # 15: counter anchor c2 -> alignment ~110.01, zone [90, 112]
        (113, 125, 112, 120),     # 16: breakout -> counter-trend RBS
        (120, 135, 119, 130),     # 17: fakeout continuation
        (130, 140, 125, 135),     # 18: fakeout peak (140)
        (90, 136, 80, 85),        # 19: invalidation would confirm here -- excluded, it's BEFORE h4_rejection_h1_index(20)
        (85, 115, 91, 110),       # 20: the only candle actually inside the valid window -- low(91) stays clear of zone_low(90), no sweep
    ])
    h4 = make_candles(FLAT)
    atr_h1 = atr_series(candles, period=14)
    # h4_rejection_h1_index is already the post-reversal boundary itself
    # (see state_deriver._find_reversal_index) -- 20 here represents
    # "price reversed from the extreme as of candle 20," excluding 19.
    result = _try_qmr_entry(
        Direction.SELL, candles, h4, atr_h1, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1,
        h4_rejection_h1_index=20, plain_breakout_index=20,
    )
    assert result is None


def test_qmr_invalidation_after_this_cycles_own_breakout_is_too_late(make_candles):
    # Order-placement gating: invalidation must complete at or before
    # this cycle's own (bias-matching) 1H breakout. Same counter-anchor
    # candles as above, but plain_breakout_index is set BEFORE the
    # invalidation (19) instead of after/at it -- the valid window closes
    # before the pattern completes, so QMR is rejected even though the
    # pattern itself did eventually finish.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: counter anchor c1 (resistance)
        (110.02, 112, 90, 95),    # 15: counter anchor c2 -> alignment ~110.01, zone [90, 112]
        (113, 125, 112, 120),     # 16: breakout -> counter-trend RBS
        (120, 135, 119, 130),     # 17: fakeout continuation -- this is where the valid window closes
        (130, 140, 125, 135),     # 18: fakeout peak (140) -- already outside the valid window
        (90, 136, 80, 85),        # 19: invalidation would confirm here -- too late, outside the valid window
    ])
    h4 = make_candles(FLAT)
    atr_h1 = atr_series(candles, period=14)
    result = _try_qmr_entry(
        Direction.SELL, candles, h4, atr_h1, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1,
        h4_rejection_h1_index=15, plain_breakout_index=17,
    )
    assert result is None


def test_qmr_invalidation_completes_before_the_4h_rejection_candle_itself_closes(make_candles):
    # The precise scenario this whole timing model is built around: the
    # 4H rejection's own extreme is reached mid-candle (its first 1H
    # sub-candle), and the QMR pattern -- an entirely separate,
    # unrelated price structure -- completes on a LATER 1H sub-candle
    # that still falls within that SAME 4H candle's own span, well
    # before the 4H candle's own final sub-candle (its "close"). The
    # boundary must accept this: it's anchored to "reversed from the
    # extreme," never to "after the whole candle finished forming."
    #
    # The first 1H sub-candle also deliberately ALSO looks like a QMR
    # sweep on its own (high 220 >= the counter-anchor's zone_high 215)
    # -- proving the anchor correctly excludes it (the candle that
    # touches the extreme is not yet "after" the reversal) rather than
    # accepting this coincidental, premature match.
    h4_candles = make_candles([(90, 120, 50, 110)])  # single 4H rejection candle; low=50 is its own extreme
    confirming_h4 = h4_candles[0]

    h1_candles = make_candles(FLAT + [
        (210, 211, 199, 200),      # 14: counter-anchor formation c1 (bearish) -- unrelated price band
        (199.98, 215, 190, 205),   # 15: counter-anchor formation c2 -> alignment ~199.99, zone [190, 215]
        (205, 206, 150, 155),      # 16: counter-anchor breaks (close 155 < 199.99) -> counter-trend SBR
        (150, 220, 50, 60),        # 17: the 4H candle's OWN extreme-touching sub-candle (low 50) -- ALSO
                                   #     coincidentally sweeps the counter-anchor's zone (high 220 >= 215):
                                   #     must be excluded, not treated as the invalidation
        (60, 65, 55, 58),          # 18: genuine fakeout continuation, no sweep yet (high 65 < 215)
        (58, 220, 57, 210),        # 19: the GENUINE invalidation -- high 220 >= 215
        (210, 211, 109, 110),      # 20: represents the 4H candle's own final sub-candle ("fully closed")
    ])
    # Align the 4H candle's own time with its first 1H sub-candle (17).
    h1_index_of_extreme = len(FLAT) + 3
    confirming_h4 = replace(confirming_h4, time=h1_candles[h1_index_of_extreme].time)
    h4_candles = [confirming_h4]

    rejection = RejectionEvent(
        level_price=90, direction=Direction.BUY,
        mitigation_candle=confirming_h4, mitigation_index=0,
        confirmation_candle=confirming_h4, confirmation_index=0,
        rejection_extreme=50,
    )
    reversal_index = _find_reversal_index(h4_candles, h1_candles, rejection)
    assert reversal_index == h1_index_of_extreme + 1  # the candle right after the extreme-touch, not the extreme candle itself

    atr_h1 = atr_series(h1_candles, period=14)
    result = _try_qmr_entry(
        Direction.BUY, h1_candles, h4_candles, atr_h1, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1,
        h4_rejection_h1_index=reversal_index, plain_breakout_index=len(h1_candles) - 1,
    )
    assert result is not None
    assert result.entry_type == "QMR"
    assert result.direction == Direction.BUY
    expected_buffer = 0.1 * atr_h1[-1]
    # swing_extreme is 55 (candles 18-19's own trough) -- proof the scan
    # correctly started at candle 18, excluding candle 17's low (50)
    # even though 17 also satisfied the sweep on its own.
    assert result.sl_price == pytest.approx(55 - expected_buffer)


def test_h1_entry_ignores_qmr_when_preference_is_sbr_rbs(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
        (128, 129, 100, 105),  # QMR invalidation is present here too
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "SBR_RBS", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.entry_type == "RBS"
    assert result.entry_price == pytest.approx(110.01)
    assert "SBR_RBS" in result.entry_model_reason


def test_h1_entry_uses_midpoint_when_zone_too_wide(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=0.01, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.zone_width_status == "wide_50pct_midpoint"
    # No QMR invalidation forms here, so this falls back to the RBS entry
    # directly. The zone is entry (alignment_price ~110.01) to the far
    # edge of the two forming candles (zone_low=90 for a BUY) -- NOT the
    # full two-candle range (90 to 112) -- so the midpoint is (110.01+90)/2.
    assert result.entry_price == pytest.approx((110.01 + 90) / 2)


def test_h1_entry_rbs_zone_is_entry_to_far_edge_not_the_full_two_candle_range(make_candles):
    # Huge wicks (zone_low=20, zone_high=200 -> full range 180) but bodies
    # close together near the top of that range (alignment ~110.01), so
    # entry-to-far-edge (90.01) is much narrower than the full range. A
    # multiplier of 4.5 against this candle's ATR (~28.6) sits BETWEEN the
    # two: comfortably wide by the full-range definition (180 > 128.5) but
    # NOT wide by the correct entry-to-edge one (90.01 <= 128.5) -- proving
    # the zone check uses the narrower span, not the two-candle range.
    candles = make_candles(FLAT + [
        (100, 102, 20, 110),      # 14: bullish, huge lower wick
        (110.02, 200, 90, 95),    # 15: bearish, huge upper wick -> RESISTANCE_KEY_LEVEL, alignment ~110.01, zone [20, 200]
        (113, 210, 112, 205),     # 16: close 205 > 110.01 -> breakout
    ])
    h4 = make_candles(FLAT)
    result = derive_h1_entry(
        Direction.BUY, "SBR_RBS", candles, h4, TOL,
        zone_width_atr_multiplier=4.5, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.zone_width_status == "normal_edge"
    assert result.entry_price == pytest.approx(110.01)
    assert result.sl_price == pytest.approx(20 - 0.1 * atr_series(candles, period=14)[-1])


def test_h1_entry_blocked_after_prior_stop_out_this_reset(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ])
    h4 = make_candles(FLAT)
    prior_signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=105, sl_price=95,
        tp_price=135, emitted_at=candles[3].time, reset_at=candles[0].time,
    )
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
        last_signal_this_reset=prior_signal,
    )
    assert result is None


def test_h1_entry_includes_suggested_extended_tp_when_identifiable(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ])
    h4 = make_candles(FLAT + [
        (9000, 9500, 8900, 9400),
        (9400.02, 9600, 8000, 8500),  # SELL-direction resistance level, way beyond any floor TP here
    ])
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.suggested_extended_tp == pytest.approx(9400.01)


def test_h1_entry_suggested_extended_tp_is_none_when_not_identifiable(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ])
    h4 = make_candles(FLAT)  # no structure at all
    result = derive_h1_entry(
        Direction.BUY, "QMR", candles, h4, TOL,
        zone_width_atr_multiplier=5.0, sl_buffer_pct=0.1, h4_rejection_h1_index=16,
    )
    assert result is not None
    assert result.suggested_extended_tp is None


def test_has_h1_breakout_false_when_no_key_level_found(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    assert has_h1_breakout(Direction.BUY, candles, TOL, h4_rejection_h1_index=1) is False


def test_has_h1_breakout_false_when_not_broken_yet(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (100, 108, 99, 105),  # never closes beyond 110.01
    ])
    assert has_h1_breakout(Direction.BUY, candles, TOL, h4_rejection_h1_index=16) is False


def test_has_h1_breakout_true_independent_of_gate_or_qmr_concerns(make_candles):
    # Same candles as test_h1_entry_blocked_after_prior_stop_out_this_reset,
    # where derive_h1_entry returns None because of the stop-out gate --
    # has_h1_breakout must still correctly report True, since the
    # breakout itself did happen.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ])
    assert has_h1_breakout(Direction.BUY, candles, TOL, h4_rejection_h1_index=16) is True
