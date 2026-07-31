from datetime import datetime, timedelta

import pytest

from analyzer.data import mt5_client as mt5_client_module
from analyzer.data.mt5_client import Mt5Client
from analyzer.strategy.models import Timeframe


_EPOCH = datetime(1970, 1, 1)


def _datetime_with_fixed_utcnow(fixed_now: datetime):
    """A `datetime` subclass whose `.utcnow()` always returns `fixed_now`
    -- used to monkeypatch `mt5_client_module.datetime` so
    `fetch_candles_range`'s "has this bar actually closed yet" check is
    deterministic instead of racing the real wall clock. Everything else
    (`.utcfromtimestamp()`, etc.) is inherited unchanged from the real
    `datetime`."""
    class _Fixed(datetime):
        @classmethod
        def utcnow(cls):
            return fixed_now
    return _Fixed


def _rate(dt: datetime, price: float = 100.0):
    # `dt` is naive and always represents UTC (matching Candle.time's own
    # convention) -- NOT dt.timestamp(), which interprets a naive
    # datetime as local time and would silently corrupt this by whatever
    # the test machine's own timezone offset happens to be.
    return {"time": int((dt - _EPOCH).total_seconds()), "open": price, "high": price + 1, "low": price - 1, "close": price}


class FakeMt5Module:
    """Stand-in for the `MetaTrader5` module -- records calls, returns
    whatever rows the test configures, no live terminal involved."""

    def __init__(self, rates):
        self.rates = rates
        self.from_pos_calls = []
        self.range_calls = []
        self.TIMEFRAME_D1 = "D1"
        self.TIMEFRAME_H4 = "H4"
        self.TIMEFRAME_H1 = "H1"
        self.TIMEFRAME_M5 = "M5"

    def copy_rates_from_pos(self, symbol, timeframe, start_pos, count):
        self.from_pos_calls.append((symbol, timeframe, start_pos, count))
        return self.rates[-count:]

    def copy_rates_range(self, symbol, timeframe, date_from, date_to):
        self.range_calls.append((symbol, timeframe, date_from, date_to))
        return self.rates

    def last_error(self):
        return "fake error"


def test_fetch_candles_requests_one_extra_and_drops_the_last(monkeypatch):
    # MT5's own guarantee: position 0 (the last element of an oldest-first
    # array) is always the current, still-forming bar -- fetch_candles
    # must never hand that one back.
    base = datetime(2026, 1, 1)
    rates = [_rate(base + timedelta(hours=i), price=100 + i) for i in range(6)]  # 6 bars, last is "current"
    fake = FakeMt5Module(rates)
    monkeypatch.setattr(mt5_client_module, "mt5", fake)

    client = Mt5Client("dummy")
    candles = client.fetch_candles("EURUSD", Timeframe.H1, count=5)

    assert len(fake.from_pos_calls) == 1
    symbol, _tf, start_pos, count = fake.from_pos_calls[0]
    assert symbol == "EURUSD" and start_pos == 0 and count == 6  # requested count+1
    assert len(candles) == 5  # returned exactly count, not count+1
    assert candles[-1].time == base + timedelta(hours=4)  # dropped the still-forming 6th bar
    assert all(c.open == 100 + i for i, c in enumerate(candles))


def test_fetch_candles_empty_result_does_not_crash(monkeypatch):
    fake = FakeMt5Module([])
    monkeypatch.setattr(mt5_client_module, "mt5", fake)
    client = Mt5Client("dummy")
    candles = client.fetch_candles("EURUSD", Timeframe.H1, count=5)
    assert candles == []


def test_fetch_candles_range_trims_a_trailing_bar_that_has_not_closed_yet(monkeypatch):
    # Fixed reference "now" rather than the live clock -- deterministic,
    # and avoids sub-second precision mismatches through the int-seconds
    # MT5 timestamp round-trip.
    now = datetime(2026, 7, 25, 12, 0, 0)
    monkeypatch.setattr(mt5_client_module, "datetime", _datetime_with_fixed_utcnow(now))
    # Last bar's own period (1h for H1) hasn't fully elapsed as of "now" --
    # still forming, must be trimmed.
    still_forming_open = now - timedelta(minutes=30)
    closed_open = still_forming_open - timedelta(hours=1)
    rates = [_rate(closed_open, price=1.0), _rate(still_forming_open, price=2.0)]
    fake = FakeMt5Module(rates)
    monkeypatch.setattr(mt5_client_module, "mt5", fake)

    client = Mt5Client("dummy")
    candles = client.fetch_candles_range("EURUSD", Timeframe.H1, closed_open, now)

    assert len(candles) == 1
    assert candles[0].time == closed_open


def test_fetch_candles_range_keeps_a_trailing_bar_that_has_genuinely_closed(monkeypatch):
    now = datetime(2026, 7, 25, 12, 0, 0)
    monkeypatch.setattr(mt5_client_module, "datetime", _datetime_with_fixed_utcnow(now))
    # Last bar's own period (1h) has fully elapsed relative to "now" --
    # a genuine historical backfill, nothing to trim.
    last_open = now - timedelta(hours=2)
    rates = [_rate(last_open - timedelta(hours=1), price=1.0), _rate(last_open, price=2.0)]
    fake = FakeMt5Module(rates)
    monkeypatch.setattr(mt5_client_module, "mt5", fake)

    client = Mt5Client("dummy")
    candles = client.fetch_candles_range("EURUSD", Timeframe.H1, last_open - timedelta(hours=1), now)

    assert len(candles) == 2
    assert candles[-1].time == last_open


def test_fetch_candles_range_empty_result_does_not_crash(monkeypatch):
    fake = FakeMt5Module([])
    monkeypatch.setattr(mt5_client_module, "mt5", fake)
    client = Mt5Client("dummy")
    candles = client.fetch_candles_range("EURUSD", Timeframe.H1, datetime(2026, 1, 1), datetime(2026, 1, 2))
    assert candles == []
