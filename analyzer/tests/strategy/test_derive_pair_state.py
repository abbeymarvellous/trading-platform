from datetime import datetime, timedelta

import pytest

from analyzer.strategy.models import ALL_POI_TYPES, Candle, Direction, EmittedSignalInfo, PairConfig, Stage
from analyzer.strategy.state_deriver import derive_pair_state

FLAT_ROW = (100, 105, 95, 100)


def series(base: datetime, step: timedelta, rows):
    return [Candle(time=base + step * i, open=o, high=h, low=l, close=c) for i, (o, h, l, c) in enumerate(rows)]


def make_config(**overrides):
    base = dict(
        id=1, symbol="EURUSD", broker_source="forex_com", entry_model_preference="QMR",
        poi_tolerance_mode="atr", poi_tolerance_pct=0.1, poi_tolerance_price_pct=0.000125,
        sl_buffer_pct=0.1, zone_width_atr_multiplier=5.0,
        poi_lookback_candles=50, scob_stacking_risk_cap_pct=2.0,
        enabled_daily_pois=ALL_POI_TYPES, enabled_4h_pois=ALL_POI_TYPES,
    )
    base.update(overrides)
    return PairConfig(**base)


# Daily: support key level (14-15) rejects up at 16 -> BUY bias.
D1_ROWS = [FLAT_ROW] * 14 + [
    (110, 112, 99, 100),
    (100.02, 115, 90, 114),
    (100.5, 116, 89, 105),  # rejection confirms here (index 16) -- open AND close both above 100.01
]

# 4H: resistance key level (14-15), breaks at 16, then touches the zone
# AND closes back above the level on the same candle -- confirms the
# "original" path at 17 -- identical to test_h4_validation_original_path.
H4_ROWS = [FLAT_ROW] * 14 + [
    (100, 111, 99, 110),
    (110.02, 112, 90, 95),
    (113, 125, 112, 120),
    (118, 119, 95, 115),  # rejection confirms here (index 17), same-candle mitigate+confirm
]

# 1H: resistance key level (14-15), breaks at 16, no invalidation at 17
# -- identical to test_h1_entry_falls_back_to_rbs_when_no_qmr_formed.
H1_ROWS = [FLAT_ROW] * 14 + [
    (100, 111, 99, 110),
    (110.02, 112, 90, 95),
    (113, 125, 112, 120),
    (120, 130, 115, 128),
]


def build_aligned_candles():
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), D1_ROWS)
    t_daily_reject = d1[16].time

    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), H4_ROWS)
    t_h4_reject = h4[17].time

    h1_base = t_h4_reject - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), H1_ROWS)

    return d1, h4, h1


def build_aligned_candles_for_backtest():
    """`build_aligned_candles()` ends every timeframe's series exactly on
    its own critical candle -- fine for `derive_pair_state`'s direct-call
    tests (which pass the array straight in, no truncation involved), but
    unusable for a `run_backtest` walk: `last_closed_index_at_or_before`
    now (correctly, post lookahead-bug-fix) never treats the LAST candle
    of a given array as closed, since there's no later candle to prove
    its period actually elapsed. Appends plain flat trailing candles to
    each timeframe -- enough for the Daily candle to actually close (24h
    later) and for the H1 walk to actually reach that moment -- so
    walk-forward tests exercise the same scenario `build_aligned_candles`
    already verifies at the pure-function level, without ever needing to
    fake a closure."""
    d1, h4, h1 = build_aligned_candles()
    flat_row = (100, 105, 95, 100)

    d1 = d1 + series(d1[-1].time + timedelta(days=1), timedelta(days=1), [flat_row] * 2)
    h4 = h4 + series(h4[-1].time + timedelta(hours=4), timedelta(hours=4), [flat_row] * 10)
    h1 = h1 + series(h1[-1].time + timedelta(hours=1), timedelta(hours=1), [flat_row] * 40)

    return d1, h4, h1


def test_derive_pair_state_reaches_signal_sent_on_the_happy_path():
    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    reset_at = d1[16].time

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=h1[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=reset_at,
    )

    assert state.stage == Stage.SIGNAL_SENT
    assert state.pending_signal is not None
    assert state.pending_signal.direction == Direction.BUY
    assert state.pending_signal.entry_type == "RBS"
    assert state.pending_signal.entry_price == pytest.approx(110.01)
    assert state.pending_signal.expiry_time == reset_at + timedelta(hours=24)

    reasoning = state.pending_signal.reasoning
    assert reasoning.daily_poi_type == "support_key_level"
    assert reasoning.h4_rejection_path == "original"
    assert reasoning.entry_model_used == "RBS"
    assert reasoning.zone_width_status == "normal_edge"
    assert reasoning.risk_reward_ratio == 3.0


def test_derive_pair_state_stops_at_daily_candidate_when_4h_never_breaks():
    d1, h4, h1 = build_aligned_candles()
    # Truncate the 4H series right after the key level forms -- no breakout ever.
    h4 = h4[:16]
    config = make_config()

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=d1[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=d1[16].time,
    )

    assert state.stage == Stage.DAILY_CANDIDATE
    assert state.pending_signal is None
    assert state.reasoning.daily_poi_type == "support_key_level"
    assert state.reasoning.h4_breakout_level is None


def test_derive_pair_state_stops_at_h4_breakout_when_no_rejection_yet():
    d1, h4, h1 = build_aligned_candles()
    h4 = h4[:17]  # breakout confirmed at 16, but no rejection candle yet
    config = make_config()

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=h4[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=d1[16].time,
    )

    assert state.stage == Stage.H4_BREAKOUT
    assert state.pending_signal is None
    assert state.reasoning.h4_rejection_path is None


def test_derive_pair_state_none_when_no_daily_bias_at_all():
    d1, h4, h1 = build_aligned_candles()
    d1 = [FLAT_ROW]  # no daily structure whatsoever
    d1 = series(datetime(2026, 1, 1), timedelta(days=1), d1)
    config = make_config()

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=d1[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=d1[-1].time,
    )

    assert state.stage == Stage.NONE
    assert state.pending_signal is None


def test_derive_pair_state_stops_and_records_day_killed_on_full_invalidation():
    d1, h4, h1 = build_aligned_candles()
    # Same anchor as the happy path (breaks at 16), but this time price
    # sweeps straight past the zone instead of ever rejecting -- full
    # invalidation, day-killed.
    h4 = h4[:17] + series(h4[16].time + timedelta(hours=4), timedelta(hours=4), [(105, 106, 60, 65)])
    config = make_config()

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=h4[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=d1[16].time,
    )

    assert state.stage == Stage.H4_BREAKOUT
    assert state.pending_signal is None
    assert state.h4_resolution is None
    assert state.day_killed is not None
    assert state.day_killed.invalidated_index == 17


def test_derive_pair_state_blocked_by_stop_out_gate_stays_at_h1_breakout():
    # `locked_as_of` now also truncates h4_candles via
    # last_closed_index_at_or_before, which never treats the LAST candle
    # of a given array as closed (no later candle to prove it) -- the
    # plain build_aligned_candles() fixture ends exactly on h4[17], the
    # rejection candle itself, so it would never be visible once locked.
    # Extend h4/h1 (NOT d1 -- extending d1 would shift which candle is
    # "today" for derive_daily_bias's own today-only rule) with trailing
    # FLAT candles so h4[17] can genuinely close and h1 has room for a
    # stop-out touch after emitted_at.
    d1, h4, h1 = build_aligned_candles()
    h4 = h4 + series(h4[-1].time + timedelta(hours=4), timedelta(hours=4), [FLAT_ROW] * 10)
    h1 = h1 + series(h1[-1].time + timedelta(hours=1), timedelta(hours=1), [FLAT_ROW] * 40)
    config = make_config()

    # emitted_at sits right after h4[17] itself closes (h4[18] is the
    # first trailing FLAT candle) -- realistic: the entry was taken once
    # the H4 rejection was actually visible. FLAT rows all have low=95,
    # so the (also trailing, FLAT) H1 candles after this point already
    # touch a stop-out at sl_price=95.
    prior_signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=105, sl_price=95,
        tp_price=150, emitted_at=h4[18].time, reset_at=d1[16].time,
    )

    state = derive_pair_state(
        symbol="EURUSD", as_of_time=h1[-1].time,
        d1_candles=d1, h4_candles=h4, h1_candles=h1,
        config=config, reset_at=d1[16].time,
        last_signal_this_reset=prior_signal,
    )

    assert state.stage == Stage.H1_BREAKOUT
    assert state.pending_signal is None
