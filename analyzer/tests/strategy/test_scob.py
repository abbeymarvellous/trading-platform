from datetime import datetime, timedelta

from analyzer.strategy.models import Candle, Direction, EmittedSignalInfo
from analyzer.strategy.scob import (
    derive_scob_signals,
    detect_scobs,
    has_resolved,
    is_in_drawdown_zone,
)

BASE = datetime(2026, 1, 1)


def m5(rows, start=0):
    return [Candle(time=BASE + timedelta(minutes=5 * (start + i)), open=o, high=h, low=l, close=c)
            for i, (o, h, l, c) in enumerate(rows)]


def make_parent(direction, entry_price, sl_price, tp_price, emitted_at=BASE):
    return EmittedSignalInfo(
        entry_type="RBS", direction=direction, entry_price=entry_price, sl_price=sl_price,
        tp_price=tp_price, emitted_at=emitted_at, reset_at=BASE,
    )


def test_is_in_drawdown_zone_true_when_strictly_between_for_buy():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    assert is_in_drawdown_zone(parent, 105) is True


def test_is_in_drawdown_zone_false_outside_zone_for_buy():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    assert is_in_drawdown_zone(parent, 115) is False  # above entry
    assert is_in_drawdown_zone(parent, 95) is False   # below SL


def test_is_in_drawdown_zone_works_for_sell_orientation():
    parent = make_parent(Direction.SELL, entry_price=100, sl_price=110, tp_price=70)
    assert is_in_drawdown_zone(parent, 105) is True
    assert is_in_drawdown_zone(parent, 95) is False
    assert is_in_drawdown_zone(parent, 115) is False


def test_has_resolved_true_when_sl_touched_after_emission():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    candles = m5([(105, 106, 99, 104)], start=1)  # low 99 <= sl 100
    assert has_resolved(parent, candles) is True


def test_has_resolved_true_when_tp_touched_after_emission():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    candles = m5([(135, 141, 134, 138)], start=1)  # high 141 >= tp 140
    assert has_resolved(parent, candles) is True


def test_has_resolved_false_when_neither_touched():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    candles = m5([(105, 108, 102, 106)], start=1)
    assert has_resolved(parent, candles) is False


def test_has_resolved_ignores_candles_before_emission():
    emitted_at = BASE + timedelta(minutes=15)
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140, emitted_at=emitted_at)
    # this candle touches SL but is BEFORE emitted_at -- must not count
    candles = m5([(105, 106, 99, 104), (105, 106, 99, 104), (105, 106, 99, 104), (108, 109, 107, 108)])
    assert has_resolved(parent, candles) is False


def test_detect_scobs_bullish_sweep_then_mini_bos():
    candles = m5([
        (100, 101, 98, 99),     # c1
        (99, 100, 95, 97),      # c2: sweeps c1's low (95 < 98)
        (97, 103, 96, 102),     # c3: closes above c2's high (100) with a body
    ])
    results = detect_scobs(Direction.BUY, candles)
    assert len(results) == 1
    assert results[0].entry_price == 100  # c2's high (near edge)
    assert results[0].sweep_candle_index == 1
    assert results[0].confirmation_candle_index == 2


def test_detect_scobs_bearish_sweep_then_mini_bos():
    candles = m5([
        (100, 102, 99, 101),    # c1
        (101, 105, 100, 103),   # c2: sweeps c1's high (105 > 102)
        (103, 104, 97, 98),     # c3: closes below c2's low (100) with a body
    ])
    results = detect_scobs(Direction.SELL, candles)
    assert len(results) == 1
    assert results[0].entry_price == 100  # c2's low (near edge)


def test_detect_scobs_no_match_when_swept_but_not_confirmed():
    candles = m5([
        (100, 101, 98, 99),
        (99, 100, 95, 97),      # sweeps c1's low
        (97, 99, 96, 98),       # does NOT close above c2's high (100)
    ])
    assert detect_scobs(Direction.BUY, candles) == []


def test_detect_scobs_no_match_when_confirmed_but_not_swept():
    candles = m5([
        (100, 101, 98, 99),
        (99, 101, 98.5, 100),   # does NOT sweep c1's low (98.5 > 98)
        (100, 105, 99, 104),    # closes beyond c2's high anyway
    ])
    assert detect_scobs(Direction.BUY, candles) == []


def test_detect_scobs_finds_multiple_in_sequence():
    candles = m5([
        (100, 101, 98, 99),     # c1 (index 0)
        (99, 100, 95, 97),      # c2 (index 1): sweep
        (97, 103, 96, 102),     # c3 (index 2): confirm -- SCOB #1
        (102, 103, 101, 102),   # c1' (index 3)
        (102, 103, 99, 100),    # c2' (index 4): sweep (99 < 101)
        (100, 108, 99, 107),    # c3' (index 5): confirm -- SCOB #2
    ])
    results = detect_scobs(Direction.BUY, candles)
    assert len(results) == 2
    assert results[0].sweep_candle_index == 1
    assert results[1].sweep_candle_index == 4


def test_detect_scobs_respects_start_index():
    candles = m5([
        (100, 101, 98, 99),     # c1 (index 0)
        (99, 100, 95, 97),      # c2 (index 1): would sweep+confirm...
        (97, 103, 96, 102),     # c3 (index 2): ...but starts scanning at index 2
    ])
    assert detect_scobs(Direction.BUY, candles, start_index=2) == []


def test_derive_scob_signals_empty_when_resolved():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    candles = m5([
        (105, 106, 99, 100),    # SL already touched
        (100, 101, 98, 99),
        (99, 100, 95, 97),
        (97, 103, 96, 102),
    ], start=1)
    assert derive_scob_signals(parent, candles, current_price=105) == []


def test_derive_scob_signals_empty_when_outside_drawdown_zone():
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=100, tp_price=140)
    candles = m5([
        (100, 101, 98, 99),
        (99, 100, 95, 97),
        (97, 103, 96, 102),
    ], start=1)
    assert derive_scob_signals(parent, candles, current_price=115) == []  # above entry, not in drawdown


def test_derive_scob_signals_returns_scobs_when_gates_pass():
    emitted_at = BASE
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=90, tp_price=140, emitted_at=emitted_at)
    candles = m5([
        (100, 101, 98, 99),     # c1, after emission
        (99, 100, 95, 97),      # c2: sweep
        (97, 103, 96, 102),     # c3: confirm
    ], start=1)
    results = derive_scob_signals(parent, candles, current_price=105)
    assert len(results) == 1
    assert results[0].entry_price == 100


def test_derive_scob_signals_excludes_a_stale_scob_from_a_separate_price_excursion():
    # Regression test for a real bug found via a live backtest: price
    # runs well ABOVE the parent's own entry (into profit territory,
    # outside the drawdown zone entirely), forms a structurally valid
    # SCOB there (entry_price=122, nowhere near the drawdown zone
    # (90,110)), then drops back down into drawdown much later. Because
    # detect_scobs re-scans the WHOLE window back to emitted_at on every
    # call, with no notion of price level, that stale, out-of-zone SCOB
    # would otherwise resurface the moment current_price happens to dip
    # back into the zone -- producing an add-on priced in PROFIT
    # territory, not between entry and SL. Only the genuinely in-zone
    # SCOB (entry_price=106) should ever be returned.
    emitted_at = BASE
    parent = make_parent(Direction.BUY, entry_price=110, sl_price=90, tp_price=140, emitted_at=emitted_at)
    candles = m5([
        (115, 116, 113, 114),   # c1, after emission -- already well above entry (110)
        (114, 122, 110, 113),   # c2: sweeps c1's low (110 < 113) -- STALE SCOB's own sweep
        (113, 125, 112, 124),   # c3: confirms (124 > c2.high=122) -- STALE SCOB, entry_price=122 (profit territory)
        (124, 125, 104, 105),   # c4: price drops back into the drawdown zone (90,110)
        (105, 106, 102, 103),   # c5: sweeps c4's low (102 < 104) -- LEGITIMATE SCOB's own sweep
        (103, 109, 102, 108),   # c6: confirms (108 > c5.high=106) -- LEGITIMATE SCOB, entry_price=106 (in drawdown)
    ], start=1)
    results = derive_scob_signals(parent, candles, current_price=105)
    assert [r.entry_price for r in results] == [106]
