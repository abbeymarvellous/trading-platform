from datetime import timedelta

from analyzer.strategy.models import Candle
from analyzer.strategy.time_utils import first_index_at_or_after, last_closed_index_at_or_before

FLAT = [(100, 105, 95, 100)] * 5


def test_first_index_at_or_after_exact_match(make_candles):
    candles = make_candles(FLAT)
    assert first_index_at_or_after(candles, candles[2].time) == 2


def test_first_index_at_or_after_between_candles(make_candles):
    candles = make_candles(FLAT)
    moment = candles[2].time - timedelta(minutes=1)
    assert first_index_at_or_after(candles, moment) == 2


def test_first_index_at_or_after_past_the_end(make_candles):
    candles = make_candles(FLAT)
    assert first_index_at_or_after(candles, candles[-1].time + timedelta(hours=1)) == len(candles)


def test_last_closed_index_at_or_before_exact_match(make_candles):
    # At the exact instant candle 2 OPENS, it has not closed yet -- only
    # candle 1 (whose own close is proven by candle 2 having begun) is
    # closed. This is the corrected semantic: a candle's own open time
    # alone never proves it's closed (see the lookahead-bug regression
    # test below for the real-world case this protects against).
    candles = make_candles(FLAT)
    assert last_closed_index_at_or_before(candles, candles[2].time) == 1


def test_last_closed_index_at_or_before_between_candles(make_candles):
    # One minute into candle 2's own period is still well before candle
    # 2 closes -- candle 1 remains the last provably-closed one.
    candles = make_candles(FLAT)
    moment = candles[2].time + timedelta(minutes=1)
    assert last_closed_index_at_or_before(candles, moment) == 1


def test_last_closed_index_at_or_before_none_when_before_series_start(make_candles):
    candles = make_candles(FLAT)
    moment = candles[0].time - timedelta(hours=1)
    assert last_closed_index_at_or_before(candles, moment) is None


def test_last_closed_index_at_or_before_last_candle_never_provably_closed(make_candles):
    # The trailing candle of whatever array was passed in can never be
    # proven closed, no matter how far in the future `moment` is -- there
    # is no later candle in THIS array to prove its period has elapsed.
    # This is intentionally conservative: the same function is meant to
    # also gate a live MT5 fetch, where the last returned bar is commonly
    # the current, still-forming one (see the mt5_client.py module notes
    # on `copy_rates_from_pos`'s position-0 convention) -- there is no
    # way to distinguish that case from "this is genuinely closed
    # historical data whose tail just happens to end here" without a
    # later candle to check against, so the function never guesses.
    candles = make_candles(FLAT)
    assert last_closed_index_at_or_before(candles, candles[-1].time + timedelta(hours=5)) == len(candles) - 2


def test_last_closed_index_at_or_before_daily_candle_not_closed_until_next_day_opens():
    """Regression test for the same-day lookahead bug (see
    time_utils.last_closed_index_at_or_before's own docstring): a Daily
    candle labeled 2026-07-02 must never be treated as "closed" at any
    moment still within 2026-07-02 -- only once the 2026-07-03 candle has
    actually begun. This reproduces the exact real-data scenario that
    previously let the backtester derive and confirm a Daily rejection,
    then fire a same-day signal, using that day's own not-yet-final
    high/low/close (Volatility 75 Index, backtest_reports trade with
    signal_time=2026-07-02T12:05:00 and daily_rejection_date=2026-07-02
    -- the D1 candle's real close is 2026-07-03T00:00:00)."""
    from datetime import datetime

    base = datetime(2026, 7, 1)
    candles = [
        Candle(time=base, open=100, high=105, low=95, close=100),
        # "2026-07-02" candle -- its full day's H/L/C, exactly as a real
        # D1 bar would eventually report once actually closed.
        Candle(time=base + timedelta(days=1), open=47491.92, high=49822.1, low=46831.42, close=49234.6),
        # "2026-07-03" candle -- its mere existence/open time is what
        # proves July 2nd's candle has actually finished forming.
        Candle(time=base + timedelta(days=2), open=49234.6, high=50000, low=49000, close=49500),
    ]
    july2 = candles[1].time
    july3 = candles[2].time

    for as_of in (july2, july2 + timedelta(hours=1), july2 + timedelta(hours=12), july2 + timedelta(hours=23, minutes=59)):
        idx = last_closed_index_at_or_before(candles, as_of)
        assert idx == 0, (
            f"July 2 candle was incorrectly treated as closed at as_of_time={as_of} "
            f"(index {idx}) -- its true close is {july3}, still {july3 - as_of} away"
        )

    # Only once the July 3 candle has actually opened does July 2 count as closed.
    assert last_closed_index_at_or_before(candles, july3) == 1
    assert last_closed_index_at_or_before(candles, july3 + timedelta(hours=1)) == 1
