import pytest

from analyzer.backtest.models import SpreadModel
from analyzer.backtest.simulator import (
    _entry_fill_price,
    _r_multiple,
    _sl_exit_price,
    _simulate_fill,
    _simulate_resolution,
)
from analyzer.strategy.models import Direction

SPREAD = SpreadModel(spread_price=0.0002, slippage_price=0.0001)
NO_COST = SpreadModel()


def test_entry_fill_price_buy_is_worse_higher():
    assert _entry_fill_price(Direction.BUY, 1.1000, SPREAD) == pytest.approx(1.1000 + 0.0002 + 0.0001)


def test_entry_fill_price_sell_is_worse_lower():
    assert _entry_fill_price(Direction.SELL, 1.1000, SPREAD) == pytest.approx(1.1000 - 0.0002 - 0.0001)


def test_entry_fill_price_no_cost_model_is_unchanged():
    assert _entry_fill_price(Direction.BUY, 1.1000, NO_COST) == 1.1000
    assert _entry_fill_price(Direction.SELL, 1.1000, NO_COST) == 1.1000


def test_sl_exit_price_buy_is_worse_lower():
    assert _sl_exit_price(Direction.BUY, 1.0950, SPREAD) == pytest.approx(1.0950 - 0.0001)


def test_sl_exit_price_sell_is_worse_higher():
    assert _sl_exit_price(Direction.SELL, 1.0950, SPREAD) == pytest.approx(1.0950 + 0.0001)


def test_r_multiple_buy_full_win():
    # entry 1.10, sl 1.09 (1R = 0.01), exit at 1.13 -> +3R
    assert _r_multiple(Direction.BUY, 1.10, 1.09, fill_price=1.10, exit_price=1.13) == pytest.approx(3.0)


def test_r_multiple_buy_full_loss():
    assert _r_multiple(Direction.BUY, 1.10, 1.09, fill_price=1.10, exit_price=1.09) == pytest.approx(-1.0)


def test_r_multiple_sell_full_win():
    # entry 1.10, sl 1.11 (1R = 0.01), exit at 1.07 -> +3R
    assert _r_multiple(Direction.SELL, 1.10, 1.11, fill_price=1.10, exit_price=1.07) == pytest.approx(3.0)


def test_r_multiple_reflects_entry_slippage_cost():
    # Same 1R unit (based on strategy's clean entry/sl), but a worse fill
    # price erodes the realized R below the idealized value.
    clean = _r_multiple(Direction.BUY, 1.10, 1.09, fill_price=1.10, exit_price=1.13)
    with_slippage = _r_multiple(Direction.BUY, 1.10, 1.09, fill_price=1.1003, exit_price=1.13)
    assert with_slippage < clean


def test_simulate_fill_buy_limit_fills_on_wick_touch(make_candles):
    candles = make_candles([
        (100, 101, 99, 100),   # doesn't touch 95
        (100, 101, 94, 98),    # low 94 <= 95 -> fills here
        (98, 99, 97, 98),
    ])
    from datetime import timedelta
    expiry = candles[-1].time + timedelta(hours=1)
    fill_index, fill_price = _simulate_fill(Direction.BUY, 95, expiry, candles, 0, NO_COST)
    assert fill_index == 1
    assert fill_price == 95


def test_simulate_fill_returns_none_when_expiry_reached_first(make_candles):
    candles = make_candles([
        (100, 101, 99, 100),
        (100, 101, 99, 100),
    ])
    expiry = candles[0].time  # expires before candle 1
    fill_index, fill_price = _simulate_fill(Direction.BUY, 50, expiry, candles, 0, NO_COST)
    assert fill_index is None
    assert fill_price is None


def test_simulate_resolution_tp_hit(make_candles):
    candles = make_candles([
        (100, 105, 99, 100),
        (100, 115, 99, 110),  # high 115 >= tp 110
    ])
    exit_index, exit_price, reason = _simulate_resolution(Direction.BUY, sl_price=90, tp_price=110, m5_candles=candles, start_index=0, spread=NO_COST)
    assert exit_index == 1
    assert exit_price == 110
    assert reason == "tp"


def test_simulate_resolution_sl_hit(make_candles):
    candles = make_candles([
        (100, 105, 99, 100),
        (100, 101, 85, 90),  # low 85 <= sl 90
    ])
    exit_index, exit_price, reason = _simulate_resolution(Direction.BUY, sl_price=90, tp_price=120, m5_candles=candles, start_index=0, spread=NO_COST)
    assert exit_index == 1
    assert exit_price == 90
    assert reason == "sl"


def test_simulate_resolution_sl_wins_on_ambiguous_same_candle_hit(make_candles):
    # A single wide candle wicks through both SL (90) and TP (120).
    candles = make_candles([
        (100, 125, 85, 100),
    ])
    exit_index, exit_price, reason = _simulate_resolution(Direction.BUY, sl_price=90, tp_price=120, m5_candles=candles, start_index=0, spread=NO_COST)
    assert reason == "sl"


def test_simulate_resolution_none_when_data_runs_out(make_candles):
    candles = make_candles([(100, 105, 99, 100)])
    exit_index, exit_price, reason = _simulate_resolution(Direction.BUY, sl_price=50, tp_price=200, m5_candles=candles, start_index=0, spread=NO_COST)
    assert exit_index is None
    assert reason is None
