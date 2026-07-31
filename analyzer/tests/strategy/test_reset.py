from datetime import datetime, timedelta

from analyzer.strategy.reset import (
    compute_daily_reset_at,
    compute_expiry_time,
    is_new_reset,
    resolve_reset_at,
)

FLAT = [(100, 105, 95, 100)] * 3


def test_compute_daily_reset_at_is_the_latest_candles_true_close_time(make_candles):
    # candles[-1].time is that candle's own OPEN time (Candle.time's
    # universal convention) -- the reset boundary is its CLOSE, 24h later,
    # since that's the start of the trading day its own now-confirmed
    # rejection actually sets the bias for (see reset_at's own docstring).
    candles = make_candles(FLAT)
    assert compute_daily_reset_at(candles) == candles[-1].time + timedelta(hours=24)


def test_compute_daily_reset_at_none_when_no_candles():
    assert compute_daily_reset_at([]) is None


def test_resolve_reset_at_uses_daily_when_no_forced_reset(make_candles):
    candles = make_candles(FLAT)
    assert resolve_reset_at(candles) == candles[-1].time + timedelta(hours=24)


def test_resolve_reset_at_prefers_later_forced_reset(make_candles):
    candles = make_candles(FLAT)
    forced = candles[-1].time + timedelta(hours=26)
    assert resolve_reset_at(candles, forced_reset_at=forced) == forced


def test_resolve_reset_at_ignores_stale_forced_reset(make_candles):
    candles = make_candles(FLAT)
    stale = candles[-1].time - timedelta(hours=5)
    assert resolve_reset_at(candles, forced_reset_at=stale) == candles[-1].time + timedelta(hours=24)


def test_resolve_reset_at_falls_back_to_forced_reset_with_no_candles():
    forced = datetime(2026, 1, 1, 12, 0)
    assert resolve_reset_at([], forced_reset_at=forced) == forced


def test_is_new_reset_true_when_advanced():
    prev = datetime(2026, 1, 1)
    current = datetime(2026, 1, 2)
    assert is_new_reset(prev, current) is True


def test_is_new_reset_false_when_unchanged():
    same = datetime(2026, 1, 1)
    assert is_new_reset(same, same) is False


def test_is_new_reset_true_when_no_previous_value():
    assert is_new_reset(None, datetime(2026, 1, 1)) is True


def test_is_new_reset_false_when_current_is_none():
    assert is_new_reset(datetime(2026, 1, 1), None) is False


def test_compute_expiry_time_is_24h_after_reset_for_synthetics():
    reset_at = datetime(2026, 1, 1, 21, 0)
    assert compute_expiry_time(reset_at, "deriv") == reset_at + timedelta(hours=24)


def test_compute_expiry_time_ignores_weekend_close_for_synthetics():
    reset_at = datetime(2026, 1, 1, 21, 0)
    weekend_close = reset_at + timedelta(hours=5)  # earlier than the daily reset, but shouldn't apply
    assert compute_expiry_time(reset_at, "deriv", next_weekend_close_at=weekend_close) == reset_at + timedelta(hours=24)


def test_compute_expiry_time_uses_earlier_of_daily_or_weekend_for_forex():
    reset_at = datetime(2026, 1, 2, 21, 0)  # Friday's daily reset
    weekend_close = reset_at + timedelta(hours=3)  # market closes for the weekend soon after
    assert compute_expiry_time(reset_at, "forex_com", next_weekend_close_at=weekend_close) == weekend_close


def test_compute_expiry_time_uses_daily_when_it_is_earlier_than_weekend_close():
    reset_at = datetime(2026, 1, 1, 21, 0)  # a normal weekday
    weekend_close = reset_at + timedelta(days=3)  # weekend close is far off
    assert compute_expiry_time(reset_at, "forex_com", next_weekend_close_at=weekend_close) == reset_at + timedelta(hours=24)
