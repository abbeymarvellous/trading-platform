"""Reporting: console summaries, a self-contained HTML report (equity
curve chart embedded as base64 PNG, no external assets), and a full
trade-log CSV export. Pure presentation -- no simulation logic lives
here.
"""
from __future__ import annotations

import base64
import csv
import io
from dataclasses import fields
from datetime import datetime, timezone
from typing import Dict, List, Optional

import matplotlib
matplotlib.use("Agg")  # headless -- this runs from a CLI, never a GUI session
import matplotlib.pyplot as plt

from ..strategy.models import ReasoningTrail, reported_daily_rejection_date, reported_intraday_wat_time
from .metrics import (
    PerformanceSummary,
    apply_currency_overlay,
    compute_equity_curve,
    compute_max_drawdown_r,
    compute_performance_summary,
)
from .models import SimulatedTrade

_TRADE_FIELDS = [
    "pair_symbol", "entry_type", "direction", "entry_price", "sl_price", "tp_price",
    "signal_time", "expiry_time", "filled_at", "fill_price",
    "exit_time", "exit_price", "exit_reason", "r_multiple",
    "parent_trade_index", "config_label",
]
# Derived from ReasoningTrail itself so this can never drift out of sync
# with the actual reasoning_metadata contract.
CSV_FIELDS = _TRADE_FIELDS + [f.name for f in fields(ReasoningTrail)]


def export_trade_log_csv(trades: List[SimulatedTrade], file_path: str) -> None:
    """The full trade log, one row per simulated trade (including
    unfilled and capped-excluded ones, for manual review), with the key
    reasoning_metadata fields flattened into their own columns."""
    with open(file_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for t in trades:
            row = {
                "pair_symbol": t.pair_symbol,
                "entry_type": t.entry_type,
                "direction": t.direction.value,
                "entry_price": t.entry_price,
                "sl_price": t.sl_price,
                "tp_price": t.tp_price,
                "signal_time": reported_intraday_wat_time(t.signal_time).isoformat() if t.signal_time else "",
                "expiry_time": reported_intraday_wat_time(t.expiry_time).isoformat() if t.expiry_time else "",
                "filled_at": reported_intraday_wat_time(t.filled_at).isoformat() if t.filled_at else "",
                "fill_price": t.fill_price if t.fill_price is not None else "",
                "exit_time": reported_intraday_wat_time(t.exit_time).isoformat() if t.exit_time else "",
                "exit_price": t.exit_price if t.exit_price is not None else "",
                "exit_reason": t.exit_reason or "",
                "r_multiple": t.r_multiple if t.r_multiple is not None else "",
                "parent_trade_index": t.parent_trade_index if t.parent_trade_index is not None else "",
                "config_label": t.config_label,
            }
            for field_name in fields(ReasoningTrail):
                row[field_name.name] = getattr(t.reasoning, field_name.name)
            row["daily_rejection_date"] = reported_daily_rejection_date(row["daily_rejection_date"])
            writer.writerow(row)


def render_console_summary(pair_symbol: str, summary: PerformanceSummary) -> str:
    lines = [
        f"=== {pair_symbol} ===",
        f"  Signals generated:  {summary.total_signals}",
        f"  Resolved trades:    {summary.total_resolved}  "
        f"(unfilled: {summary.unfilled_count}, capped: {summary.capped_excluded_count})",
    ]
    if summary.low_sample_warning:
        lines.append(f"  ** LOW SAMPLE SIZE ({summary.total_resolved} resolved trades) -- treat these numbers as indicative only, not conclusive. **")
    if summary.total_resolved:
        lines.append(f"  Win rate:           {summary.win_rate:.1%}  ({summary.wins}W / {summary.losses}L)")
        lines.append(f"  Avg R:              {summary.avg_r:+.2f}")
        lines.append(f"  Total R:            {summary.total_r:+.2f}")
        lines.append(f"  Max drawdown:       {summary.max_drawdown_r:.2f}R")
    else:
        lines.append("  No resolved trades -- no win rate/RR/drawdown to report.")
    if summary.by_entry_type:
        lines.append("  By entry type:")
        for s in summary.by_entry_type:
            wr = f"{s.win_rate:.1%}" if s.win_rate is not None else "n/a"
            avg_r = f"{s.avg_r:+.2f}" if s.avg_r is not None else "n/a"
            lines.append(f"    {s.entry_type:<12} total={s.total:<4} resolved={s.resolved:<4} win_rate={wr:<7} avg_r={avg_r}")
    return "\n".join(lines)


def _equity_chart_base64(trades: List[SimulatedTrade], starting_balance: float, risk_pct: float, title: str) -> Optional[str]:
    curve = compute_equity_curve(trades)
    if not curve:
        return None

    times = [t for t, _ in curve]
    r_values = [v for _, v in curve]
    overlay = apply_currency_overlay(curve, starting_balance, risk_pct)
    dollar_values = [v for _, v in overlay]

    fig, ax_r = plt.subplots(figsize=(8, 4))
    ax_r.plot(times, r_values, color="tab:blue", label="Cumulative R")
    ax_r.set_ylabel("Cumulative R", color="tab:blue")
    ax_r.set_title(title)

    ax_dollar = ax_r.twinx()
    ax_dollar.plot(times, dollar_values, color="tab:green", linestyle="--", alpha=0.6, label=f"Hypothetical ${starting_balance:,.0f} @ {risk_pct:.1%}/trade")
    ax_dollar.set_ylabel("Hypothetical account value ($)", color="tab:green")

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generate_html_report(
    pair_trades: Dict[str, List[SimulatedTrade]],
    output_path: str,
    starting_balance: float = 10_000.0,
    risk_pct: float = 0.01,
    low_sample_threshold: int = 20,
) -> None:
    """One self-contained HTML file: an aggregate section, then one
    section per pair, each with a metrics table and an embedded equity
    curve chart (base64 PNG -- no external files/CDN needed)."""
    all_trades = [t for trades in pair_trades.values() for t in trades]
    aggregate_summary = compute_performance_summary(all_trades, low_sample_threshold)

    sections = [_render_html_section("Aggregate (all pairs)", all_trades, aggregate_summary, starting_balance, risk_pct)]
    for symbol in sorted(pair_trades):
        trades = pair_trades[symbol]
        summary = compute_performance_summary(trades, low_sample_threshold)
        sections.append(_render_html_section(symbol, trades, summary, starting_balance, risk_pct))

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Backtest report</title>
<style>
body {{ font-family: -apple-system, Segoe UI, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }}
table {{ border-collapse: collapse; width: 100%; margin: 0.5rem 0 1.5rem; }}
th, td {{ border: 1px solid #ccc; padding: 0.4rem 0.6rem; text-align: right; }}
th:first-child, td:first-child {{ text-align: left; }}
.warning {{ color: #b45309; font-weight: bold; }}
img {{ max-width: 100%; }}
hr {{ margin: 2rem 0; }}
</style></head><body>
<h1>Backtest report</h1>
<p>Generated {datetime.now(timezone.utc).isoformat()}</p>
{"<hr>".join(sections)}
</body></html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)


def _render_html_section(title: str, trades: List[SimulatedTrade], summary: PerformanceSummary, starting_balance: float, risk_pct: float) -> str:
    warning_html = (
        f'<p class="warning">Low sample size ({summary.total_resolved} resolved trades) '
        f"-- treat these numbers as indicative only, not conclusive.</p>"
        if summary.low_sample_warning else ""
    )
    rows = "".join(
        f"<tr><td>{s.entry_type}</td><td>{s.total}</td><td>{s.resolved}</td>"
        f"<td>{f'{s.win_rate:.1%}' if s.win_rate is not None else 'n/a'}</td>"
        f"<td>{f'{s.avg_r:+.2f}' if s.avg_r is not None else 'n/a'}</td>"
        f"<td>{s.total_r:+.2f}</td></tr>"
        for s in summary.by_entry_type
    )
    chart_b64 = _equity_chart_base64(trades, starting_balance, risk_pct, title)
    chart_html = f'<img src="data:image/png;base64,{chart_b64}" alt="Equity curve for {title}">' if chart_b64 else "<p>No resolved trades -- no equity curve to show.</p>"

    win_rate = f"{summary.win_rate:.1%}" if summary.win_rate is not None else "n/a"
    avg_r = f"{summary.avg_r:+.2f}" if summary.avg_r is not None else "n/a"

    return f"""
<h2>{title}</h2>
{warning_html}
<ul>
  <li>Signals generated: {summary.total_signals}</li>
  <li>Resolved trades: {summary.total_resolved} (unfilled: {summary.unfilled_count}, capped by risk limit: {summary.capped_excluded_count})</li>
  <li>Win rate: {win_rate} ({summary.wins}W / {summary.losses}L)</li>
  <li>Average R: {avg_r}</li>
  <li>Total R: {summary.total_r:+.2f}</li>
  <li>Max drawdown: {summary.max_drawdown_r:.2f}R</li>
</ul>
<table>
<tr><th>Entry type</th><th>Total</th><th>Resolved</th><th>Win rate</th><th>Avg R</th><th>Total R</th></tr>
{rows}
</table>
{chart_html}
"""
