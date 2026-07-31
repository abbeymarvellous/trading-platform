import logging
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from analyzer.backtest import simulator as simulator_module
from analyzer.backtest.models import SpreadModel
from analyzer.backtest.simulator import _pair_stopped_out_asof, _resolve_main_trade, run_backtest, simulate_main_trade, simulate_scob_addons, StaticM5Source
from analyzer.strategy.models import Candle, Direction, EmittedSignalInfo, SignalDraft, ReasoningTrail
from analyzer.strategy.scob import derive_scob_signals

from tests.strategy.test_derive_pair_state import FLAT_ROW, build_aligned_candles, build_aligned_candles_for_backtest, make_config, series

NO_COST = SpreadModel()


def m5_series(base, rows):
    return [Candle(time=base + timedelta(minutes=5 * i), open=o, high=h, low=l, close=c) for i, (o, h, l, c) in enumerate(rows)]


def flat_m5_series(start, end, step=timedelta(minutes=5), price=105.0):
    """Flat (no SL/TP touch) candles covering [start, end] on the 5-minute
    grid -- used to force the growing-window loop to grow past its
    initial span before a trade resolves (or exhaust history_end without
    resolving at all)."""
    candles = []
    t = start
    while t <= end:
        candles.append(Candle(time=t, open=price, high=price + 1, low=price - 1, close=price))
        t += step
    return candles


class RecordingM5Source:
    """Wraps a plain candle list with the same `get_range` interface
    `LazyM5Cache` exposes, recording every call so tests can assert on
    the window-growth loop's fetch pacing."""

    def __init__(self, candles):
        self._candles = candles
        self.calls = []

    def get_range(self, date_from, date_to):
        self.calls.append((date_from, date_to))
        return [c for c in self._candles if date_from <= c.time <= date_to]


def test_simulate_main_trade_fills_and_hits_tp():
    from datetime import datetime
    draft = SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=170.0, entry_type="RBS", expiry_time=datetime(2026, 1, 1, 12, 0), reasoning=ReasoningTrail(),
    )

    candles = m5_series(datetime(2026, 1, 1, 0, 0), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),   # dips to fill the 110 limit
        (105, 180, 104, 175),   # rallies through TP (170)
    ])
    trade = simulate_main_trade(draft, candles, 0, NO_COST)
    assert trade.filled_at == candles[1].time
    assert trade.fill_price == 110.0
    assert trade.exit_reason == "tp"
    assert trade.r_multiple == pytest.approx(3.0)


def test_simulate_main_trade_expires_unfilled_past_expiry():
    from datetime import datetime
    expiry = datetime(2026, 1, 1, 0, 10)
    draft = SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=50.0, sl_price=40.0,
        tp_price=80.0, entry_type="RBS", expiry_time=expiry, reasoning=ReasoningTrail(),
    )
    candles = m5_series(datetime(2026, 1, 1, 0, 0), [
        (130, 131, 129, 130),
        (130, 131, 129, 130),
        (130, 131, 129, 130),  # never dips to 50, and this is past expiry anyway
    ])
    trade = simulate_main_trade(draft, candles, 0, NO_COST)
    assert trade.filled_at is None
    assert trade.exit_reason == "expired_unfilled"
    assert trade.r_multiple is None


def test_simulate_scob_addons_respects_the_risk_cap():
    from datetime import datetime
    base = datetime(2026, 1, 1, 0, 0)
    parent_signal = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.0, sl_price=90.0, tp_price=200.0,
        emitted_at=base, reset_at=base,
    )
    from analyzer.backtest.models import SimulatedTrade
    parent_trade = SimulatedTrade(
        pair_symbol="EURUSD", entry_type="RBS", direction=Direction.BUY, entry_price=110.0,
        sl_price=90.0, tp_price=200.0, signal_time=base, expiry_time=base + timedelta(days=1),
        filled_at=base, fill_price=110.0,
    )
    # Two clean SCOB patterns, both well within the parent's drawdown zone (90-110).
    candles = m5_series(base, [
        (105, 106, 104, 105),
        (105, 106, 95, 97),      # sweep #1
        (97, 108, 96, 107),      # confirm #1 -> SCOB entry at 106 (c2's high)
        (107, 108, 106, 107),
        (107, 108, 96, 98),      # sweep #2
        (98, 109, 97, 108.5),    # confirm #2 -> SCOB entry at 108 (close must strictly exceed c2's high of 108)
    ])
    parent_trade.exit_time = candles[-1].time  # setup resolves at the end of this window

    addons = simulate_scob_addons(
        parent_signal, parent_trade, candles, NO_COST,
        # risk_pct is a fraction (0.02 = 2%); scob_stacking_risk_cap_pct
        # is a whole-number percentage (5 = 5%, same convention as the
        # EA's max_total_risk_pct) -- parent (0.02) + SCOB #1 (0.02) =
        # 0.04, fits within the cap's 0.05 fraction; adding SCOB #2's
        # 0.02 would bring it to 0.06, which exceeds it.
        risk_pct=0.02, scob_stacking_risk_cap_pct=5,
    )

    assert len(addons) == 2
    assert addons[0].exit_reason != "capped_excluded"
    assert addons[1].exit_reason == "capped_excluded"


def test_run_backtest_reaches_a_trade_on_the_happy_path():
    d1, h4, h1 = build_aligned_candles_for_backtest()
    config = make_config()
    # Signal creation is now correctly gated on the Daily candle's real
    # close (d1[16].time + 24h), not its own open -- see
    # build_aligned_candles_for_backtest's own docstring. M5 data has to
    # be positioned relative to THAT moment, not h1[16].time (where the
    # H4/H1 structure itself formed, well before the gate opens). And the
    # M5 fill-check window itself only opens an hour later still -- at
    # the CLOSE of h1_candles[h1_index] (the candle whose own OPEN is
    # signal_ready_at), not that candle's open -- see run_backtest's own
    # m5_as_of_time comment for why the fill-check can't use M5 data from
    # inside that same still-forming candle.
    signal_ready_at = d1[16].time + timedelta(hours=24)
    m5 = m5_series(signal_ready_at + timedelta(hours=1) - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),
        (105, 300, 104, 250),
    ])

    result = run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="baseline")

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.entry_type == "RBS"
    assert trade.entry_price == pytest.approx(110.01)
    assert trade.exit_reason == "tp"
    assert trade.config_label == "baseline"


def test_run_backtest_does_not_fill_using_m5_data_from_before_the_confirming_h1_candles_own_close():
    # Real Volatility 75 Index case (2026-06-09/06-10). The signal's own
    # H1 candle (the one at signal_ready_at, h1[36] here) is included
    # FULLY -- open through close -- in the h1_slice state derivation
    # sees, i.e. strategy logic is correctly told "this candle has
    # already closed." But `run_backtest` used to bound the M5
    # fill-check window with `as_of_time = h1_candles[h1_index].time`,
    # this candle's own OPEN -- a full hour before it actually closes.
    # In the real trade, that candle's own low dipped to the entry price
    # in its first few minutes (before its close, which is what actually
    # confirmed the breakout), and the pre-fix simulator filled on that
    # early intra-candle wick: signal_time == filled_at, to the minute.
    # The real fill only happened ~8 hours later, on a genuine retest.
    #
    # h1[36] here models exactly that shape: opens/closes above the
    # entry level (110.01) but wicks down through it intra-candle before
    # recovering. M5 data touches the entry 5 minutes in (00:05) -- which
    # the pre-fix code would have used as the fill, since its own bound
    # (this candle's OPEN, 00:00) let that early candle count -- then
    # stays clear of the level through this candle's own true close
    # (01:00) and for another hour after, before a genuine retest at
    # 02:00 (matching h1[37]'s own flat aggregate).
    d1, h4, h1 = build_aligned_candles_for_backtest()
    config = make_config()
    h1 = list(h1)
    h1[36] = replace(h1[36], open=120, high=125, low=108, close=122)

    m5 = m5_series(datetime(2026, 1, 18, 0, 0), [
        (120, 122, 118, 119),  # 00:00 -- h1[36]'s own open; doesn't itself touch
        (119, 121, 108, 112),  # 00:05 -- touches 110.01; this is the pre-fix spurious "fill"
        (112, 124, 111, 122),  # 00:10 -- moves away, no touch
        (122, 124, 119, 121),  # 00:15
        (121, 123, 118, 120),  # 00:20
        (120, 123, 117, 121),  # 00:25
        (121, 124, 118, 122),  # 00:30
        (122, 125, 119, 123),  # 00:35
        (123, 124, 118, 120),  # 00:40
        (120, 123, 117, 121),  # 00:45
        (121, 124, 119, 122),  # 00:50
        (122, 123, 118, 122),  # 00:55 -- end of h1[36]'s own hour
        (122, 123, 117, 120),  # 01:00 -- h1[36]'s TRUE close; still clear of 110.01
        (120, 122, 116, 119),  # 01:05
        (119, 122, 115, 118),  # 01:10
        (118, 121, 116, 119),  # 01:15
        (119, 122, 117, 120),  # 01:20
        (120, 122, 116, 118),  # 01:25
        (118, 121, 115, 119),  # 01:30
        (119, 122, 116, 120),  # 01:35
        (120, 121, 115, 118),  # 01:40
        (118, 120, 114, 117),  # 01:45
        (117, 119, 114, 116),  # 01:50
        (116, 118, 113, 115),  # 01:55
        (100, 105, 95, 100),   # 02:00 -- genuine retest (matches h1[37]'s own flat range)
        (100, 105, 95, 100),   # 02:05
        (100, 300, 95, 250),   # 02:10 -- rallies to TP
    ])

    result = run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="no_lookahead")

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.entry_type == "RBS"
    assert trade.entry_price == pytest.approx(110.01)
    # Must NOT be the spurious 00:05 touch -- signal_time itself must
    # reflect h1[36]'s TRUE close (01:00), not its open (00:00).
    assert trade.signal_time == datetime(2026, 1, 18, 1, 5)
    assert trade.filled_at == datetime(2026, 1, 18, 2, 0)
    assert trade.exit_reason == "tp"


def test_simulate_scob_addons_inherits_the_m5_lookahead_fix_via_emitted_at():
    # Real Volatility 75 Index case, the exact June 9/10 RBS trade above:
    # pre-fix, 15 SCOB add-ons were recorded with entry_price ABOVE the
    # parent's own entry -- which should be structurally impossible, since
    # derive_scob_signals gates on is_in_drawdown_zone (current price
    # strictly between entry and SL). Traced precisely: SCOB's own scan
    # window is anchored to `parent.emitted_at` (== main_trade.filled_at),
    # which was wrong (far too early) under the same bug
    # test_run_backtest_does_not_fill... fixes. That illegitimately long
    # window let detect_scobs find a genuine sweep+BOS candlestick
    # pattern sitting ABOVE the entry price, from back when price was
    # still noisy right after the spurious fill.
    #
    # UPDATED (a later session): the original version of this test
    # concluded "no separate SCOB-specific fix was needed" -- disproven
    # by a real backtest later (see
    # test_simulate_scob_addons_excludes_a_stale_out_of_zone_pattern_even_with_correct_emitted_at
    # below, the June 5 Volatility 75 Index case): a GENUINE, correctly-
    # timed trade can still see price legitimately run outside the
    # drawdown zone and back, which `emitted_at` timing alone can never
    # prevent, since detect_scobs re-validates against sweep+BOS geometry
    # only, never against price level (see derive_scob_signals's own
    # per-candidate is_in_drawdown_zone filter, added because of that
    # finding). With that filter in place, this scenario is now doubly
    # protected -- `buggy_addons` (the deliberately-wrong, too-early
    # emitted_at) is filtered to empty by the per-candidate check alone,
    # not just by the emitted_at fix; both are exercised below so a
    # regression in EITHER layer is still caught here.
    base = datetime(2026, 1, 1, 10, 0)
    draft = SignalDraft(
        pair_id=1, pair_symbol="TEST", direction=Direction.BUY, entry_price=200.0, sl_price=150.0,
        tp_price=350.0, entry_type="RBS", expiry_time=base + timedelta(hours=48), reasoning=ReasoningTrail(),
    )

    rows = [
        (210, 215, 208, 212),  # 10:00 -- h1 candle's own open
        (212, 214, 199, 205),  # 10:05 -- touches entry (199<=200); pre-fix spurious "fill" here
        (205, 230, 204, 225),  # 10:10 -- c1 of a sweep+BOS pattern, entirely above entry
        (225, 232, 203, 210),  # 10:15 -- c2 sweeps c1's low (203<204)
        (210, 236, 209, 233),  # 10:20 -- c3 confirms (233 > c2.high=232) -- entry_price=232, above 200
    ] + [
        (233, 234, 228, 230), (230, 231, 226, 228), (228, 229, 224, 226), (226, 227, 222, 224),
        (224, 225, 220, 222), (222, 223, 218, 220), (220, 221, 216, 218),  # 10:25-10:55
        (218, 219, 214, 216),  # 11:00 -- h1 candle's TRUE close
    ] + [(215, 216, 212, 214)] * 20 + [   # stays flat, clear of both entry and SL for a long stretch
        (214, 215, 194, 196),  # a genuine dip -- close 196, truly in the drawdown zone (150 < 196 < 200)
        (196, 210, 195, 205),  # recovers
    ] + [(210, 211, 208, 209)] * 5 + [
        (209, 210, 198, 202),  # genuine retest -- touches entry, stays clear of SL
        (202, 400, 201, 350),  # rallies straight to TP, no further drawdown
    ]
    m5_data = m5_series(base, rows)
    source = StaticM5Source(m5_data)
    history_end = m5_data[-1].time

    old_as_of_time = base                        # pre-fix: h1 candle's OPEN
    new_as_of_time = base + timedelta(hours=1)    # post-fix: h1 candle's TRUE CLOSE

    old_trade, old_window = _resolve_main_trade(draft, source, old_as_of_time, history_end, NO_COST)
    new_trade, new_window = _resolve_main_trade(draft, source, new_as_of_time, history_end, NO_COST)

    emitted_old = EmittedSignalInfo(
        entry_type=draft.entry_type, direction=draft.direction, entry_price=draft.entry_price,
        sl_price=draft.sl_price, tp_price=draft.tp_price, emitted_at=old_trade.filled_at, reset_at=old_as_of_time,
    )
    emitted_new = EmittedSignalInfo(
        entry_type=draft.entry_type, direction=draft.direction, entry_price=draft.entry_price,
        sl_price=draft.sl_price, tp_price=draft.tp_price, emitted_at=new_trade.filled_at, reset_at=new_as_of_time,
    )

    # Even with the deliberately-wrong (too-early) emitted_at, the
    # per-candidate drawdown-zone filter in derive_scob_signals now
    # excludes the stale, above-entry pattern on its own -- this is what
    # the analyzer would have ACTUALLY done pre-emitted_at-fix, had the
    # per-candidate filter existed then too. Both real bugs are now
    # independently closed.
    buggy_addons = simulate_scob_addons(emitted_old, old_trade, old_window, NO_COST, 0.01, 2.0)
    assert buggy_addons == []
    assert all(a.entry_price <= draft.entry_price for a in buggy_addons)  # is_in_drawdown_zone's own contract, now actually enforced per-candidate

    fixed_addons = simulate_scob_addons(emitted_new, new_trade, new_window, NO_COST, 0.01, 2.0)
    assert fixed_addons == []


def test_simulate_scob_addons_excludes_a_stale_out_of_zone_pattern_even_with_correct_emitted_at():
    # Real Volatility 75 Index case, 2026-06-05: the RBS buy at
    # entry=29957.61/sl=29474.82 (entry_type h4_breakout_level=OCL
    # 29570.375, path=rule_b_shifted -- unrelated to this bug). Unlike
    # the sibling test above, `emitted_at` here is CORRECT (matches the
    # trade's own genuine fill) -- there is no fill-timing bug at all.
    # Price simply, legitimately ran well above entry for several hours
    # (a real rally, not a fill artifact), forming a genuine sweep+BOS
    # pattern up there, then genuinely pulled back into the drawdown
    # zone hours later. Before derive_scob_signals's own per-candidate
    # is_in_drawdown_zone filter existed, this reproduced 15 SCOB
    # add-ons priced ABOVE the parent's own entry (i.e. already in
    # profit territory) in a real backtest -- proving the emitted_at fix
    # alone was never sufficient, contrary to this test file's own
    # earlier conclusion (see the sibling test's own updated comment).
    base = datetime(2026, 1, 1, 8, 0)
    parent = EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=200.0, sl_price=150.0,
        tp_price=350.0, emitted_at=base, reset_at=base,
    )
    rows = [
        (215, 216, 213, 214),   # 08:00, after emission -- already well above entry (200)
        (214, 222, 210, 213),   # 08:05: sweeps c1's low (210<213) -- STALE SCOB's own sweep
        (213, 225, 212, 224),   # 08:10: confirms (224 > c2.high=222) -- STALE SCOB, entry_price=222 (profit territory)
    ] + [(220, 221, 218, 219)] * 30 + [   # stays flat, well clear of both zones for hours
        (219, 220, 195, 196),   # a genuine, much-later drop back into the drawdown zone (150,200)
        (196, 197, 192, 193),   # sweeps the previous candle's low (192<195) -- LEGITIMATE SCOB's own sweep
        (193, 199, 191, 198),   # confirms (198 > c2.high=197) -- LEGITIMATE SCOB, entry_price=197 (in drawdown)
    ]
    m5_data = m5_series(base, rows)

    current_price = m5_data[-1].close  # 198 -- genuinely in the drawdown zone (150,200) at scan time
    results = derive_scob_signals(parent, m5_data, current_price)
    assert [round(r.entry_price, 2) for r in results] == [197.0]


def test_run_backtest_places_independent_trades_for_two_concurrent_cycles():
    # Step 4: two independent, valid 4H structures within the same daily
    # bias (A resolves original at H4 index 17, B wins Rule B later at
    # index 21 -- identical candles to test_derive_pair_cycles.py's own
    # construction, already verified there). Both share the SAME H1
    # breakout structure (formed early enough to predate A's own cutoff,
    # broken out well before B's own, later one) -- proving multiple
    # pending orders coexist for one pair, not just that Rule B picks a
    # single winner.
    #
    # Post-lookahead-fix note: neither cycle is usable until the Daily
    # candle actually closes (index 16's own close, 24h after
    # t_daily_reject -- see build_aligned_candles_for_backtest's own
    # docstring), so B's own H4 structure (indices 14-17 for A) is padded
    # with 4 flat H4 candles before it forms -- otherwise both cycles
    # would become eligible at the exact same instant the Daily candle
    # closes, collapsing the very distinction ("A forms, THEN B forms
    # later") this test exists to cover.
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), [FLAT_ROW] * 14 + [
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
        (100.5, 116, 89, 105),  # rejection confirms here (index 16) -- open AND close both above 100.01
    ] + [FLAT_ROW])  # trailing candle -- proves index 16 has actually closed
    t_daily_reject = d1[16].time
    gate_opens_at = t_daily_reject + timedelta(hours=24)  # Daily candle's true close
    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),      # 14: key level A, alignment ~110.01
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout A -> anchor_A, zone [90,112]
        (118, 119, 95, 115),      # 17: A resolves here (original, same-candle mitigate+confirm)
    ] + [FLAT_ROW] * 4 + [        # 18-21: padding -- pushes B's own formation past the Daily gate
        (480, 500, 479, 495),     # 22: bullish, far away in price -- forms key level B with next candle
        (495.02, 496, 400, 405),  # 23: bearish -> key level B, alignment ~495.01
        (405, 520, 404, 515),     # 24: breakout of B (close 515 > 495.01) -> anchor_B, zone [400,520]
        (515, 516, 405, 510),     # 25: touches zone [400,520] AND closes 510 > 495.01, same candle -> B resolves
    ] + [FLAT_ROW] * 10)  # trailing candles -- proves index 25 (and the Daily candle) have closed
    h1_base = h4[17].time - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),      # 14: H1 key level c1
        (110.02, 112, 90, 95),    # 15: H1 key level c2, alignment ~110.01
        (113, 125, 112, 120),     # 16: breakout (close 120 > 110.01) -- predates A's cutoff, well before B's
        (120, 130, 115, 128),     # 17: stays above -- plain RBS, no invalidation
    ] + [FLAT_ROW] * 100)  # extended -- the walk needs to actually reach past B's own (now later) formation

    config = make_config()
    # The M5 fill-check window opens an hour after gate_opens_at (the
    # confirming H1 candle's own close, not its open) -- see
    # test_run_backtest_reaches_a_trade_on_the_happy_path's own comment.
    m5 = m5_series(gate_opens_at + timedelta(hours=1) - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),   # dips to fill A
        (105, 300, 104, 250),   # rallies through TP for A
    ] + [(105, 106, 104, 105)] * 2000)  # flat continuation -- also fills B once it forms (same ~110.01 entry), stays open thereafter

    result = run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="multi_cycle")

    assert len(result.trades) == 2
    first, second = result.trades
    assert first.entry_type == "RBS" and second.entry_type == "RBS"
    assert first.signal_time < second.signal_time
    assert first.exit_reason == "tp"  # A's own trade resolves cleanly


def test_run_backtest_stop_out_blocks_a_later_cycles_signal_entirely():
    # Same two-cycle setup, but A's own trade stops out instead of
    # hitting TP -- B's own signal (which would otherwise fire later,
    # once its own H4 structure resolves) must never appear at all.
    # See test_run_backtest_places_independent_trades_for_two_concurrent_cycles's
    # own comment for why B's H4 structure is padded to form after the
    # Daily gate opens, not simultaneously with A.
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), [FLAT_ROW] * 14 + [
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
        (100.5, 116, 89, 105),  # open AND close both above 100.01
    ] + [FLAT_ROW])  # trailing candle -- proves index 16 has actually closed
    t_daily_reject = d1[16].time
    gate_opens_at = t_daily_reject + timedelta(hours=24)
    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (118, 119, 95, 115),
    ] + [FLAT_ROW] * 4 + [
        (480, 500, 479, 495),
        (495.02, 496, 400, 405),
        (405, 520, 404, 515),
        (515, 516, 405, 510),
    ] + [FLAT_ROW] * 10)  # trailing candles -- proves index 25 (and the Daily candle) have closed
    h1_base = h4[17].time - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),
        (120, 130, 115, 128),
    ] + [FLAT_ROW] * 100)

    config = make_config()
    m5 = m5_series(gate_opens_at + timedelta(hours=1) - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),   # dips to fill
        (105, 106, 85, 90),     # sweeps down through SL -> stop-out
    ] + [(105, 106, 104, 105)] * 2000)

    result = run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="stop_out")

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "sl"


def test_pair_stopped_out_asof_never_suppresses_a_signal_created_before_the_real_exit_time():
    # The core temporal-leakage fix, isolated: a stop-out only gates a
    # LATER decision, never one made at or before its own real exit
    # time -- including the exact same instant (two cycles whose own
    # signals are created on the same H1 close can never suppress each
    # other, since neither's real exit can be <= the other's own
    # creation instant).
    exit_time = datetime(2026, 1, 18, 10, 5)
    assert _pair_stopped_out_asof(exit_time, datetime(2026, 1, 17, 20, 0)) is False  # earlier decision
    assert _pair_stopped_out_asof(exit_time, exit_time) is True  # exactly at the exit instant
    assert _pair_stopped_out_asof(exit_time, datetime(2026, 1, 19, 0, 0)) is True  # later decision
    assert _pair_stopped_out_asof(None, datetime(2026, 1, 17, 20, 0)) is False  # no stop-out yet


def test_run_backtest_keeps_a_later_cycles_trade_when_an_earlier_cycles_sl_only_resolves_after_it_formed():
    # The exact temporal-leakage scenario found during Stage 4 review:
    # cycle 1 (A) fires and fills quickly, but its REAL (M5-time) SL exit
    # doesn't happen until ~30h later -- well after cycle 2 (B)'s own 4H
    # structure independently resolves and its own signal would fire, 16h
    # after cycle 1's own creation. In true chronological order, cycle 1
    # is still an open, un-stopped-out position when cycle 2 forms, so a
    # real system would have BOTH live at once. Before the fix, the
    # backtester's synchronous full-lifecycle resolution set
    # `pair_stopped_out` the instant cycle 1's (still-future) SL exit was
    # *discovered* -- at h1_index=16, long before the walk even reached
    # cycle 2's own h1_index=32 -- silently dropping cycle 2 entirely.
    # See test_run_backtest_places_independent_trades_for_two_concurrent_cycles's
    # own comment for why B's H4 structure is padded to form after the
    # Daily gate opens, not simultaneously with A -- necessary for this
    # test's whole premise (cycle 2 forms strictly after cycle 1, while
    # cycle 1 is still open) to hold at all post-fix.
    d1_base = datetime(2026, 1, 1)
    d1 = series(d1_base, timedelta(days=1), [FLAT_ROW] * 14 + [
        (110, 112, 99, 100),
        (100.02, 115, 90, 114),
        (100.5, 116, 89, 105),  # open AND close both above 100.01
    ] + [FLAT_ROW])  # trailing candle -- proves index 16 has actually closed
    t_daily_reject = d1[16].time
    gate_opens_at = t_daily_reject + timedelta(hours=24)
    h4_base = t_daily_reject - timedelta(hours=4) * 16
    h4 = series(h4_base, timedelta(hours=4), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),      # 14: key level A
        (110.02, 112, 90, 95),    # 15
        (113, 125, 112, 120),     # 16: breakout A
        (118, 119, 95, 115),      # 17: A resolves here (cycle 1)
    ] + [FLAT_ROW] * 4 + [        # 18-21: padding -- pushes B's own formation past the Daily gate
        (480, 500, 479, 495),     # 22: key level B
        (495.02, 496, 400, 405),  # 23
        (405, 520, 404, 515),     # 24: breakout B
        (515, 516, 405, 510),     # 25: B resolves here (cycle 2, well after cycle 1)
    ] + [FLAT_ROW] * 10)  # trailing candles -- proves index 25 (and the Daily candle) have closed
    h1_base = h4[17].time - timedelta(hours=1) * 16
    h1 = series(h1_base, timedelta(hours=1), [FLAT_ROW] * 14 + [
        (100, 111, 99, 110),
        (110.02, 112, 90, 95),
        (113, 125, 112, 120),   # 16: H1 breakout -- both cycles find this as their own entry structure
        (120, 130, 115, 128),
    ] + [FLAT_ROW] * 100)

    config = make_config()
    # Fills quickly, stays flat for ~30h (past cycle 2's own formation
    # time), THEN finally sweeps down through SL.
    flat_5m_count = int(timedelta(hours=30) / timedelta(minutes=5))
    m5_base = gate_opens_at - timedelta(minutes=5)
    m5 = m5_series(m5_base, [
        (130, 131, 129, 130),
        (130, 131, 100, 105),   # dips to fill 110.01-ish
    ] + [(105, 106, 104, 105)] * flat_5m_count + [
        (105, 106, 85, 90),     # ~30h later: finally sweeps down through SL
    ] + [(105, 106, 104, 105)] * 50)

    cycle_2_forms_at = h4[25].time
    real_sl_exit_at = m5_base + timedelta(minutes=5 * (2 + flat_5m_count))
    assert real_sl_exit_at > cycle_2_forms_at  # sanity-check the construction itself

    result = run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="temporal_leakage")

    assert len(result.trades) == 2
    first, second = sorted(result.trades, key=lambda t: t.signal_time)
    assert first.signal_time < cycle_2_forms_at
    assert second.signal_time >= cycle_2_forms_at
    assert first.filled_at is not None
    assert second.filled_at is not None  # cycle 2's own trade genuinely exists, not silently dropped


def test_run_backtest_is_prefix_consistent_no_lookahead():
    """The core guarantee: appending MORE candles after the happy-path
    scenario (simulating "the future") must not change the trade already
    derived earlier in the walk. If this test fails, something is
    leaking future data into an earlier state derivation."""
    d1, h4, h1 = build_aligned_candles_for_backtest()
    config = make_config()
    signal_ready_at = d1[16].time + timedelta(hours=24)
    m5 = m5_series(signal_ready_at + timedelta(hours=1) - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),
        (105, 300, 104, 250),
    ])

    baseline_result = run_backtest(config, d1, h4, h1, m5, NO_COST)
    assert len(baseline_result.trades) == 1
    baseline_trade = baseline_result.trades[0]

    # Append a long stretch of extra "future" candles to every timeframe --
    # plain flat candles are enough; the point is just that MORE data
    # exists chronologically after the original signal.
    flat_row = (100, 105, 95, 100)
    extended_d1 = d1 + [type(d1[0])(time=d1[-1].time + timedelta(days=i + 1), open=100, high=105, low=95, close=100) for i in range(30)]
    extended_h4 = h4 + [type(h4[0])(time=h4[-1].time + timedelta(hours=4 * (i + 1)), open=100, high=105, low=95, close=100) for i in range(30)]
    extended_h1 = h1 + [type(h1[0])(time=h1[-1].time + timedelta(hours=i + 1), open=100, high=105, low=95, close=100) for i in range(30)]
    extended_m5 = m5 + [type(m5[0])(time=m5[-1].time + timedelta(minutes=5 * (i + 1)), open=100, high=105, low=95, close=100) for i in range(300)]

    extended_result = run_backtest(config, extended_d1, extended_h4, extended_h1, extended_m5, NO_COST)

    assert len(extended_result.trades) >= 1
    extended_first_trade = extended_result.trades[0]

    assert extended_first_trade.entry_price == baseline_trade.entry_price
    assert extended_first_trade.sl_price == baseline_trade.sl_price
    assert extended_first_trade.tp_price == baseline_trade.tp_price
    assert extended_first_trade.entry_type == baseline_trade.entry_type
    assert extended_first_trade.exit_reason == baseline_trade.exit_reason


# -- _resolve_main_trade: lazy, growing-window M5 fetch ------------------

def test_resolve_main_trade_resolves_within_the_first_window():
    base = datetime(2026, 1, 1)
    draft = SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=170.0, entry_type="RBS", expiry_time=base + timedelta(hours=12), reasoning=ReasoningTrail(),
    )
    candles = m5_series(base, [
        (130, 131, 129, 130),
        (130, 131, 100, 105),   # dips to fill the 110 limit
        (105, 180, 104, 175),   # rallies through TP (170)
    ])
    source = RecordingM5Source(candles)
    history_end = base + timedelta(days=30)

    result = _resolve_main_trade(draft, source, base, history_end, NO_COST)

    assert result is not None
    trade, window = result
    assert trade.exit_reason == "tp"
    assert len(source.calls) == 1  # resolved inside the initial window -- no growth needed


def test_resolve_main_trade_grows_the_window_until_resolved():
    base = datetime(2026, 1, 1)
    draft = SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=170.0, entry_type="RBS", expiry_time=base + timedelta(hours=6), reasoning=ReasoningTrail(),
    )
    # Fills almost immediately, then stays flat (no SL/TP touch) for 4
    # days -- past the initial 3-day window -- before a TP-touch candle
    # on day 5, which only a grown window will reach.
    candles = m5_series(base, [(130, 131, 129, 130), (130, 131, 100, 105)])
    candles += flat_m5_series(base + timedelta(minutes=10), base + timedelta(days=4))
    candles.append(Candle(time=base + timedelta(days=5), open=105, high=180, low=104, close=175))
    source = RecordingM5Source(candles)
    history_end = base + timedelta(days=30)

    result = _resolve_main_trade(draft, source, base, history_end, NO_COST)

    assert result is not None
    trade, window = result
    assert trade.exit_reason == "tp"
    assert len(source.calls) > 1  # had to grow past the initial window to find the resolution


def test_resolve_main_trade_still_open_when_history_end_is_reached():
    base = datetime(2026, 1, 1)
    draft = SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=110.0, sl_price=10.0,
        tp_price=1000.0, entry_type="RBS", expiry_time=base + timedelta(hours=6), reasoning=ReasoningTrail(),
    )
    candles = m5_series(base, [(130, 131, 129, 130), (130, 131, 100, 105)])  # fills, then...
    history_end = base + timedelta(days=2)
    candles += flat_m5_series(base + timedelta(minutes=10), history_end)  # ...never touches SL/TP before history_end

    source = RecordingM5Source(candles)
    result = _resolve_main_trade(draft, source, base, history_end, NO_COST)

    assert result is not None
    trade, window = result
    assert trade.filled_at is not None
    assert trade.exit_reason is None  # still open -- history ran out, not a real resolution
    assert source.calls[-1][1] == history_end  # window growth stopped exactly at the ceiling


def test_run_backtest_accepts_a_lazy_m5_source_and_passes_through_history_end():
    d1, h4, h1 = build_aligned_candles_for_backtest()
    config = make_config()
    signal_time = d1[16].time + timedelta(hours=24) + timedelta(hours=1) - timedelta(minutes=5)
    m5 = m5_series(signal_time, [
        (130, 131, 129, 130),
        (130, 131, 100, 105),
        (105, 300, 104, 250),
    ])
    source = RecordingM5Source(m5)

    result = run_backtest(config, d1, h4, h1, source, NO_COST, history_end=m5[-1].time)

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "tp"
    assert len(source.calls) >= 1


def test_run_backtest_logs_progress_so_a_long_run_never_looks_hung(monkeypatch, caplog):
    # Interval forced to 0 so the heartbeat fires on the very first H1
    # iteration too -- exercising it for real (30s) would make this test
    # itself take 30+ seconds.
    monkeypatch.setattr(simulator_module, "_PROGRESS_LOG_INTERVAL_SECONDS", 0.0)

    d1, h4, h1 = build_aligned_candles()
    config = make_config()
    m5 = m5_series(h1[16].time - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),
        (105, 300, 104, 250),
    ])

    with caplog.at_level(logging.INFO, logger="analyzer.backtest.simulator"):
        run_backtest(config, d1, h4, h1, m5, NO_COST, config_label="tolerance_pct=0.1")

    messages = [record.getMessage() for record in caplog.records]
    assert any("starting walk-forward backtest" in m for m in messages)
    assert any("processed" in m and "H1 candles" in m for m in messages)
    assert any("finished walk-forward backtest" in m for m in messages)
    # config_label shows up so repeat sweep runs of the same symbol are
    # distinguishable in the log, not just identical-looking duplicates.
    assert any("[tolerance_pct=0.1]" in m for m in messages)
