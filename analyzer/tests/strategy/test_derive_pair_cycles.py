from datetime import datetime, timedelta

import pytest

from analyzer.strategy.indicators import atr_series
from analyzer.strategy.models import ALL_POI_TYPES, Direction, EmittedSignalInfo, POITolerance, POIType, Stage, TrackedCycle
from analyzer.strategy.state_deriver import (
    _find_base_key_level,
    build_locked_structure_ref,
    derive_pair_cycles,
    find_poi_by_identity,
    resolve_h4_validation,
)

from tests.strategy.test_derive_pair_state import FLAT_ROW, make_config, series

# Daily: support key level (14-15) rejects up at 16 -> BUY bias.
# Identical to test_derive_pair_state.py's own D1_ROWS.
D1_ROWS = [FLAT_ROW] * 14 + [
    (110, 112, 99, 100),
    (100.02, 115, 90, 114),
    (100.5, 116, 89, 105),  # rejection confirms here (index 16) -- open AND close both above 100.01
]

# 4H: TWO independent, valid structures -- A resolves cleanly (original,
# same-candle) at index 17; B forms in a completely separate price band
# and resolves later (index 21), winning Rule B on recency. Identical
# candles to test_state_deriver.py's own
# test_h4_validation_rule_b_shifted_when_a_newer_independent_level_resolves_later,
# already verified there.
H4_ROWS = [FLAT_ROW] * 14 + [
    (100, 111, 99, 110),      # 14: key level A, alignment ~110.01
    (110.02, 112, 90, 95),    # 15
    (113, 125, 112, 120),     # 16: breakout A -> anchor_A, zone [90,112]
    (118, 119, 95, 115),      # 17: A resolves here (original, same-candle mitigate+confirm)
    (480, 500, 479, 495),     # 18: bullish, far away in price -- forms key level B with next candle
    (495.02, 496, 400, 405),  # 19: bearish -> key level B, alignment ~495.01
    (405, 520, 404, 515),     # 20: breakout of B (close 515 > 495.01) -> anchor_B, zone [400,520]
    (515, 516, 405, 510),     # 21: touches zone [400,520] AND closes 510 > 495.01, same candle -> B resolves
]

# 1H: deliberately never breaks -- both cycles cap at Stage.H4_REJECTION.
# Stage 3's own per-cycle behavior is already covered elsewhere; this
# file is about the multi-cycle orchestration specifically.
H1_ROWS = [FLAT_ROW] * 14


def build_aligned_candles():
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), D1_ROWS)
    t_daily_reject = d1[16].time

    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), H4_ROWS)

    h1_base = h4[-1].time - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), H1_ROWS)

    return d1, h4, h1


def test_a_fresh_call_with_no_tracked_cycles_only_tracks_the_base_anchor_even_though_a_newer_candidate_exists():
    # With a cold/empty ledger, only cycle 1's own base anchor identity
    # is ever tracked -- never a further chain link, in the SAME call,
    # even though B (a later, independently-resolved structure) already
    # exists in this candle history. A is untracked, so as far as this
    # call can ever know, it hasn't taken its own 1H entry yet -- its own
    # Rule B racing (running inside THIS SAME call, via
    # resolve_h4_validation) finds B as the more-recently-confirming
    # candidate and reports it as A's OWN current resolution. There is no
    # separate "B" cycle: tracking it separately here, on top of Rule B
    # already absorbing it into A's own slot, would double-track the
    # same underlying structure.
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time

    result = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=[], pair_stopped_out=False,
    )

    assert len(result.cycles) == 1
    a = result.cycles[0]
    assert a.key_level_formed_at == key_level_a_formed_at
    assert a.is_new is True
    assert a.state.h4_resolution.path == "rule_b_shifted"
    assert a.state.h4_resolution.active_poi.alignment_price == pytest.approx(495.01)
    assert a.state.stage == Stage.H4_REJECTION


def test_an_already_tracked_but_unlocked_cycle_also_absorbs_a_newer_candidate_instead_of_spawning_one():
    # Same absorption as the cold-ledger case above, but starting from A
    # already being tracked (from an earlier call, before B even
    # existed) with no signal taken yet. Still only ONE cycle: Rule B,
    # run via Phase A's own re-derivation of A's tracked slot, keeps A's
    # own reported resolution up to date with B -- there is still no
    # separate "B" cycle to discover, for the same reason as above.
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time

    tracked = [TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=None)]

    result = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked, pair_stopped_out=False,
    )

    assert len(result.cycles) == 1
    a = result.cycles[0]
    assert a.is_new is False
    assert a.state.h4_resolution.path == "rule_b_shifted"
    assert a.state.h4_resolution.active_poi.alignment_price == pytest.approx(495.01)


TOL = POITolerance(mode="atr", atr_pct=0.1, price_pct=0.000125)


def _a_locked_structure(h4):
    """A's own natural resolution, derived from candles truncated to
    right after its own rejection (17) -- before B even forms (18/19) --
    exactly what a real dispatch site would have seen and locked in.
    Built via build_locked_structure_ref, the same helper every real
    dispatch site (simulator.py/scheduler.py) uses."""
    h4_slice = h4[:18]
    atr = atr_series(h4_slice, period=14)
    key_level_a = _find_base_key_level(h4_slice, atr, TOL, Direction.BUY, 16, ALL_POI_TYPES)
    a_natural = resolve_h4_validation(
        Direction.BUY, h4_slice, TOL, daily_rejection_h4_index=16,
        enabled_4h_pois=ALL_POI_TYPES, key_level=key_level_a,
    )
    assert a_natural.path == "original"
    return build_locked_structure_ref(a_natural)


def _b_locked_structure(h4, key_level_b_formed_at):
    """B's own natural (chain-link) resolution, derived from candles
    truncated to right after its own confirmation (21) -- before C even
    forms (22/23)."""
    h4_slice = h4[:22]
    key_level_b = find_poi_by_identity(h4_slice, TOL, POIType.RBS, key_level_b_formed_at, ALL_POI_TYPES)
    b_natural = resolve_h4_validation(
        Direction.BUY, h4_slice, TOL, daily_rejection_h4_index=16,
        enabled_4h_pois=ALL_POI_TYPES, key_level=key_level_b,
    )
    assert b_natural.path == "rule_c_shifted"
    return build_locked_structure_ref(b_natural)


def test_a_new_cycle_is_discoverable_only_once_the_tracked_frontier_cycle_locks():
    # A is already tracked AND has already taken its own 1H entry
    # (last_signal set) -- only once locked does Rule B stop racing for
    # A's own slot (so A's own pending/filled order is never disturbed),
    # freeing B up to be discovered as its own, genuinely separate new
    # cycle.
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time

    prior_signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.01, sl_price=89.99,
        tp_price=200, emitted_at=h4[18].time, reset_at=reset_at,
        locked_structure=_a_locked_structure(h4),
    )
    tracked = [TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=prior_signal)]

    result = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked, pair_stopped_out=False,
    )

    assert len(result.cycles) == 2
    a = next(c for c in result.cycles if c.key_level_formed_at == key_level_a_formed_at)
    b = next(c for c in result.cycles if c.key_level_formed_at != key_level_a_formed_at)

    assert a.is_new is False
    assert a.state.h4_resolution.active_poi.alignment_price == pytest.approx(110.01)
    assert a.state.h4_resolution.path == "original"  # locked -- no racing, stays on its own structure

    assert b.is_new is True
    assert b.state.h4_resolution.active_poi.alignment_price == pytest.approx(495.01)


def test_pair_stopped_out_suppresses_new_cycle_detection_but_keeps_tracked_ones():
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time
    tracked = [TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=None)]

    result = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked, pair_stopped_out=True,
    )

    # Only A (already tracked) remains -- B is never (re-)discovered once
    # the pair is stopped out, even though it would otherwise resolve.
    assert len(result.cycles) == 1
    assert result.cycles[0].key_level_formed_at == key_level_a_formed_at
    assert result.cycles[0].is_new is False


def test_already_day_killed_suppresses_new_cycle_detection_the_same_way():
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time
    tracked = [TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=None)]

    result = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked, pair_stopped_out=False, already_day_killed=True,
    )

    assert len(result.cycles) == 1
    assert result.cycles[0].key_level_formed_at == key_level_a_formed_at


# THREE independent, valid structures -- A (17), B (21), C (25), each in
# its own well-separated price band, each resolving later than the last.
# Regression fixture for the repeated-Rule-C chain itself, end to end
# through derive_pair_cycles across multiple calls: cycle 2 (B) must only
# become discoverable once cycle 1 (A) is locked, and cycle 3 (C) only
# once cycle 2 (B) is ALSO locked -- proving each link's own floor is
# genuinely the PREVIOUS link's own confirmation candle (21 for C, not
# A's 17), not some fixed or global floor.
H4_ROWS_THREE_CYCLES = H4_ROWS + [
    (900, 920, 899, 915),      # 22: bullish, far away again -- forms key level C with next candle
    (915.02, 916, 800, 805),   # 23: bearish -> key level C, alignment ~915.01
    (830, 930, 804, 925),      # 24: breakout of C (close 925 > 915.01) -> anchor_C, zone [800,920]
    (925, 926, 805, 920),      # 25: touches zone [800,920] AND closes 920 > 915.01, same candle -> C resolves
]


def build_aligned_candles_three_cycles():
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), D1_ROWS)
    t_daily_reject = d1[16].time

    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), H4_ROWS_THREE_CYCLES)

    h1_base = h4[-1].time - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), H1_ROWS)

    return d1, h4, h1


def test_chain_discovery_gates_each_new_cycle_on_the_previous_ones_own_lock():
    d1, h4, h1 = build_aligned_candles_three_cycles()
    config = make_config()
    reset_at = d1[16].time
    key_level_a_formed_at = h4[15].time
    key_level_b_formed_at = h4[20].time  # B's own flipped RBS -- formed_at is its own break candle's time

    # Call 1: cold ledger -- only A's own base-anchor identity is tracked.
    # A hasn't taken its own entry (nothing has, yet), so its own Rule B
    # racing immediately reports the CURRENT most-recent candidate (C,
    # the latest of all three) as A's own resolution -- not a bug, see
    # test_a_fresh_call_with_no_tracked_cycles_only_tracks_the_base_anchor_even_though_a_newer_candidate_exists.
    call1 = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=[], pair_stopped_out=False,
    )
    assert len(call1.cycles) == 1
    assert call1.cycles[0].key_level_formed_at == key_level_a_formed_at
    assert call1.cycles[0].state.h4_resolution.active_poi.alignment_price == pytest.approx(915.01)

    # Call 2: A is now tracked AND locked (an entry was actually taken
    # off it) -- only now can a genuinely new, separate cycle (B) be
    # discovered. B, freshly discovered and itself unlocked, immediately
    # races too and reports C as ITS OWN current resolution -- same
    # absorption dynamic, one level deeper in the chain.
    signal_a = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.01, sl_price=89.99,
        tp_price=200, emitted_at=h4[18].time, reset_at=reset_at,
        locked_structure=_a_locked_structure(h4),
    )
    tracked_2 = [TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=signal_a)]
    call2 = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked_2, pair_stopped_out=False,
    )
    assert len(call2.cycles) == 2
    a2 = next(c for c in call2.cycles if c.key_level_formed_at == key_level_a_formed_at)
    b2 = next(c for c in call2.cycles if c.key_level_formed_at != key_level_a_formed_at)
    assert a2.is_new is False
    assert a2.state.h4_resolution.active_poi.alignment_price == pytest.approx(110.01)
    assert b2.is_new is True
    assert b2.key_level_formed_at == key_level_b_formed_at
    assert b2.state.h4_resolution.active_poi.alignment_price == pytest.approx(915.01)

    # Call 3: A AND B are now both tracked and locked -- C finally
    # becomes its own genuinely separate cycle. Its own floor is B's own
    # (locked, non-raced) confirmation index (21), not A's (17) --
    # proving the chain is a genuine link-by-link progression, not a
    # single global floor.
    signal_b = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=495.01, sl_price=399.99,
        tp_price=900, emitted_at=h4[22].time, reset_at=reset_at,
        locked_structure=_b_locked_structure(h4, key_level_b_formed_at),
    )
    tracked_3 = [
        TrackedCycle(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=key_level_a_formed_at, last_signal=signal_a),
        TrackedCycle(key_level_type=POIType.RBS, key_level_formed_at=key_level_b_formed_at, last_signal=signal_b),
    ]
    call3 = derive_pair_cycles(
        symbol="EURUSD", as_of_time=h1[-1].time, d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at, tracked_cycles=tracked_3, pair_stopped_out=False,
    )
    assert len(call3.cycles) == 3
    a3 = next(c for c in call3.cycles if c.key_level_formed_at == key_level_a_formed_at)
    b3 = next(c for c in call3.cycles if c.key_level_formed_at == key_level_b_formed_at)
    c3 = next(c for c in call3.cycles if c.key_level_formed_at not in (key_level_a_formed_at, key_level_b_formed_at))

    assert a3.is_new is False
    assert a3.state.h4_resolution.rejection.confirmation_index == 17

    assert b3.is_new is False
    assert b3.state.h4_resolution.path == "rule_c_shifted"  # locked -- its own natural chain-link resolution, no racing
    assert b3.state.h4_resolution.active_poi.alignment_price == pytest.approx(495.01)
    assert b3.state.h4_resolution.rejection.confirmation_index == 21

    assert c3.is_new is True
    assert c3.state.h4_resolution.active_poi.alignment_price == pytest.approx(915.01)
    assert c3.state.h4_resolution.rejection.confirmation_index == 25
