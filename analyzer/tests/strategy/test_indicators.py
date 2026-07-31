from analyzer.strategy.indicators import atr_series


def test_atr_series_is_none_before_period(make_candles):
    candles = make_candles([(100, 105, 95, 100)] * 13)  # only 13 candles
    atrs = atr_series(candles, period=14)
    assert all(v is None for v in atrs)


def test_atr_series_constant_true_range(make_candles):
    # open == close == 100 every candle => TR is constant at high-low = 10
    # for every index (prev_close is always 100 too).
    candles = make_candles([(100, 105, 95, 100)] * 20)
    atrs = atr_series(candles, period=14)

    assert atrs[:13] == [None] * 13
    assert atrs[13] == 10.0
    assert atrs[19] == 10.0


def test_atr_series_reacts_to_a_wide_true_range_candle(make_candles):
    rows = [(100, 105, 95, 100)] * 14 + [(100, 140, 90, 100)]  # TR = 50 on the last one
    candles = make_candles(rows)
    atrs = atr_series(candles, period=14)

    prev = atrs[13]
    expected = (prev * 13 + 50) / 14
    assert atrs[14] == expected
    assert atrs[14] > prev
