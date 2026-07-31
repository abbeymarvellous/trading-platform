"""Performance metrics computed from a list of SimulatedTrade. Pure
functions only -- no reporting/formatting/charting here (see report.py).

R-multiples are the primary measure throughout (per spec: P&L in
R-multiples, not currency, since risk % varies by subscriber in real
use). `apply_currency_overlay` provides an optional, purely illustrative
secondary view -- a non-compounding "fixed $ risk per trade" multiply-
through on top of the R-curve, not a real account simulation (no
compounding, no lot-size/pip-value math, per the confirmed scope).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from .models import SimulatedTrade

DEFAULT_LOW_SAMPLE_THRESHOLD = 20


def resolved_trades(trades: List[SimulatedTrade]) -> List[SimulatedTrade]:
    """Trades that actually filled and hit SL or TP -- i.e. produced a
    real P&L outcome. Excludes expired-unfilled orders and SCOBs
    excluded by the risk cap, which never had a position open."""
    return [t for t in trades if t.r_multiple is not None]


@dataclass
class EntryTypeStats:
    entry_type: str
    total: int
    resolved: int
    wins: int
    losses: int
    win_rate: Optional[float]
    avg_r: Optional[float]
    total_r: float


@dataclass
class PerformanceSummary:
    total_signals: int
    total_resolved: int
    unfilled_count: int
    capped_excluded_count: int
    wins: int
    losses: int
    win_rate: Optional[float]
    avg_r: Optional[float]
    total_r: float
    max_drawdown_r: float
    by_entry_type: List[EntryTypeStats] = field(default_factory=list)
    low_sample_warning: bool = False


def _entry_type_stats(entry_type: str, trades: List[SimulatedTrade]) -> EntryTypeStats:
    group_resolved = resolved_trades(trades)
    wins = sum(1 for t in group_resolved if t.r_multiple > 0)
    losses = sum(1 for t in group_resolved if t.r_multiple <= 0)
    total_r = sum(t.r_multiple for t in group_resolved)
    return EntryTypeStats(
        entry_type=entry_type,
        total=len(trades),
        resolved=len(group_resolved),
        wins=wins,
        losses=losses,
        win_rate=(wins / len(group_resolved)) if group_resolved else None,
        avg_r=(total_r / len(group_resolved)) if group_resolved else None,
        total_r=total_r,
    )


def breakdown_by_entry_type(trades: List[SimulatedTrade]) -> List[EntryTypeStats]:
    by_type: Dict[str, List[SimulatedTrade]] = {}
    for t in trades:
        by_type.setdefault(t.entry_type, []).append(t)
    return [_entry_type_stats(entry_type, group) for entry_type, group in sorted(by_type.items())]


def compute_equity_curve(trades: List[SimulatedTrade]) -> List[Tuple[datetime, float]]:
    """Cumulative R over time, ordered by exit_time. Only resolved
    trades contribute -- an equity curve has no notion of an unfilled
    order."""
    ordered = sorted(resolved_trades(trades), key=lambda t: t.exit_time)
    curve: List[Tuple[datetime, float]] = []
    running_total = 0.0
    for t in ordered:
        running_total += t.r_multiple
        curve.append((t.exit_time, running_total))
    return curve


def compute_max_drawdown_r(equity_curve: List[Tuple[datetime, float]]) -> float:
    """Largest peak-to-trough decline in cumulative R, as a positive
    number (0.0 if the curve never draws down)."""
    peak = 0.0
    max_dd = 0.0
    for _, value in equity_curve:
        peak = max(peak, value)
        max_dd = max(max_dd, peak - value)
    return max_dd


def apply_currency_overlay(
    equity_curve: List[Tuple[datetime, float]],
    starting_balance: float = 10_000.0,
    risk_pct: float = 0.01,
) -> List[Tuple[datetime, float]]:
    """A simple multiply-through, NOT a real account simulation: each
    trade's R-multiple is worth a FIXED dollar amount
    (starting_balance * risk_pct), added cumulatively -- no compounding,
    no lot-size/pip-value math. Purely illustrative."""
    risk_amount = starting_balance * risk_pct
    result: List[Tuple[datetime, float]] = []
    cumulative_r = 0.0
    for time, running_r in equity_curve:
        delta_r = running_r - cumulative_r
        cumulative_r = running_r
        prev_balance = result[-1][1] if result else starting_balance
        result.append((time, prev_balance + delta_r * risk_amount))
    return result


def compute_performance_summary(
    trades: List[SimulatedTrade], low_sample_threshold: int = DEFAULT_LOW_SAMPLE_THRESHOLD,
) -> PerformanceSummary:
    resolved = resolved_trades(trades)
    wins = sum(1 for t in resolved if t.r_multiple > 0)
    losses = sum(1 for t in resolved if t.r_multiple <= 0)
    total_r = sum(t.r_multiple for t in resolved)
    equity_curve = compute_equity_curve(trades)

    return PerformanceSummary(
        total_signals=len(trades),
        total_resolved=len(resolved),
        unfilled_count=sum(1 for t in trades if t.exit_reason == "expired_unfilled"),
        capped_excluded_count=sum(1 for t in trades if t.exit_reason == "capped_excluded"),
        wins=wins,
        losses=losses,
        win_rate=(wins / len(resolved)) if resolved else None,
        avg_r=(total_r / len(resolved)) if resolved else None,
        total_r=total_r,
        max_drawdown_r=compute_max_drawdown_r(equity_curve),
        by_entry_type=breakdown_by_entry_type(trades),
        low_sample_warning=len(resolved) < low_sample_threshold,
    )
