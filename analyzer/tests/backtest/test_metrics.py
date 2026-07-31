from datetime import datetime, timedelta

import pytest

from analyzer.backtest.metrics import (
    apply_currency_overlay,
    breakdown_by_entry_type,
    compute_equity_curve,
    compute_max_drawdown_r,
    compute_performance_summary,
    resolved_trades,
)
from analyzer.strategy.models import Direction

BASE = datetime(2026, 1, 1)


def make_trade(entry_type="RBS", r_multiple=None, exit_reason=None, exit_time=None, minutes_offset=0):
    from analyzer.backtest.models import SimulatedTrade
    return SimulatedTrade(
        pair_symbol="EURUSD", entry_type=entry_type, direction=Direction.BUY, entry_price=100.0,
        sl_price=90.0, tp_price=130.0, signal_time=BASE, expiry_time=BASE + timedelta(days=1),
        filled_at=BASE if exit_reason not in ("expired_unfilled",) else None,
        exit_time=exit_time or (BASE + timedelta(minutes=minutes_offset) if r_multiple is not None else None),
        exit_reason=exit_reason or ("tp" if (r_multiple or 0) > 0 else "sl" if r_multiple is not None else None),
        r_multiple=r_multiple,
    )


def test_resolved_trades_excludes_unfilled_and_capped():
    trades = [
        make_trade(r_multiple=3.0, minutes_offset=10),
        make_trade(r_multiple=None, exit_reason="expired_unfilled"),
        make_trade(r_multiple=None, exit_reason="capped_excluded"),
    ]
    result = resolved_trades(trades)
    assert len(result) == 1
    assert result[0].r_multiple == 3.0


def test_breakdown_by_entry_type_groups_and_computes_stats():
    trades = [
        make_trade(entry_type="RBS", r_multiple=3.0, minutes_offset=10),
        make_trade(entry_type="RBS", r_multiple=-1.0, minutes_offset=20),
        make_trade(entry_type="QMR", r_multiple=3.0, minutes_offset=30),
    ]
    stats = breakdown_by_entry_type(trades)
    by_type = {s.entry_type: s for s in stats}

    assert by_type["RBS"].total == 2
    assert by_type["RBS"].resolved == 2
    assert by_type["RBS"].wins == 1
    assert by_type["RBS"].losses == 1
    assert by_type["RBS"].win_rate == pytest.approx(0.5)
    assert by_type["RBS"].avg_r == pytest.approx(1.0)

    assert by_type["QMR"].wins == 1
    assert by_type["QMR"].win_rate == pytest.approx(1.0)


def test_breakdown_by_entry_type_handles_no_resolved_trades():
    trades = [make_trade(entry_type="SCOB_addon", r_multiple=None, exit_reason="capped_excluded")]
    stats = breakdown_by_entry_type(trades)
    assert stats[0].resolved == 0
    assert stats[0].win_rate is None
    assert stats[0].avg_r is None


def test_compute_equity_curve_orders_by_exit_time_and_accumulates():
    t1 = make_trade(r_multiple=2.0, exit_time=BASE + timedelta(minutes=20))
    t2 = make_trade(r_multiple=-1.0, exit_time=BASE + timedelta(minutes=10))  # resolves earlier
    curve = compute_equity_curve([t1, t2])

    assert [v for _, v in curve] == [-1.0, 1.0]
    assert curve[0][0] == BASE + timedelta(minutes=10)


def test_compute_max_drawdown_r():
    curve = [
        (BASE, 1.0),
        (BASE + timedelta(minutes=1), 2.0),   # peak = 2.0
        (BASE + timedelta(minutes=2), -1.0),  # trough -1.0 -> drawdown of 3.0 from peak
        (BASE + timedelta(minutes=3), 0.0),
    ]
    assert compute_max_drawdown_r(curve) == pytest.approx(3.0)


def test_compute_max_drawdown_r_is_zero_for_a_monotonically_rising_curve():
    curve = [(BASE, 1.0), (BASE + timedelta(minutes=1), 2.0), (BASE + timedelta(minutes=2), 3.0)]
    assert compute_max_drawdown_r(curve) == 0.0


def test_apply_currency_overlay_is_a_fixed_multiply_through():
    curve = [(BASE, 1.0), (BASE + timedelta(minutes=1), 3.0), (BASE + timedelta(minutes=2), 2.0)]
    overlay = apply_currency_overlay(curve, starting_balance=10_000.0, risk_pct=0.01)
    # risk_amount = 100; deltas are +1R, +2R, -1R -> +100, +200, -100
    assert [v for _, v in overlay] == pytest.approx([10100.0, 10300.0, 10200.0])


def test_compute_performance_summary_end_to_end():
    trades = [
        make_trade(entry_type="RBS", r_multiple=3.0, exit_time=BASE + timedelta(minutes=10)),
        make_trade(entry_type="RBS", r_multiple=-1.0, exit_time=BASE + timedelta(minutes=20)),
        make_trade(entry_type="QMR", r_multiple=None, exit_reason="expired_unfilled"),
        make_trade(entry_type="SCOB_addon", r_multiple=None, exit_reason="capped_excluded"),
    ]
    summary = compute_performance_summary(trades, low_sample_threshold=1)

    assert summary.total_signals == 4
    assert summary.total_resolved == 2
    assert summary.unfilled_count == 1
    assert summary.capped_excluded_count == 1
    assert summary.wins == 1
    assert summary.losses == 1
    assert summary.win_rate == pytest.approx(0.5)
    assert summary.total_r == pytest.approx(2.0)
    assert summary.avg_r == pytest.approx(1.0)
    assert summary.low_sample_warning is False  # 2 resolved >= threshold of 1


def test_compute_performance_summary_flags_low_sample_size():
    trades = [make_trade(r_multiple=3.0, exit_time=BASE + timedelta(minutes=10))]
    summary = compute_performance_summary(trades, low_sample_threshold=20)
    assert summary.total_resolved == 1
    assert summary.low_sample_warning is True


def test_compute_performance_summary_handles_zero_trades():
    summary = compute_performance_summary([])
    assert summary.total_signals == 0
    assert summary.win_rate is None
    assert summary.avg_r is None
    assert summary.total_r == 0
    assert summary.max_drawdown_r == 0
    assert summary.low_sample_warning is True
