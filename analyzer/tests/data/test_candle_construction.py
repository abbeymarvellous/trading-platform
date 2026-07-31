from datetime import datetime, timedelta

import pytest

from analyzer.data.candle_construction import (
    _is_us_dst,
    construct_d1_series,
    construct_h4_series,
    construct_series,
    snap_to_grid,
)
from analyzer.strategy.models import Candle, Timeframe

# tests/conftest.py's make_candle fixture takes `i` (hours from a fixed
# BASE), not an arbitrary explicit time -- build candles directly here
# instead, since every test in this module needs full control over the
# exact timestamp (grid-boundary behavior is the entire point).


def _candle(t: datetime, o=100.0, h=101.0, l=99.0, c=100.5):
    return Candle(time=t, open=o, high=h, low=l, close=c)


def _h1(start: datetime, hours: int):
    return [_candle(start + timedelta(hours=i), o=100 + i, h=101 + i, l=99 + i, c=100.5 + i) for i in range(hours)]


# -- snap_to_grid: Deriv (fixed constant) -----------------------------

def test_snap_to_grid_deriv_h4_snaps_to_residue_1():
    # Confirmed empirically on two independent Deriv synthetics this
    # session (Volatility 75 and Volatility 25 Index).
    assert snap_to_grid(datetime(2026, 4, 22, 19, 0), Timeframe.H4, "deriv") == datetime(2026, 4, 22, 17, 0)
    assert snap_to_grid(datetime(2026, 4, 22, 17, 0), Timeframe.H4, "deriv") == datetime(2026, 4, 22, 17, 0)
    assert snap_to_grid(datetime(2026, 4, 22, 0, 0), Timeframe.H4, "deriv") == datetime(2026, 4, 21, 21, 0)


def test_snap_to_grid_deriv_d1_snaps_to_21_00():
    assert snap_to_grid(datetime(2026, 6, 24, 0, 0), Timeframe.D1, "deriv") == datetime(2026, 6, 23, 21, 0)
    assert snap_to_grid(datetime(2026, 6, 23, 21, 0), Timeframe.D1, "deriv") == datetime(2026, 6, 23, 21, 0)


def test_snap_to_grid_deriv_never_depends_on_dst():
    # Deriv synthetics are 24/7 with no real trading session -- same
    # calendar-hour input must resolve identically in July and January.
    july = snap_to_grid(datetime(2026, 7, 20, 19, 0), Timeframe.H4, "deriv")
    january = snap_to_grid(datetime(2026, 1, 20, 19, 0), Timeframe.H4, "deriv")
    assert july.hour == january.hour == 17


# -- snap_to_grid: forex.com (DST-dependent) --------------------------

def test_snap_to_grid_forex_h4_dst_vs_standard_time():
    # Confirmed empirically on GBPUSD: July (DST) resolves to hour%4==1,
    # January (standard time) resolves to hour%4==2 -- a clean 1-hour
    # shift, the DST signature.
    dst = snap_to_grid(datetime(2026, 7, 20, 19, 0), Timeframe.H4, "forex_com")
    standard = snap_to_grid(datetime(2026, 1, 15, 8, 0), Timeframe.H4, "forex_com")
    assert dst.hour % 4 == 1
    assert standard.hour % 4 == 2


def test_is_us_dst_matches_known_2026_transition_dates():
    # 2026 US DST: begins 2nd Sunday of March (the 8th), ends 1st Sunday
    # of November (the 1st). Cross-checking zoneinfo's own resolution
    # against these independently-known dates, not just trusting it blind.
    assert _is_us_dst(datetime(2026, 3, 7).date()) is False   # day before transition
    assert _is_us_dst(datetime(2026, 3, 8).date()) is True    # transition day itself
    assert _is_us_dst(datetime(2026, 7, 1).date()) is True    # deep summer
    assert _is_us_dst(datetime(2026, 11, 1).date()) is False  # transition day itself (falls back)
    assert _is_us_dst(datetime(2026, 12, 1).date()) is False  # deep winter


def test_construct_series_forex_handles_a_real_dst_transition_without_crashing_or_drifting():
    # The actual bug this test guards against: an earlier version of this
    # function snapped ONCE at the start and then stepped blindly by
    # span_hours, silently drifting out of phase after crossing a DST
    # transition (caught by testing exactly this scenario, not assumed
    # safe). Spans the 2026 spring-forward transition (March 8).
    start = datetime(2026, 3, 1)
    h1 = _h1(start, hours=24 * 20)  # 20 days, comfortably straddling the transition
    h4 = construct_h4_series(h1, "forex_com")

    # Every emitted candle's own hour must be valid for ITS OWN date --
    # i.e. no stale, pre-transition-phase candles surviving past the
    # transition (which is what "drifting" would look like).
    for c in h4:
        expected_anchor_hour = 1 if _is_us_dst(c.time.date()) else 2
        assert c.time.hour % 4 == expected_anchor_hour, (
            f"{c.time} has hour%4={c.time.hour % 4}, expected {expected_anchor_hour} "
            f"for its own date's DST status -- series has drifted out of phase"
        )

    # And every candle before the transition should differ from those
    # after it -- proving the shift is actually exercised, not just
    # trivially true because nothing ever crosses hour%4==2.
    before = [c for c in h4 if c.time.date() < datetime(2026, 3, 8).date()]
    after = [c for c in h4 if c.time.date() > datetime(2026, 3, 9).date()]
    assert before and after
    assert all(c.time.hour % 4 == 2 for c in before)
    assert all(c.time.hour % 4 == 1 for c in after)


# -- construct_series: aggregation correctness -------------------------

def test_construct_h4_series_aggregates_ohlc_correctly():
    start = datetime(2026, 6, 1, 21, 0)  # a valid Deriv H4 boundary (21 % 4 == 1)
    h1 = _h1(start, hours=4)
    h4 = construct_h4_series(h1, "deriv")
    assert len(h4) == 1
    c = h4[0]
    assert c.time == start
    assert c.open == h1[0].open
    assert c.close == h1[3].close
    assert c.high == max(b.high for b in h1)
    assert c.low == min(b.low for b in h1)


def test_construct_series_never_emits_a_window_missing_any_constituent_h1_bar():
    # This is what makes Item 3 (the live scheduler's still-forming-bar
    # bug) resolve as a side effect of construction, GIVEN
    # mt5_client.fetch_candles' own fix ensures the H1 series itself never
    # includes a still-forming bar -- verified directly here at the
    # construction layer, not assumed.
    start = datetime(2026, 6, 1, 21, 0)
    h1 = _h1(start, hours=4 * 5 + 2)  # 5 complete H4 windows + 2 extra (incomplete 6th) hours
    h4 = construct_h4_series(h1, "deriv")
    assert len(h4) == 5
    last_window_end = h4[-1].time + timedelta(hours=4)
    assert last_window_end <= h1[-1].time + timedelta(hours=1)


def test_construct_series_empty_input_returns_empty():
    assert construct_h4_series([], "deriv") == []
    assert construct_d1_series([], "forex_com") == []


def test_construct_series_rejects_unknown_broker_source():
    h1 = _h1(datetime(2026, 6, 1), hours=4)
    with pytest.raises(ValueError):
        construct_series(h1, Timeframe.H4, "not_a_real_broker")
