from datetime import datetime, timedelta

from run_backtest import DEFAULT_HISTORY_MONTHS, _resolve_lookback_days, _trim_history
from analyzer.backtest.models import PairHistoricalData
from analyzer.strategy.models import Candle


class _Args:
    def __init__(self, years=None, months=None):
        self.years = years
        self.months = months


def test_resolve_lookback_days_defaults_to_debugging_phase_months():
    days = _resolve_lookback_days(_Args())
    assert days == DEFAULT_HISTORY_MONTHS * 30.44


def test_resolve_lookback_days_months_flag_overrides_default():
    assert _resolve_lookback_days(_Args(months=1.0)) == 30.44


def test_resolve_lookback_days_years_flag_overrides_months_and_default():
    assert _resolve_lookback_days(_Args(years=2.0, months=1.0)) == 730.0


def _candles(days_back_list, base):
    return [Candle(time=base - timedelta(days=d), open=1, high=1, low=1, close=1) for d in sorted(days_back_list, reverse=True)]


def test_trim_history_bounds_d1_h4_h1_even_when_data_came_from_a_warm_cache():
    # This is the exact gap the user hit: fetch_pair_history's own
    # cache-hit branch returns the FULL cached range unconditionally,
    # never consulting `years` at all -- so on an already-cached pair
    # (the common case), --years/--months previously did nothing.
    # _trim_history is what actually enforces the window regardless.
    base = datetime(2026, 7, 8)
    d1 = _candles(range(0, 900), base)  # ~2.5 years of daily candles
    h4 = _candles([d + 0.1 for d in range(0, 900)], base)
    h1 = _candles([d + 0.2 for d in range(0, 900)], base)
    data = PairHistoricalData(symbol="EURUSD", d1=d1, h4=h4, h1=h1, m5=[], history_end=base)

    trimmed = _trim_history(data, lookback_days=90)

    assert len(trimmed.d1) < len(d1)
    assert all(c.time >= base - timedelta(days=90) for c in trimmed.d1)
    assert all(c.time >= base - timedelta(days=90) for c in trimmed.h4)
    assert all(c.time >= base - timedelta(days=90) for c in trimmed.h1)
    # m5 is left untouched -- it's a lazy source, not a plain list, in production.
    assert trimmed.m5 is data.m5


def test_trim_history_is_a_noop_on_empty_data():
    data = PairHistoricalData(symbol="EURUSD", d1=[], h4=[], h1=[], m5=[], history_end=datetime(2026, 1, 1))
    assert _trim_history(data, lookback_days=90) is data
