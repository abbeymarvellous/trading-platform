import pytest

from analyzer.strategy.indicators import atr_series
from analyzer.strategy.models import ALL_POI_TYPES, DayKilled, Direction, POITolerance, POIType, ReasoningTrail, RejectionEvent, Timeframe
from analyzer.strategy.poi_detection import detect_resistance_key_levels
from analyzer.strategy.state_deriver import (
    _all_raw_pois,
    _find_base_key_level,
    _find_reversal_index,
    _race_for_slot,
    _resolve_from_key_level,
    build_locked_structure_ref,
    derive_daily_bias,
    find_poi_by_identity,
    has_h4_breakout,
    resolve_h4_validation,
)

TOL = POITolerance(mode="atr", atr_pct=0.1, price_pct=0.000125)  # 10% of ATR, per spec
FLAT = [(100, 105, 95, 100)] * 14  # ATR warmup, doji, never matches any POI pattern


def _base_key_level(candles, direction, daily_rejection_h4_index, enabled_4h_pois=ALL_POI_TYPES):
    """Cycle 1's own anchor, as `resolve_h4_validation`'s real callers
    (`derive_pair_state`/`_discover_h4_chain`) would find it before ever
    calling `_resolve_from_key_level`/`resolve_h4_validation` -- since
    neither of those functions performs this discovery itself anymore."""
    atr = atr_series(candles, period=14)
    return _find_base_key_level(candles, atr, TOL, direction, daily_rejection_h4_index, enabled_4h_pois)


def test_daily_bias_none_when_no_rejection(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    assert derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None


def test_daily_bias_detects_a_rejection(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),     # 14: bullish
        (110.02, 112, 90, 95),   # 15: bearish -> resistance key level, alignment ~110.01
        (95, 113, 94, 90),       # 16: touches zone and closes back below -> rejection confirmed
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.type == POIType.RESISTANCE_KEY_LEVEL
    assert result.poi.direction == Direction.SELL
    assert result.rejection.confirmation_index == 16


def test_daily_bias_finds_a_fresh_rejection_today_even_when_an_older_one_exists(make_candles):
    # Rejection #1 (index 16) is stale by the time index 19 is "today" --
    # it must never be reachable. Rejection #2, off a completely
    # different, later-forming key level, confirms exactly on today's
    # (the last) candle, so it's the only thing that can win.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15: resistance key level #1, alignment ~110.01
        (95, 113, 94, 90),        # 16: rejection #1 confirms here (stale, not today)
        (90, 105, 89, 100),       # 17: bullish
        (100.02, 106, 70, 75),    # 18: bearish -> resistance key level #2, alignment ~100.01
        (75, 105, 74, 80),        # 19: today -- rejection #2 confirms here
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.formed_index == 18
    assert result.rejection.confirmation_index == 19


def test_daily_bias_ignores_a_rejection_that_confirmed_on_an_earlier_day(make_candles):
    # Same rejection as above (index 16), but nothing valid happens on
    # the actual last candle (17) -- under the old "latest confirmed
    # anywhere in the window" rule this would still have returned a
    # result; under "today only" it must return None.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15: resistance key level, alignment ~110.01
        (95, 113, 94, 90),        # 16: rejection confirms here (not today)
        (70, 72, 65, 68),         # 17: today -- well clear of the zone, no mitigation, nothing confirms
    ])
    assert derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None


def test_daily_bias_allows_a_second_independent_mitigation_when_no_break_ever_occurred(make_candles):
    # The same key level rejects once (stale, index 16), price moves well
    # clear of the zone with no break in either direction (index 17), then
    # a fresh, independent touch-and-reject cycle confirms a SECOND time
    # on today's candle (index 18). A POI is never "used up" by its first
    # rejection -- as long as it never actually broke in between.
    #
    # This replaces a former version of this test whose own fixture (a
    # candle closing at 114 against a 110.01 alignment, in between the two
    # cycles) was itself a genuine detect_break trigger -- the same
    # mechanism that flips a raw key level into RBS/SBR -- which should
    # have ended this level's SELL eligibility right there, not been
    # treated as a mere "wrong-side touch" to tolerate. See
    # test_daily_bias_none_after_a_genuine_break_even_though_a_later_close_would_have_confirmed
    # for that corrected case, and _invalidation_bound's own docstring for
    # why this now applies uniformly to every raw POI type, not just OCL.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15: key level, alignment ~110.01, zone [90,112]
        (78, 113, 77, 90),        # 16: mitigates AND confirms in the same candle -- rejection #1 (stale)
        (70, 72, 65, 68),         # 17: well clear of the zone -- no touch, no break, nothing happens
        (78, 113, 77, 90),        # 18: today -- mitigates AND confirms again, a second independent cycle
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.type == POIType.RESISTANCE_KEY_LEVEL
    assert result.poi.formed_index == 15
    assert result.rejection.mitigation_index == 18
    assert result.rejection.confirmation_index == 18


def test_daily_bias_none_after_a_genuine_break_even_though_a_later_close_would_have_confirmed(make_candles):
    # Real Volatility 75 Index case, 2026-06-18 (WAT dates; see
    # candle_construction.py for the cache-naive -> WAT convention).
    # Resistance key level forms 06-14/06-15 (alignment 37881.92), breaks
    # UP on 06-16 (close 39573.28 > 37881.92 -- a genuine detect_break
    # trigger, the exact same mechanism that flips it into RBS), stays
    # above on 06-17, then dips back and closes at 37408.24 on 06-18 --
    # below the old alignment price. Under the pre-fix bug, the raw
    # resistance_key_level was never bounded by this break at all and
    # still "confirmed" a SELL rejection on 06-18. It shouldn't: the level
    # had already become RBS three days earlier, and the RBS reading
    # itself never produces a valid BUY rejection here either (06-17
    # never dips into its own narrowed zone, and 06-18's close stays
    # below the level, not above). So 06-18 must produce NO daily bias at
    # all -- not a fallback to the stale, already-broken raw reading.
    candles = make_candles(FLAT + [
        (37713.38, 39541.31, 37346.70, 37880.33),  # 14 (WAT 06-14)
        (37883.51, 38191.46, 36078.38, 36125.68),  # 15 (WAT 06-15): resistance key level, alignment 37881.92
        (36125.76, 40870.38, 35970.83, 39573.28),  # 16 (WAT 06-16): breaks up (close > 37881.92)
        (39580.57, 40859.74, 38222.58, 38566.82),  # 17 (WAT 06-17): stays above
        (38578.14, 38738.59, 36983.43, 37408.24),  # 18 (WAT 06-18, today): closes back below 37881.92
    ])
    assert derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None


def test_daily_bias_rbs_killed_by_a_wrong_direction_close_never_confirms_again(make_candles):
    # Real Volatility 75 Index case (WAT dates). Resistance key level
    # forms 2026-05-05/05-06 (alignment 37007.885), breaks up 2026-06-13
    # -> RBS. Its very next candle, 2026-06-15, body-closes BACK BELOW
    # 37007.885 (36125.68 < 37007.885) -- per the Daily-stage-specific
    # rule (locked in by the strategy owner), ANY later close through an
    # RBS/SBR's own level in the original direction kills it permanently,
    # even though 06-15 doesn't itself look like an attempted rejection
    # (it's simply "not yet confirmed" from a BUY perspective). Under the
    # pre-fix bug, RBS/SBR were never bounded by this at all (only raw
    # OCL/key-level types were), so 06-16 wrongly "confirmed" a BUY
    # rejection (39573.28 > 37007.885), and 06-18 wrongly confirmed a
    # SECOND, independent one. Neither should ever have been reachable:
    # the RBS was already dead as of 06-15.
    candles = make_candles(FLAT + [
        (35858.92, 38209.5, 35677.16, 37009.08),   # 14 (WAT 05-05): resistance key level formation candle 1
        (37006.69, 37554.89, 35026.74, 36147.63),  # 15 (WAT 05-06): formation candle 2, alignment 37007.885
        (36440.98, 37882.15, 36077.9, 37714.17),   # 16 (WAT 06-13): breaks up (close > 37007.885) -> RBS
        (37883.51, 38191.46, 36078.38, 36125.68),  # 17 (WAT 06-15): closes BACK BELOW 37007.885 -- kills the RBS
        (36125.76, 40870.38, 35970.83, 39573.28),  # 18 (WAT 06-16): would have "confirmed" BUY under the old code
        (39580.57, 40859.74, 38222.58, 38566.82),  # 19 (WAT 06-17)
        (38578.14, 38738.59, 36983.43, 37408.24),  # 20 (WAT 06-18): would have "confirmed" BUY under the old code
    ])
    assert derive_daily_bias(candles[:18], TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None  # 06-16
    assert derive_daily_bias(candles[:21], TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None  # 06-18


def test_daily_bias_sbr_killed_by_a_wrong_direction_close_never_confirms_again(make_candles):
    # Real Volatility 75 Index case (WAT dates), the SBR-side mirror of
    # the RBS test above -- verified independently against real data, not
    # assumed correct by symmetry. Support key level forms 2026-04-30/
    # 05-01 (alignment 33937.46), breaks down 2026-05-08 -> SBR. Its very
    # next candle, 2026-05-09, body-closes BACK ABOVE 33937.46 (34257.34 >
    # 33937.46) -- per the same Daily-stage rule, this kills the SBR
    # permanently. Under the pre-fix bug, an unbounded search over the
    # real full D1 history finds this exact SBR wrongly "confirming" a
    # SELL rejection on 2026-06-08 (close 33708.54 < 33937.46) -- more
    # than a month after it should have already been dead. (In the real
    # data, that date still ends up with a SELL bias, but off a
    # completely different, still-valid resistance_key_level formed
    # 05-09/05-10 -- confirming the fix changes WHICH structure produces
    # the bias, not merely suppressing one in isolation.)
    candles = make_candles(FLAT + [
        (36318.58, 36532.08, 33780.48, 33940.30),  # 14 (WAT 04-30): support key level formation candle 1
        (33934.62, 36502.69, 33631.41, 35894.52),  # 15 (WAT 05-01): formation candle 2, alignment 33937.46
        (34277.26, 34780.34, 32743.09, 33737.20),  # 16 (WAT 05-08): breaks down (close < 33937.46) -> SBR
        (33742.25, 35220.95, 33632.58, 34257.34),  # 17 (WAT 05-09): closes BACK ABOVE 33937.46 -- kills the SBR
        (33497.73, 35292.73, 33357.15, 33708.54),  # 18 (WAT 06-08): would have wrongly confirmed SELL under the old code
    ])
    assert derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES) is None


def test_daily_bias_ocl_invalidated_by_an_opposite_direction_close_produces_no_bias(make_candles):
    # Regression test for the real Volatility 75 Index / 2026-07-02 case:
    # a bullish OCL (formed 2026-06-28/06-29, alignment 47810.6) produces
    # a complete, valid BUY rejection once (analogous to 06-30 here,
    # index 16), then a LATER candle body-closes below its alignment
    # (2026-07-01, index 17) -- the exact, magnitude-agnostic Inverse OCL
    # trigger. A candle after that (2026-07-02, index 18) mitigates the
    # zone again and closes back above alignment -- under the pre-fix
    # bug, this was wrongly treated as ANOTHER valid BUY confirmation for
    # the original (already-inverted) orientation. It must not be: the
    # OCL's BUY orientation is no longer eligible from index 17 onward,
    # and (per the companion test below) only ITS OWN flipped, bearish
    # orientation could confirm anything from there -- which candle 18
    # itself does not do (it closes back UP, not down), so no valid daily
    # bias exists for "today" at all.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: bullish -> OCL c1
        (110.02, 130, 105, 125),  # 15: bullish -> OCL c2, alignment ~110.01, direction BUY
        (105, 115, 100, 112),     # 16: mitigate+confirm same-candle -> BUY rejection #1 (like 06-30)
        (112, 113, 95, 105),      # 17: closes 105 < 110.01 -- Inverse OCL trigger (like 07-01)
        (105, 130, 100, 120),     # 18 (today): mitigates again, closes 120 > 110.01 -- would have
                                   #      confirmed under the pre-fix bug; must NOT now (like 07-02)
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is None


def test_daily_bias_genuine_inverse_ocl_resolves_as_a_new_bearish_candidate(make_candles):
    # The companion case: once a bullish OCL is genuinely broken (an
    # opposite-direction body-close), the resulting Inverse OCL is a
    # real, valid candidate for ITS OWN (opposite) direction -- the fix
    # only bounds the ORIGINAL orientation's eligibility, it does not
    # suppress the flip itself, which is the whole point of Inverse OCL
    # existing as a type at all.
    #
    # The Inverse OCL's own rejection is a same-candle mitigate+confirm --
    # since the Daily stage now bounds flipped types too (see
    # _invalidation_bound's own docstring on bound_flipped_types), a
    # genuinely multi-candle cycle would trip its own "closed back through
    # the wrong way" kill one candle early, the same way a raw POI's does.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: bullish -> OCL c1
        (110.02, 130, 105, 125),  # 15: bullish -> OCL c2, alignment ~110.01, direction BUY
        (112, 113, 95, 105),      # 16: closes 105 < 110.01 -> breaks, flips to Inverse OCL (SELL, alignment 110.01)
        (108, 120, 95, 100),      # 17 (today): mitigates, open AND close both back below 110.01, same candle -> Inverse OCL SELL rejection confirms
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.type == POIType.INVERSE_OCL
    assert result.poi.direction == Direction.SELL
    assert result.poi.formed_index == 16
    assert result.rejection.confirmation_index == 17


def test_daily_bias_considers_a_broken_support_key_level_as_a_bearish_candidate(make_candles):
    # A bearish bias's eligible set is 4 types, not 3: bearish OCL,
    # inverse-of-bullish-OCL, SBR, and resistance key level -- SBR
    # specifically requires detecting a broken SUPPORT key level (a raw
    # type that would otherwise only ever feed a BULLISH bias) and
    # watching ITS OWN post-flip rejection. This never existed before --
    # derive_daily_bias used to only look at the 3 raw, unbroken types.
    #
    # Same-candle mitigate+confirm for the same reason as the Inverse OCL
    # test above.
    candles = make_candles(FLAT + [
        (110, 111, 99, 100),      # 14: bearish
        (100.02, 108, 99, 106),   # 15: bullish -> support key level, alignment ~100.01, zone [99,111]
        (95, 96, 85, 90),         # 16: breaks the support level (close 90 < 100.01) -> flips to SBR (SELL)
        (80, 105, 79, 96),        # 17 (today): mitigates AND closes back below 100.01, same candle -> the SBR's own rejection confirms
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.type == POIType.SBR
    assert result.poi.direction == Direction.SELL
    assert result.rejection.confirmation_index == 17


def test_daily_bias_tiebreaks_by_most_recently_formed_poi_when_multiple_valid_today(make_candles):
    # Two independent resistance key levels, both still un-mitigated
    # going into today; one wide candle mitigates and confirms BOTH at
    # once. The more recently formed one (B) wins.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15: A -- resistance key level, alignment ~110.01, zone [90,112]
        (58, 72, 57, 70),         # 16: bullish, unrelated to A
        (70.02, 71, 40, 50),      # 17: bearish -> B -- resistance key level, alignment ~70.01, zone [40,72]
        (65, 115, 35, 50),        # 18: today -- wide enough to mitigate+confirm both A and B at once; open (65) also below BOTH levels so the whole body clears B's own (lower) level too
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.poi.formed_index == 17


def test_daily_bias_respects_lookback_window(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level formed here
        (110.02, 112, 90, 95),    # 15
        (95, 113, 94, 90),        # 16: would confirm rejection
    ])
    # lookback of 1 candle means the cutoff is index len-1 == 16, which is
    # after the level formed at index 15 -- so it's excluded and there's
    # nothing left to find a rejection for.
    assert derive_daily_bias(candles, TOL, lookback_candles=1, enabled_daily_pois=ALL_POI_TYPES) is None


def test_daily_bias_ignores_a_disabled_poi_type_even_when_it_would_otherwise_win(make_candles):
    # Same candles as test_daily_bias_detects_a_rejection, where the
    # resistance key level wins outright. With resistance_key_level
    # disabled, it must never be generated as a candidate at all.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (95, 113, 94, 90),
    ])
    enabled_without_resistance = ALL_POI_TYPES - {POIType.RESISTANCE_KEY_LEVEL}
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=enabled_without_resistance)
    assert result is None


def test_h4_validation_none_when_no_breakout_yet(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (100, 108, 99, 105),      # 16: never closes beyond 110.01
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is None


def test_h4_validation_original_path(make_candles):
    # "Original" -- given the sweep-precedence rule, mitigating-but-not-
    # yet-confirmed is now always equivalent to the in-zone trigger (any
    # candle whose wick reaches the zone and whose body DOESN'T confirm
    # must have closed on the wrong side of the level, which -- given no
    # sweep -- is exactly "in zone"). So a clean, multi-candle "still
    # pending" Original no longer exists; it can only resolve on the same
    # candle that first mitigates.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout (close > 110.01) -> anchor (RBS)
        (118, 119, 95, 115),      # 17: touches the zone [90,112] AND closes back above 110.01, same candle
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "original"
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.direction == Direction.BUY
    assert result.rejection.confirmation_index == 17


def test_h4_validation_original_wins_despite_a_later_in_zone_excursion(make_candles):
    # Original resolves outright on the first mitigate+confirm candle; a
    # LATER close back through the level (what would, on its own, be an
    # in-zone trigger) is irrelevant -- the anchor's fate is already
    # sealed by then.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor
        (118, 119, 95, 115),      # 17: original resolves here (same-candle mitigate+confirm)
        (115, 116, 89, 95),       # 18: a later close back through the level -- irrelevant, already resolved
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "original"
    assert result.rejection.confirmation_index == 17


def test_h4_validation_in_zone_recovered_when_anchor_eventually_rejects_off_its_own_level(make_candles):
    # The corrected middle case: a body closes back through the level
    # without ever sweeping past the far edge (zone_high here, since the
    # anchor is BUY-direction/RBS) -- "in zone," not a re-break that kills
    # the day. The anchor's own later close back above the level wins the
    # race (no nested candidate exists to contest it).
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90,112]
        (118, 119, 95, 105),      # 17: in-zone trigger -- closes 105 < 110.01, low=95 stays above zone_low(90), no sweep
        (110.5, 115, 104, 112),   # 18: anchor recovers -- open AND close both back above 110.01
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "in_zone_recovered"
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.direction == Direction.BUY
    assert result.rejection.confirmation_index == 18


def test_h4_validation_in_zone_nested_candidate_wins_the_race(make_candles):
    # Once in-zone, a nested POI -- positioned between the level and the
    # far edge, regardless of when it formed -- races the anchor's own
    # eventual recovery. Here the nested candidate confirms first.
    #
    # The nested candidate's own rejection is a same-candle mitigate+
    # confirm (rather than a separate "touch, then confirm later" pair) --
    # see _invalidation_bound's own docstring on why a raw POI's "not
    # confirmed yet" close and its own break trigger are the same
    # condition (close on the non-confirming side), so a genuinely
    # multi-candle cycle for a raw key level always trips its own break
    # bound one candle early.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor, zone [90,112]
        (118, 119, 95, 105),      # 17: in-zone trigger
        (94, 96, 92, 93),         # 18: bearish, unrelated, sits within [90,110.01]
        (93.02, 108, 92, 107),    # 19: bullish -> nested support key level, alignment ~93.01 -- inside [90,110.01]
        (107, 108, 91, 106),      # 20: dips into the nested zone AND closes back above 93.01, same candle -> nested rejection confirms
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "in_zone_nested"
    assert result.active_poi.type == POIType.SUPPORT_KEY_LEVEL
    assert result.active_poi.formed_index == 19
    assert result.rejection.confirmation_index == 20


def test_h4_validation_nested_race_never_credits_a_rejection_confirmed_before_the_anchor_broke(make_candles):
    # Regression test for the real Volatility 75 Index 2026-06-04 bug:
    # a later cycle wrongly reached back and reused an EARLIER structure's
    # own rejection candle, confirming chronologically BEFORE that later
    # cycle's own anchor had even broken. Root cause: the nested-candidate
    # branch computed its own search_start as `candidate.formed_index + 1`
    # (unclamped) instead of clamping to `max(candidate.formed_index + 1,
    # scan_start)` via `_candidate_pois_beyond` (see _resolve_from_key_level's
    # own comment on this fix).
    #
    # Reproduced directly: a nested support key level forms (17) and has
    # its own complete, clean mitigate+confirm (18) -- entirely BEFORE the
    # anchor even breaks (19). If the old, unclamped code ran, that stale
    # confirmation at 18 would be wrongly credited as this anchor's own
    # "nested" winner. With the fix, the nested search only starts once
    # the anchor has entered "in zone" (here, clamped to 20) -- so index
    # 18's confirmation is invisible to it, and the SAME candidate must
    # genuinely re-mitigate and re-confirm again, later (22), to win.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: anchor c1
        (110.02, 112, 90, 95),    # 15: anchor c2 -> resistance key level, alignment ~110.01, zone [90,112]
        (100, 102, 93, 94),       # 16: nested c1
        (94.02, 108, 92, 107),    # 17: nested c2 -> support key level, alignment ~94.01, zone [92,108]
        (99, 100, 93, 96),        # 18: STALE mitigate+confirm of the nested candidate -- BEFORE the anchor even breaks
        (113, 125, 112, 120),     # 19: anchor's own breakout (close 120 > 110.01)
        (130, 131, 95, 105),      # 20: in-zone trigger (close 105 < 110.01, low=95 stays above zone_low(90), no sweep)
        (135, 140, 120, 130),     # 21: anchor runs away, clear of both zones -- no recovery, no re-mitigation
        (95, 96, 93, 95.5),       # 22: FRESH mitigate+confirm of the nested candidate, the genuine winner
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "in_zone_nested"
    assert result.active_poi.type == POIType.SUPPORT_KEY_LEVEL
    assert result.active_poi.formed_index == 17
    assert result.rejection.confirmation_index == 22  # not 18 -- the stale, pre-anchor-break confirmation


def test_h4_validation_ignores_a_disabled_poi_type_in_the_nested_race_too(make_candles):
    # Identical candles to test_h4_validation_in_zone_nested_candidate_wins_the_race,
    # where the nested support key level at 19 wins outright. With
    # SUPPORT_KEY_LEVEL disabled, that same candidate must never even be
    # considered -- proving the enabled_4h_pois filter applies to the
    # nested-race search specifically, not just Rule C's broad search.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor, zone [90,112]
        (118, 119, 95, 105),      # 17: in-zone trigger
        (94, 96, 92, 93),         # 18
        (93.02, 108, 92, 107),    # 19: would be a nested support key level, but disabled here
        (107, 108, 91, 106),      # 20
    ])
    enabled_without_support = ALL_POI_TYPES - {POIType.SUPPORT_KEY_LEVEL}
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16, enabled_without_support)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, enabled_without_support, daily_rejection_h4_index=16)
    assert result is None


def test_h4_validation_day_killed_when_price_sweeps_past_the_zone(make_candles):
    # Full invalidation -- a wick sweeps past the anchor's own far edge --
    # kills the day outright, regardless of what the same candle's body
    # goes on to do.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor, zone [90,112]
        (105, 106, 60, 65),       # 17: wick sweeps past zone_low(90) -- day-killed, regardless of the close
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert isinstance(result, DayKilled)
    assert result.invalidated_index == 17


def test_h4_validation_rule_c_shifted_when_anchor_never_returns(make_candles):
    # The fresh candidate's own rejection is a same-candle mitigate+
    # confirm -- see the in_zone_nested test above for why a genuinely
    # multi-candle cycle now trips a raw key level's own break bound one
    # candle early.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90, 112]
        (130, 135, 119, 125),     # 17: runs away, low stays above 112 -- never mitigates
        (130, 131, 119, 120),     # 18: bearish, still above 112
        (120.02, 141, 119, 140),  # 19: bullish -> fresh support key level, alignment ~120.01
        (140, 141, 115, 130),     # 20: dips into the fresh zone AND closes back above 120.01, same candle -> fresh rejection confirmed
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "rule_c_shifted"
    assert result.active_poi.type == POIType.SUPPORT_KEY_LEVEL
    assert result.active_poi.formed_index == 19
    assert result.rejection.confirmation_index == 20


def test_h4_validation_rule_b_shifted_when_a_newer_independent_level_resolves_later(make_candles):
    # Key level A resolves cleanly (original, same-candle) at index 17.
    # Key level B forms later, far away in price so its own zone can
    # never overlap A's, and resolves (also original, same-candle) at a
    # later index -- winning Rule B on recency alone.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: key level A, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout A -> anchor_A, zone [90,112]
        (118, 119, 95, 115),      # 17: A resolves here (original, same-candle mitigate+confirm)
        (480, 500, 479, 495),     # 18: bullish, far away in price -- forms key level B with next candle
        (495.02, 496, 400, 405),  # 19: bearish -> key level B, alignment ~495.01, zone kept far from A's [90,112]
        (405, 520, 404, 515),     # 20: breakout of B (close 515 > 495.01) -> anchor_B, zone [400,520]
        (515, 516, 405, 510),     # 21: touches zone [400,520] AND closes 510 > 495.01, same candle -> B resolves (original)
    ])
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = resolve_h4_validation(
        Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES,
        key_level=key_level,
    )
    assert result is not None
    assert result.path == "rule_b_shifted"
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.alignment_price == pytest.approx(495.01)
    # A newer, different candidate (not a same-POI repeat) becomes the
    # new active_poi -- but key_level stays the SLOT'S OWN stable
    # identity (the raw pre-break anchor `key_level` was originally
    # called with, alignment ~110.01), never collapsing to match
    # active_poi just because Rule B superseded it. This is what keeps
    # reasoning.h4_breakout_level meaningfully distinct from "whichever
    # structure most recently confirmed" for cycle 1's own tracked slot.
    assert result.key_level is key_level
    assert result.key_level.alignment_price == pytest.approx(110.01)
    assert result.active_poi is not result.key_level
    assert result.active_poi.formed_index == 20  # the flipped RBS's OWN formed_index -- its break candle's index
    assert result.rejection.confirmation_index == 21


def test_h4_validation_locked_structure_stays_raced_not_reverted_to_the_base_anchor(make_candles):
    # Regression test for a real bug this session's own Rule-B-reachability
    # fix surfaced: an earlier version of resolve_h4_validation's lock
    # path (`if has_own_signal: return base`) unconditionally reverted to
    # the anchor's own un-raced natural resolution once locked --
    # discarding whatever Rule B had actually raced to by lock time. This
    # never corrupted the already-dispatched trade's own entry/SL/TP
    # (those are frozen separately, via the ledger's EmittedSignalInfo),
    # but it DID corrupt every subsequent report of `h4_resolution` for
    # that slot, and (via `derive_pair_cycles`'s own `_next_chain_candidate`
    # floor, which reads that same reported confirmation_index) could
    # corrupt the floor used to discover the NEXT cycle in the chain.
    #
    # Same candles as test_h4_validation_rule_b_shifted_when_a_newer_independent_level_resolves_later
    # -- structurally identical to the real Volatility 75 Index
    # 2026-06-03/06-05 case this bug was actually caught on: a base
    # anchor (there: resistance_key_level@2026-06-03 17:00, an RBS)
    # resolves cleanly on its own, then a genuinely different, later-
    # forming, later-confirming candidate (there: an OCL) supersedes it
    # via Rule B (there: confirming 06-04 17:00, with the slot's own 1H
    # entry actually dispatched off the OCL at 06-05 01:00, locking the
    # slot starting 06-05 02:00) -- key level A resolves original at 17,
    # key level B (a genuinely different, later-forming, later-confirming
    # structure) supersedes it via Rule B at 21.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: key level A, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout A -> anchor_A, zone [90,112]
        (118, 119, 95, 115),      # 17: A resolves here (original, same-candle mitigate+confirm)
        (480, 500, 479, 495),     # 18: bullish, far away in price -- forms key level B with next candle
        (495.02, 496, 400, 405),  # 19: bearish -> key level B, alignment ~495.01
        (405, 520, 404, 515),     # 20: breakout of B (close 515 > 495.01) -> anchor_B, zone [400,520]
        (515, 516, 405, 510),     # 21: touches zone [400,520] AND closes 510 > 495.01, same candle -> B resolves, superseding A via Rule B
        (500, 501, 480, 490),     # 22: quiet, well clear of both A's and B's zones -- nothing else happens after the lock
    ])
    key_level = _base_key_level(candles, Direction.BUY, 16)

    # First, confirm the live (still-racing) view: B has already
    # superseded A by the time this candle exists -- this is the
    # "05:00 -> 06-05 01:00" unlocked window in the real case, where the
    # slot's own dispatched entry was actually derived from B/OCL.
    live = resolve_h4_validation(
        Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES,
        key_level=key_level,
    )
    assert live.path == "rule_b_shifted"
    assert live.active_poi.alignment_price == pytest.approx(495.01)

    # Now lock the slot to EXACTLY the structure `live` won with -- built
    # from the winning POI's own identity and its own rejection's
    # confirmation time (build_locked_structure_ref, what a real dispatch
    # site persists), NOT a re-derivable timestamp (the earlier,
    # abandoned approach -- see LockedStructureRef's own docstring for
    # why that could never be made fully deterministic). Every
    # h4_candles view from the SAME instant B confirms onward (no extra
    # "next candle" needed to prove closure, unlike the old approach)
    # must report the IDENTICAL structure, never reverting to A's own
    # un-raced original resolution.
    locked_structure = build_locked_structure_ref(live)
    for h4_candles in (candles[:22], candles[:23], candles):
        locked = resolve_h4_validation(
            Direction.BUY, h4_candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES,
            key_level=key_level, locked_structure=locked_structure,
        )
        assert locked is not None
        assert locked.path == "rule_b_shifted"
        assert locked.active_poi.alignment_price == pytest.approx(495.01)
        assert locked.rejection.confirmation_index == 21
        # The frozen structure is IDENTICAL to what the still-racing view
        # already found -- locking doesn't change WHAT is reported, only
        # that it stops changing further.
        assert locked.active_poi.alignment_price == live.active_poi.alignment_price
        assert locked.rejection.confirmation_index == live.rejection.confirmation_index
        # Regression for a SECOND real bug this session's own fix
        # surfaced: key_level must stay A's own raw pre-break anchor
        # (alignment ~110.01) -- the tracked slot's own stable identity
        # -- even once locked onto B's own structure as active_poi.
        # Collapsing key_level to match active_poi here would silently
        # make A's own identity (h4_breakout_level=110.01 in the real
        # case) unreportable the instant Rule B superseded it -- exactly
        # what the real Volatility 75 Index backtest showed happening to
        # resistance_key_level@2026-06-03 17:00's own 29469.94.
        assert locked.key_level is key_level
        assert locked.key_level.alignment_price == pytest.approx(110.01)
        assert locked.key_level is not locked.active_poi


def test_reporting_fields_stay_unambiguous_when_key_level_and_active_poi_diverge(make_candles):
    # Regression test using the EXACT real Volatility 75 Index
    # 2026-06-03/06-04 candles (traced fresh, not approximated): the
    # daily bias's own base anchor is a resistance_key_level, alignment
    # 29469.94, which resolves "original" on its own (breaks, then
    # mitigates+confirms same-candle) -- but a genuinely different,
    # later-forming bullish OCL (alignment 29570.375, formed from the
    # SAME two candles that were the anchor's own break and rejection)
    # goes on to confirm even later and wins Rule B.
    #
    # This is the exact case a live backtest surfaced a real reporting
    # bug on: h4_breakout_level (key_level) correctly showed 29469.94,
    # but h4_rejection_path ("rule_b_shifted") describes active_poi's
    # (the OCL's) own journey, not 29469.94's -- printed side by side
    # with no way to tell they refer to different structures, it reads
    # as if 29469.94 itself resolved via Rule B, when it actually
    # resolved "original" and was never superseded from ITS OWN
    # perspective; a completely different structure is what got
    # substituted in as the thing actually traded. h4_active_poi_level
    # exists specifically to make this unambiguous -- see
    # ReasoningTrail's own docstring on all three fields.
    candles = make_candles([(29000, 29050, 28950, 29000)] * 14 + [
        (29090.26, 29572.63, 28850.03, 29471.45),   # 14: anchor c1
        (29468.43, 29584.01, 28765.08, 28991.05),   # 15: anchor c2 -> resistance_key_level, alignment 29469.94
        (29039.07, 29827.62, 29038.60, 29567.94),   # 16: anchor's own break candle -- ALSO the OCL's own c1
        (29572.81, 30127.57, 29220.92, 30119.54),   # 17: anchor's own rejection (same-candle, path=original) -- ALSO the OCL's own c2, alignment 29570.375
        (30192.35, 30489.47, 29494.22, 29963.02),   # 18: the OCL's own rejection (same-candle) -- wins Rule B, confirming later than the anchor's own 17
    ])
    direction = Direction.BUY
    daily_rejection_h4_index = 16

    key_level = _base_key_level(candles, direction, daily_rejection_h4_index)
    assert key_level.type == POIType.RESISTANCE_KEY_LEVEL
    assert key_level.alignment_price == pytest.approx(29469.94)

    base = _resolve_from_key_level(
        key_level, candles, atr_series(candles, period=14), TOL, direction, ALL_POI_TYPES, daily_rejection_h4_index,
    )
    assert base.path == "original"
    assert base.active_poi.alignment_price == pytest.approx(29469.94)  # matches key_level -- not yet superseded

    final = _race_for_slot(
        base, True, candles, atr_series(candles, period=14), TOL, direction, daily_rejection_h4_index, ALL_POI_TYPES,
    )
    assert final.path == "rule_b_shifted"
    assert final.key_level.alignment_price == pytest.approx(29469.94)
    assert final.active_poi.type == POIType.OCL
    assert final.active_poi.alignment_price == pytest.approx(29570.375)
    assert final.key_level.alignment_price != final.active_poi.alignment_price

    # Exactly mirrors derive_pair_state's own three-line reasoning
    # assignment (state_deriver.py) -- proving the reporting layer
    # itself, not just the underlying H4Resolution, keeps these
    # unambiguous: h4_breakout_level and h4_active_poi_level name two
    # DIFFERENT structures, and h4_rejection_path describes ONLY the
    # second one.
    reasoning = ReasoningTrail()
    reasoning.h4_breakout_level = final.key_level.alignment_price
    reasoning.h4_active_poi_level = final.active_poi.alignment_price
    reasoning.h4_rejection_path = final.path

    assert reasoning.h4_breakout_level == pytest.approx(29469.94)
    assert reasoning.h4_active_poi_level == pytest.approx(29570.375)
    assert reasoning.h4_rejection_path == "rule_b_shifted"
    assert reasoning.h4_breakout_level != reasoning.h4_active_poi_level


def test_h4_validation_rule_b_shifted_by_a_repeat_rejection_off_the_same_poi(make_candles):
    # Rule B doesn't require a different/independent POI -- a POI is
    # never "used up" by its own rejection. The anchor resolves cleanly
    # (original, same-candle) at 17, runs away, then re-touches its OWN
    # zone and rejects a second, independent time at 20 -- a later,
    # more-recent rejection off the EXACT SAME structure.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor, zone [90,112]
        (118, 119, 95, 115),      # 17: original resolves here (same-candle mitigate+confirm)
        (120, 140, 119, 135),     # 18: runs away up, clear of the zone
        (135, 136, 95, 105),      # 19: re-touches zone [90,112], closes 105 < 110.01 -- mitigated, no confirm yet
        (110.5, 116, 104, 113),   # 20: open AND close both back above 110.01 -> repeat rejection confirms, off the same anchor
    ])
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = resolve_h4_validation(
        Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES,
        key_level=key_level,
    )
    assert result is not None
    assert result.path == "rule_b_shifted"
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.alignment_price == pytest.approx(110.01)
    assert result.key_level.formed_index == 15  # still the SAME underlying key level as the original resolution
    assert result.rejection.confirmation_index == 20


def test_h4_validation_no_repeat_leaves_original_resolution_unchanged(make_candles):
    # Sanity check for the same-POI repeat search: when the anchor never
    # gets a fresh touch after its own original resolution, `best` must
    # stay exactly as it was -- confirming the repeat-search doesn't
    # spuriously trigger or corrupt the already-settled result.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout -> anchor
        (118, 119, 95, 115),      # 17: original resolves here
        (120, 140, 119, 135),     # 18: runs away, never returns
    ])
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = resolve_h4_validation(
        Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES,
        key_level=key_level,
    )
    assert result is not None
    assert result.path == "original"
    assert result.rejection.confirmation_index == 17


def test_daily_bias_rejection_confirms_without_any_subsequent_candle(make_candles):
    # The rejecting candle is the LAST candle in the whole dataset -- if
    # confirmation required anything beyond its own close, this would
    # return None instead of a result.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (95, 113, 94, 90),  # rejects and closes -- nothing comes after this
    ])
    result = derive_daily_bias(candles, TOL, lookback_candles=50, enabled_daily_pois=ALL_POI_TYPES)
    assert result is not None
    assert result.rejection.confirmation_index == len(candles) - 1


def test_h4_rejection_confirms_without_any_subsequent_candle(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),   # breakout
        (118, 119, 95, 112),    # dips in and closes back above 110.01 -- last candle
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.rejection.confirmation_index == len(candles) - 1


def test_h4_validation_rule_c_fresh_candidate_can_be_an_ocl_after_an_in_zone_excursion(make_candles):
    # The anchor enters "in zone" (a body closes through the level
    # without sweeping) and never recovers -- price instead runs away
    # further along (up, past zone_high, so recovery's own mitigation
    # never re-triggers) and forms a fresh OCL there. Rule C, not the
    # nested race, picks this up: the OCL sits beyond the far edge, not
    # between the level and it.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90,112]
        (105, 106, 91, 95),       # 17: in-zone trigger -- low=91 stays above zone_low(90), no sweep
        (115, 130, 114, 125),     # 18: runs away up, low > zone_high(112) -- no re-mitigation of the anchor
        (125.02, 140, 124, 135),  # 19: bullish -> fresh OCL (both bullish), alignment ~125.01
        (135, 140, 126, 138),     # 20: stays clear -- low(126) never reaches down to alignment(125.01),
                                   #     so this candle neither mitigates nor tests the OCL at all (a
                                   #     wide, unambiguous margin -- avoids sitting exactly on
                                   #     alignment_price, which floating-point OCL alignment math
                                   #     (an average of two closes) can't be relied on to hit exactly)
        (126, 140, 115, 130),     # 21: mitigates (low 115 <= 125.01) AND closes back above 125.01 in
                                   #     the same candle -- OCL rejection confirms here, with a clear
                                   #     margin on both sides, no Inverse-OCL-triggering wrong-side
                                   #     close anywhere in this cycle (see _invalidation_bound)
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "rule_c_shifted"
    assert result.active_poi.type == POIType.OCL
    assert result.active_poi.formed_index == 19
    assert result.rejection.confirmation_index == 21


def test_h4_validation_rule_c_fresh_candidate_can_be_a_flipped_rbs(make_candles):
    # The fresh candidate here is itself an opposite-direction raw
    # resistance level that only becomes eligible once IT breaks and
    # flips to RBS -- proving Rule C searches all 6 POI types, not just
    # the 3 raw ones. Positioned further along (above zone_high), same
    # as the OCL case.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: base resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90,112]
        (105, 106, 91, 95),       # 17: in-zone trigger, no sweep
        (115, 130, 114, 125),     # 18: runs away up, low > zone_high(112)
        (125.02, 126, 119, 121),  # 19: bearish -> fresh resistance level (opposite/SELL), alignment ~125.01
        (121, 140, 120, 135),     # 20: breaks it upward (close 135 > 125.01) -> flips to RBS
        (135, 136, 115, 120),     # 21: dips into its zone, no confirm yet
        (125.5, 141, 119, 130),   # 22: open AND close both back above 125.01 -> flipped RBS rejection confirmed
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "rule_c_shifted"
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.direction == Direction.BUY
    assert result.rejection.confirmation_index == 22


def test_h4_validation_rule_c_excludes_a_candidate_formed_before_the_daily_rejection_extreme(make_candles):
    # A support key level forms and even fully finishes (its own
    # rejection confirms) well before the base resistance level or its
    # breakout even exist -- specifically, before daily_rejection_h4_index
    # itself. Rule C candidates are explanations for why the ANCHOR (a
    # structure that, by definition, formed before the daily rejection)
    # lost the race to something that exists BECAUSE of that rejection --
    # not to some unrelated, older structure that merely happens to sit
    # nearby and get swept through coincidentally. Once the anchor enters
    # "in zone" and never recovers, this pre-existing structure must NOT
    # be picked up by Rule C even though it does eventually confirm --
    # it was formed before daily_rejection_h4_index (18), so it was never
    # a real alternative to begin with.
    candles = make_candles(FLAT + [
        (250, 252, 198, 200),      # 14: bearish -> pre-existing support c1
        (200.02, 210, 199, 208),   # 15: bullish -> pre-existing SUPPORT_KEY_LEVEL, alignment ~200.01, formed_index=15 (before the cutoff)
        (100, 111, 99, 110),       # 16: bullish -> base resistance c1
        (110.02, 112, 90, 95),     # 17: bearish -> base RESISTANCE_KEY_LEVEL, alignment ~110.01, formed_index=17
        (113, 125, 112, 120),      # 18: close 120 > 110.01 -> confirmed breakout -> anchor (RBS), zone [90,112]
        (105, 106, 91, 95),        # 19: in-zone trigger, no sweep (low=91 > zone_low=90)
        (115, 130, 114, 125),      # 20: runs away up, low > zone_high(112)
        (125, 205, 124, 200),      # 21: reaches into the pre-existing zone [198,252], no confirm yet (close 200 < 200.01)
        (200, 206, 199, 203),      # 22: closes back above 200.01 -- would confirm the pre-existing candidate's rejection, but it's ineligible
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 18)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=18)
    # The anchor's own path never resolves (in-zone, no recovery), and the
    # only Rule C candidate present is excluded -- nothing left to win.
    assert result is None


def test_h4_validation_rule_c_skips_a_pre_existing_candidate_in_favor_of_one_formed_after_the_cutoff(make_candles):
    # A resistance key level (opposite direction) forms at 14-15, before
    # daily_rejection_h4_index -- its OWN break/flip doesn't happen until
    # index 20, after the anchor's own breakout, and its rejection would
    # confirm at 22, well before a second, genuinely-new candidate formed
    # later (24) confirms at 26. Under the OLD (reverted) "no formation-
    # time floor" behavior this pre-existing structure won outright. It
    # must NOT anymore: formed at index 15, before daily_rejection_h4_index
    # (16), it was never a real alternative to the anchor -- Rule C must
    # instead fall through to the later-formed candidate.
    # The genuinely-new candidate's own rejection is a same-candle
    # mitigate+confirm -- see the in_zone_nested test above for why a
    # multi-candle cycle now trips a raw key level's own break bound one
    # candle early. (The pre-existing candidate's own 20-22 sequence is
    # left as a multi-candle cycle since it's excluded by floor_index
    # regardless of whether it ever confirms.)
    candles = make_candles(FLAT + [
        (300, 311, 299, 310),      # 14: bullish -> pre-existing opposite-direction candidate c1
        (310.02, 312, 290, 295),   # 15: bearish -> pre-existing RESISTANCE_KEY_LEVEL, alignment ~310.01, formed_index=15 (before the cutoff)
        (150, 161, 149, 160),      # 16: bullish -> base resistance c1
        (160.02, 162, 140, 145),   # 17: bearish -> base RESISTANCE_KEY_LEVEL, alignment ~160.01, formed_index=17
        (163, 175, 162, 170),      # 18: close 170 > 160.01 -> confirmed breakout -> anchor (RBS), break_index=18
        (250, 260, 240, 255),      # 19: stays well clear -- no re-break, no mitigation of the anchor
        (900, 920, 899, 915),      # 20: pre-existing candidate NOW breaks (close 915 > 310.01) -- but it's still ineligible, formed before the cutoff
        (400, 401, 288, 292),      # 21: would mitigate the pre-existing zone [290, 312], no confirm yet
        (700, 730, 699, 320),      # 22: would close above 310.01 -- irrelevant, that candidate is excluded
        (500, 501, 480, 485),      # 23: bearish -> a later, genuinely new candidate c1, formed AFTER the cutoff
        (485.02, 520, 484, 515),   # 24: bullish -> genuinely NEW SUPPORT_KEY_LEVEL, alignment ~485.01, formed_index=24
        (600, 601, 483, 495),      # 25: mitigates the new zone [480, 520] AND closes above 485.01, same candle -> the eligible candidate's rejection confirmed
    ])
    atr = atr_series(candles, period=14)
    key_level = next(
        p for p in _all_raw_pois(candles, atr, TOL, Timeframe.H4, ALL_POI_TYPES)
        if p.type == POIType.RESISTANCE_KEY_LEVEL and p.formed_index == 17
    )

    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is not None
    assert result.path == "rule_c_shifted"  # no re-break ever happened -- the anchor's own rejection just never came
    assert result.active_poi.type == POIType.SUPPORT_KEY_LEVEL
    # The pre-existing (formed_index=15) candidate is excluded entirely --
    # this must be the later-formed one (~485.01), not the ~310.01 one.
    assert result.active_poi.alignment_price == pytest.approx(485.01)
    assert result.rejection.confirmation_index == 25


def test_h4_validation_locked_key_level_ignores_newer_independent_structure(make_candles):
    # Same setup as the rule_b_shifted test, but locked to EXACTLY A's
    # own original resolution (candle 17) -- simulating a 1H entry
    # already having been taken off the base anchor at that moment. The
    # newer, later-resolving key level B (formed/confirmed well after
    # A's own lock) must be ignored entirely (no racing at all), even
    # though it would otherwise win.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: key level A, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout A -> anchor_A
        (118, 119, 95, 115),      # 17: A rejects here
        (115, 131, 114, 130),     # 18
        (130.02, 132, 90, 100),   # 19: key level B, alignment ~130.01
        (100, 140, 99, 135),      # 20: breakout of B
        (135, 136, 95, 120),      # 21
        (120, 135, 119, 131),     # 22: B rejects here (later than A)
    ])
    atr = atr_series(candles, period=14)
    key_level_a = next(p for p in detect_resistance_key_levels(candles, atr, TOL, Timeframe.H4) if p.formed_index == 15)

    # A's own natural resolution, from BEFORE B even exists (candles
    # truncated to right after A's own rejection) -- exactly what a real
    # dispatch site would have seen and locked in.
    a_natural = resolve_h4_validation(
        Direction.BUY, candles[:18], TOL, daily_rejection_h4_index=16,
        enabled_4h_pois=ALL_POI_TYPES, key_level=key_level_a,
    )
    assert a_natural.path == "original"
    locked_structure = build_locked_structure_ref(a_natural)

    result = resolve_h4_validation(
        Direction.BUY, candles, TOL, daily_rejection_h4_index=16,
        enabled_4h_pois=ALL_POI_TYPES, key_level=key_level_a, locked_structure=locked_structure,
    )
    assert result is not None
    assert result.path == "original"
    # key_level is the caller's own tracked-slot identity (key_level_a,
    # the raw pre-break resistance level, formed_index=15) -- distinct
    # from active_poi (the RBS it became once it broke, formed_index=16,
    # its own break candle's index) -- see
    # _reconstruct_locked_resolution's own docstring.
    assert result.key_level is key_level_a
    assert result.key_level.formed_index == 15
    assert result.active_poi.type == POIType.RBS
    assert result.active_poi.formed_index == 16
    assert result.key_level.alignment_price == pytest.approx(110.01)
    assert result.rejection.confirmation_index == 17


def test_h4_validation_never_switches_to_the_opposite_daily_bias_direction(make_candles):
    # The anchor enters "in zone" and never recovers (price runs away up,
    # never re-touching the zone). A clean opposite-direction (SELL)
    # structure would form far below zone_low -- but reaching down that
    # far to even mitigate it would itself sweep past zone_low and
    # day-kill first, so it's structurally unreachable regardless of
    # direction filtering. The daily bias (BUY) must never be allowed to
    # reverse, and here the result is simply "still pending," not a
    # switch.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90,112]
        (105, 106, 91, 95),       # 17: in-zone trigger, no sweep (low=91 > zone_low=90)
        (115, 130, 114, 125),     # 18: runs away up, low > zone_high(112) -- no re-mitigation
        (125, 126, 119, 122),     # 19: bearish, still above 112
    ])
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16)
    assert result is None


def test_h4_validation_ignores_a_disabled_poi_type_even_when_it_would_otherwise_win(make_candles):
    # Identical candles to test_h4_validation_rule_c_fresh_candidate_can_be_an_ocl_after_an_in_zone_excursion,
    # where the fresh OCL at index 19 wins outright. With OCL disabled in
    # enabled_4h_pois, that same candidate must never even be considered --
    # proving the filter applies at the Rule C fresh-candidate search,
    # not just the initial searches.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),      # 14: resistance key level, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: confirmed breakout -> anchor (RBS), zone [90,112]
        (105, 106, 91, 95),       # 17: in-zone trigger, no sweep
        (115, 130, 114, 125),     # 18: runs away up, low > zone_high(112)
        (125.02, 140, 124, 135),  # 19: bullish -> would be a fresh OCL, but OCL is disabled here
        (135, 136, 120, 125),     # 20
        (125, 141, 124, 130),     # 21
    ])
    enabled_without_ocl = ALL_POI_TYPES - {POIType.OCL}
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16, enabled_without_ocl)
    result = _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, enabled_without_ocl, daily_rejection_h4_index=16)
    assert result is None


def test_has_h4_breakout_false_before_any_key_level(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    assert has_h4_breakout(Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES) is False


def test_has_h4_breakout_false_when_key_level_found_but_not_broken(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (100, 108, 99, 105),  # never closes beyond 110.01
    ])
    assert has_h4_breakout(Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES) is False


def test_has_h4_breakout_true_even_without_a_confirmed_rejection(make_candles):
    # Same candles as test_h4_validation_none_when_no_breakout_yet's sibling
    # scenario, but this time the level DOES break -- resolve_h4_validation
    # would still return None here (no rejection yet), while
    # has_h4_breakout must report True.
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),  # confirmed breakout, no rejection yet
    ])
    assert has_h4_breakout(Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=ALL_POI_TYPES) is True
    atr = atr_series(candles, period=14)
    key_level = _base_key_level(candles, Direction.BUY, 16)
    assert _resolve_from_key_level(key_level, candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=16) is None


def test_has_h4_breakout_respects_enabled_types_coupling(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
    ])
    enabled_without_rbs = ALL_POI_TYPES - {POIType.RBS}
    assert has_h4_breakout(Direction.BUY, candles, TOL, daily_rejection_h4_index=16, enabled_4h_pois=enabled_without_rbs) is False


def test_find_poi_by_identity_locates_the_matching_key_level(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    original = detect_resistance_key_levels(candles, atr_series(candles, period=14), TOL, Timeframe.H4)[0]

    found = find_poi_by_identity(candles, TOL, POIType.RESISTANCE_KEY_LEVEL, original.formed_at, ALL_POI_TYPES)
    assert found is not None
    assert found.formed_index == original.formed_index
    assert found.alignment_price == original.alignment_price


def test_find_poi_by_identity_returns_none_when_no_match(make_candles):
    candles = make_candles(FLAT + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
    ])
    bogus_time = candles[0].time
    assert find_poi_by_identity(candles, TOL, POIType.RESISTANCE_KEY_LEVEL, bogus_time, ALL_POI_TYPES) is None


def test_find_reversal_index_points_to_the_candle_after_the_extreme_is_touched(make_candles):
    # The confirming parent candle's own extreme is reached by its FIRST
    # child sub-candle -- the reversal index must be the NEXT child
    # candle, not the confirming parent candle's own start (which is
    # what the child series' own index 0 represents here).
    parent_candles = make_candles([(90, 120, 50, 110)])  # single 4H-like candle, low=50 is the extreme
    child_candles = make_candles([
        (90, 92, 50, 55),   # 0: reaches the extreme (low 50)
        (55, 70, 54, 65),   # 1: recovering -- this is the true reversal point
        (65, 90, 64, 80),   # 2: further recovery
    ])
    rejection = RejectionEvent(
        level_price=90, direction=Direction.BUY,
        mitigation_candle=parent_candles[0], mitigation_index=0,
        confirmation_candle=parent_candles[0], confirmation_index=0,
        rejection_extreme=50,
    )
    assert _find_reversal_index(parent_candles, child_candles, rejection) == 1


def test_find_reversal_index_does_not_scan_past_the_next_parent_candle(make_candles):
    # A later child candle that ALSO happens to touch the extreme price
    # must be ignored once it falls within the NEXT parent candle's own
    # span -- the search is bounded to the confirming candle's own
    # window, not unbounded forward. make_candles spaces every candle an
    # hour apart regardless of what it represents, so a genuine multi-hour
    # parent span is built by slicing two far-apart entries out of one
    # shared, hourly-spaced series -- keeping parent and child candles on
    # the same clock without the parent's own OHLC needing to match any
    # single child candle's.
    all_candles = make_candles([
        (90, 92, 60, 88),     # 0: within the confirming candle's own span -- never reaches the extreme (50)
        (88, 95, 65, 90),     # 1: still within it -- never reaches it either
        (90, 96, 66, 92),     # 2: still within it
        (92, 97, 67, 94),     # 3: still within it -- this is the last candle still inside the confirming span
        (110, 115, 49, 112),  # 4: the NEXT parent candle's own span begins here -- reaches 49, but out of bounds
    ])
    parent_candles = [all_candles[0], all_candles[4]]  # confirming candle, then the next one 4 hours later
    child_candles = all_candles
    rejection = RejectionEvent(
        level_price=90, direction=Direction.BUY,
        mitigation_candle=parent_candles[0], mitigation_index=0,
        confirmation_candle=parent_candles[0], confirmation_index=0,
        rejection_extreme=50,
    )
    # Falls back to the confirming candle's own start index (0) -- the
    # extreme (50) was never actually reached within its own span.
    assert _find_reversal_index(parent_candles, child_candles, rejection) == 0


def test_find_reversal_index_falls_back_when_extreme_not_found_at_all(make_candles):
    parent_candles = make_candles([(90, 120, 50, 110)])
    child_candles = make_candles([
        (90, 92, 60, 88),
        (88, 95, 65, 90),
    ])
    rejection = RejectionEvent(
        level_price=90, direction=Direction.BUY,
        mitigation_candle=parent_candles[0], mitigation_index=0,
        confirmation_candle=parent_candles[0], confirmation_index=0,
        rejection_extreme=50,  # never actually reached by either child candle
    )
    assert _find_reversal_index(parent_candles, child_candles, rejection) == 0


def test_daily_rejection_h4_index_resolves_a_key_level_formed_before_the_daily_candle_closes(make_candles):
    # The Daily->4H analog of the QMR timing fix: the Daily rejection's
    # own extreme is reached on its second 4H sub-candle, and a
    # completely separate, unrelated 4H key level -- the base structure
    # for Step 2 itself -- forms using THAT SAME sub-candle (for its own
    # close) and breaks/rejects on later sub-candles, all still within
    # the Daily candle's own span. With the old (too-early) anchor --
    # the Daily candle's own start -- this key level's formed_index
    # would be wrongly excluded from the "formed before the cutoff"
    # search entirely, even though it genuinely formed before the true
    # reversal point. With the corrected anchor, it resolves normally.
    d1_candles = make_candles([(90, 120, 50, 110)])  # single Daily rejection candle; low=50 is its own extreme
    confirming_d1 = d1_candles[0]

    h4_candles = make_candles(FLAT + [
        (90, 100, 80, 95),         # 14: before the extreme, unrelated price band
        (200, 210, 195, 205),      # 15: key level formation c1 (bullish) -- a separate, unrelated price band
        (205.02, 206, 50, 90),     # 16: key level formation c2 (bearish) -> alignment ~205.01, zone [50,210];
                                   #     ALSO reaches the Daily's own extreme (low 50)
        (90, 220, 89, 215),        # 17: key level's own breakout (close 215 > 205.01)
        (215, 216, 55, 208),       # 18: key level's own rejection (touches zone [50,210], closes 208 > 205.01, same candle)
    ])

    rejection = RejectionEvent(
        level_price=90, direction=Direction.BUY,
        mitigation_candle=confirming_d1, mitigation_index=0,
        confirmation_candle=confirming_d1, confirmation_index=0,
        rejection_extreme=50,
    )
    old_anchor = len(FLAT)  # the Daily candle's own start -- what the pre-fix code used
    new_anchor = _find_reversal_index(d1_candles, h4_candles, rejection)
    assert new_anchor == len(FLAT) + 3  # right after the extreme-touching sub-candle (index 16), not the Daily candle's own start

    atr = atr_series(h4_candles, period=14)
    key_level_new = _base_key_level(h4_candles, Direction.BUY, new_anchor)
    assert key_level_new is not None
    result_new = _resolve_from_key_level(key_level_new, h4_candles, atr, TOL, Direction.BUY, ALL_POI_TYPES, daily_rejection_h4_index=new_anchor)
    assert result_new is not None
    assert result_new.path == "original"
    assert result_new.key_level.formed_index == len(FLAT) + 2

    # Confirm the old, too-early anchor really would have missed this
    # key level entirely -- proving the fix isn't a no-op here.
    key_level_old = _base_key_level(h4_candles, Direction.BUY, old_anchor)
    assert key_level_old is None
