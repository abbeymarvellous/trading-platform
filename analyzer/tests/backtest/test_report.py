import csv
from datetime import datetime, timedelta

from analyzer.backtest.models import SimulatedTrade
from analyzer.backtest.metrics import compute_performance_summary
from analyzer.backtest.report import export_trade_log_csv, generate_html_report, render_console_summary
from analyzer.strategy.models import Direction, ReasoningTrail

BASE = datetime(2026, 1, 1)


def make_trade(entry_type="RBS", r_multiple=3.0, exit_reason="tp", minutes=10, reasoning=None):
    return SimulatedTrade(
        pair_symbol="EURUSD", entry_type=entry_type, direction=Direction.BUY, entry_price=110.0,
        sl_price=90.0, tp_price=170.0, signal_time=BASE, expiry_time=BASE + timedelta(days=1),
        filled_at=BASE, fill_price=110.05,
        exit_time=BASE + timedelta(minutes=minutes), exit_price=170.0 if r_multiple else None,
        exit_reason=exit_reason, r_multiple=r_multiple,
        reasoning=reasoning or ReasoningTrail(daily_poi_type="resistance_key_level", entry_model_used=entry_type),
    )


def test_export_trade_log_csv_round_trips_key_fields(tmp_path):
    trades = [
        make_trade(r_multiple=3.0, exit_reason="tp"),
        make_trade(r_multiple=None, exit_reason="expired_unfilled", minutes=0),
    ]
    trades[1].filled_at = None
    trades[1].fill_price = None
    trades[1].exit_time = None

    path = tmp_path / "trades.csv"
    export_trade_log_csv(trades, str(path))

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 2
    assert rows[0]["pair_symbol"] == "EURUSD"
    assert rows[0]["direction"] == "buy"
    assert rows[0]["r_multiple"] == "3.0"
    assert rows[0]["daily_poi_type"] == "resistance_key_level"
    assert rows[1]["exit_reason"] == "expired_unfilled"
    assert rows[1]["r_multiple"] == ""
    assert rows[1]["filled_at"] == ""


def test_export_trade_log_csv_corrects_daily_rejection_date_to_the_wat_calendar_date(tmp_path):
    # Real case: Volatility 75 Index's D1 candle for WAT July 2, 2026 is
    # stored cache-naive as 2026-07-01 21:00 (Deriv's D1 anchor hour).
    # state_deriver.py sets daily_rejection_date="2026-07-01" from that
    # candle's cache-naive .date() -- correct in server-time terms, but a
    # day behind the date a human sees on their WAT/TradingView chart for
    # the same candle. The exported CSV must show the WAT date, "2026-07-02".
    trades = [make_trade(reasoning=ReasoningTrail(
        daily_poi_type="resistance_key_level", entry_model_used="RBS",
        daily_rejection_date="2026-07-01",
    ))]

    path = tmp_path / "trades.csv"
    export_trade_log_csv(trades, str(path))

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert rows[0]["daily_rejection_date"] == "2026-07-02"


def test_export_trade_log_csv_leaves_missing_daily_rejection_date_as_blank(tmp_path):
    trades = [make_trade(reasoning=ReasoningTrail(daily_poi_type=None, entry_model_used="RBS"))]

    path = tmp_path / "trades.csv"
    export_trade_log_csv(trades, str(path))

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert rows[0]["daily_rejection_date"] == ""


def test_export_trade_log_csv_corrects_intraday_timestamps_to_wat(tmp_path):
    # Real case: a Volatility 75 Index RBS trade from the 3-month re-run.
    # signal_time/filled_at/exit_time/expiry_time are all raw cache-naive
    # M5/H1 timestamps (never WAT-corrected before this fix), unlike
    # daily_rejection_date which already carries its own (different,
    # +1-day trading-label) correction -- leaving these four fields
    # displayed next to a WAT-labeled date while themselves remaining in
    # a different, uncorrected time reference. The verified, DST-
    # independent broker-clock-to-WAT offset for any intraday moment on
    # this feed is +1h (confirmed for H1/H4 earlier, and independently
    # confirmed for M5 by proving M5 and H1 share an identical real-time
    # clock axis for the same symbol).
    trade = make_trade()
    trade.signal_time = datetime(2026, 4, 25, 21, 5, 0)
    trade.expiry_time = datetime(2026, 4, 26, 21, 0, 0)
    trade.filled_at = datetime(2026, 4, 25, 21, 5, 0)
    trade.exit_time = datetime(2026, 4, 26, 5, 5, 0)

    path = tmp_path / "trades.csv"
    export_trade_log_csv([trade], str(path))

    with open(path, newline="", encoding="utf-8") as f:
        row = next(csv.DictReader(f))

    assert row["signal_time"] == "2026-04-25T22:05:00"
    assert row["expiry_time"] == "2026-04-26T22:00:00"
    assert row["filled_at"] == "2026-04-25T22:05:00"
    assert row["exit_time"] == "2026-04-26T06:05:00"


def test_export_trade_log_csv_intraday_wat_correction_crosses_midnight(tmp_path):
    # The +1h offset is a genuine wall-clock conversion (unlike
    # daily_rejection_date's +1-day trading-label shift) -- an event late
    # in the cache-naive day must roll over to the next calendar date.
    trade = make_trade()
    trade.signal_time = datetime(2026, 6, 8, 23, 30, 0)

    path = tmp_path / "trades.csv"
    export_trade_log_csv([trade], str(path))

    with open(path, newline="", encoding="utf-8") as f:
        row = next(csv.DictReader(f))

    assert row["signal_time"] == "2026-06-09T00:30:00"


def test_render_console_summary_includes_key_figures():
    trades = [make_trade(r_multiple=3.0), make_trade(r_multiple=-1.0, minutes=20)]
    summary = compute_performance_summary(trades, low_sample_threshold=1)
    text = render_console_summary("EURUSD", summary)

    assert "EURUSD" in text
    assert "Win rate:" in text
    assert "50.0%" in text
    assert "Total R:" in text
    assert "+1.00" in text  # total R = 3 - 1 = 2... check avg not total; just confirm no crash-worthy formatting


def test_render_console_summary_flags_low_sample_size():
    trades = [make_trade(r_multiple=3.0)]
    summary = compute_performance_summary(trades, low_sample_threshold=20)
    text = render_console_summary("EURUSD", summary)
    assert "LOW SAMPLE SIZE" in text


def test_render_console_summary_handles_no_resolved_trades():
    summary = compute_performance_summary([])
    text = render_console_summary("EURUSD", summary)
    assert "No resolved trades" in text


def test_generate_html_report_writes_a_file_with_expected_sections(tmp_path):
    trades = {
        "EURUSD": [make_trade(r_multiple=3.0), make_trade(r_multiple=-1.0, minutes=20)],
        "GBPUSD": [make_trade(r_multiple=3.0, entry_type="QMR")],
    }
    output_path = tmp_path / "report.html"
    generate_html_report(trades, str(output_path))

    content = output_path.read_text(encoding="utf-8")
    assert "Aggregate (all pairs)" in content
    assert "EURUSD" in content
    assert "GBPUSD" in content
    assert "data:image/png;base64," in content


def test_generate_html_report_handles_a_pair_with_no_resolved_trades(tmp_path):
    trades = {"EURUSD": [make_trade(r_multiple=None, exit_reason="expired_unfilled")]}
    output_path = tmp_path / "report.html"
    generate_html_report(trades, str(output_path))

    content = output_path.read_text(encoding="utf-8")
    assert "No resolved trades" in content
