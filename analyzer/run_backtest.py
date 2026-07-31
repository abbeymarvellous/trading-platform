#!/usr/bin/env python
"""CLI entrypoint for the backtester. See README_BACKTEST.md for full
usage. Quick examples:

  python run_backtest.py --pairs all
  python run_backtest.py --pairs EURUSD,GBPUSD
  python run_backtest.py --sweep poi_tolerance_pct --sweep-values 0.05,0.1,0.15
  python run_backtest.py --entry-preference-comparison --pairs XAUUSD
  python run_backtest.py --years 3          # full-history run, once bugs are confirmed fixed

UNVERIFIED end-to-end: this wires together the tested backtest modules
with live config/history fetching (same MT5/backend caveats as
scheduler.py and main_deriv.py/main_forex.py -- no live terminal or
backend reachable in this build environment). Test on your machine
before relying on it.

DEBUGGING-PHASE DEFAULT: while the strategy logic is still being
verified, the default lookback is DEFAULT_HISTORY_MONTHS (3 months), not
the old multi-year default, purely so a run finishes in minutes instead
of tens of minutes. This is temporary -- once the strategy logic is
confirmed correct, pass --years 3 (or whatever) for real performance
evaluation, or just change DEFAULT_HISTORY_MONTHS back below.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from dotenv import load_dotenv  # noqa: E402

from analyzer.backend_client import BackendClient  # noqa: E402
from analyzer.config import resolve_platform_config  # noqa: E402
from analyzer.backtest.data_pipeline import PairSpec, iter_pair_history  # noqa: E402
from analyzer.backtest.metrics import compute_performance_summary  # noqa: E402
from analyzer.backtest.models import PairHistoricalData, SpreadModel  # noqa: E402
from analyzer.backtest.report import export_trade_log_csv, generate_html_report, render_console_summary  # noqa: E402
from analyzer.backtest.simulator import run_backtest  # noqa: E402
from analyzer.backtest.sweep import (  # noqa: E402
    SWEEPABLE_PARAMETERS,
    run_entry_preference_comparison,
    run_parameter_sweep,
)

logger = logging.getLogger("run_backtest")

# See the module docstring's own "DEBUGGING-PHASE DEFAULT" note.
DEFAULT_HISTORY_MONTHS = 3.0
_DAYS_PER_MONTH = 30.44  # average month length, close enough for a lookback window


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the strategy backtester against cached/fetched historical data.")
    parser.add_argument("--pairs", default="all", help='"all", or a comma-separated list of symbols (default: all)')
    parser.add_argument("--sweep", choices=SWEEPABLE_PARAMETERS, help="Run a parameter sweep instead of a single backtest")
    parser.add_argument("--sweep-values", help="Comma-separated values for --sweep, e.g. 0.05,0.1,0.15")
    parser.add_argument("--entry-preference-comparison", action="store_true", help="Force QMR then SBR_RBS per pair and compare, instead of a normal single-config run")
    parser.add_argument("--refresh-cache", action="store_true", help="Re-fetch history from MT5 instead of using the local CSV cache")
    parser.add_argument("--years", type=float, default=None, help=f"Years of history to use -- both for fetching (when the cache is cold) and for bounding an already-cached run. Overrides --months if both are given. Default: {DEFAULT_HISTORY_MONTHS:g} months (see the module docstring's debugging-phase note).")
    parser.add_argument("--months", type=float, default=None, help=f"Months of history to use, an alternative to --years for the same underlying window. Default: {DEFAULT_HISTORY_MONTHS:g}.")
    parser.add_argument("--risk-pct", type=float, default=0.01, help="Hypothetical risk %% per trade, as a fraction (default: 0.01)")
    parser.add_argument("--starting-balance", type=float, default=10_000.0, help="Hypothetical starting balance for the currency overlay chart (default: 10000)")
    parser.add_argument("--spread", type=float, default=0.0, help="Fixed spread, in price units, applied to every pair (default: 0.0)")
    parser.add_argument("--slippage", type=float, default=0.0, help="Fixed slippage, in price units, applied to every pair (default: 0.0)")
    parser.add_argument("--cache-dir", default="backtest_cache", help="Directory for cached historical CSV files (default: ./backtest_cache)")
    parser.add_argument("--output-dir", default="backtest_reports", help="Directory to write the HTML report and CSV trade logs (default: ./backtest_reports)")
    return parser.parse_args()


def _resolve_lookback_days(args: argparse.Namespace) -> float:
    if args.years is not None:
        return args.years * 365
    if args.months is not None:
        return args.months * _DAYS_PER_MONTH
    return DEFAULT_HISTORY_MONTHS * _DAYS_PER_MONTH


def _trim_history(data: PairHistoricalData, lookback_days: float) -> PairHistoricalData:
    """Bounds d1/h4/h1 to the last `lookback_days`, regardless of whether
    they came from a warm cache or a fresh MT5 fetch. This matters
    because a warm cache otherwise ignores --years/--months entirely --
    fetch_pair_history's own cache-hit branch returns the FULL cached
    range unconditionally, never consulting `years` at all (that
    parameter only ever bounds the MT5 fetch itself, on a cold cache).
    Without this, the CLI flag would silently do nothing for anyone
    re-running against an already-cached pair, which is the common case.

    `m5` is left untouched: it's a lazy source (LazyM5Cache in
    production), fetched on-demand in bounded windows already scoped to
    individual active signals, so it never pulls more than the trimmed
    d1/h4/h1 range's own signals actually need."""
    if not data.d1:
        return data
    cutoff = data.d1[-1].time - timedelta(days=lookback_days)
    return replace(
        data,
        d1=[c for c in data.d1 if c.time >= cutoff],
        h4=[c for c in data.h4 if c.time >= cutoff],
        h1=[c for c in data.h1 if c.time >= cutoff],
    )


def main() -> None:
    args = parse_args()
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    backend_url = os.environ["ANALYZER_BACKEND_URL"]
    api_token = os.environ["ANALYZER_API_TOKEN"]
    deriv_terminal_path = os.environ["DERIV_TERMINAL_PATH"]
    forex_terminal_path = os.environ["FOREX_TERMINAL_PATH"]

    cache_dir = Path(args.cache_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    lookback_days = _resolve_lookback_days(args)
    logger.info("Using a %.0f-day (%.1f month) history window", lookback_days, lookback_days / _DAYS_PER_MONTH)

    backend = BackendClient(base_url=backend_url, api_token=api_token)
    platform_config = resolve_platform_config(backend.fetch_config())

    requested = None if args.pairs == "all" else {s.strip() for s in args.pairs.split(",")}
    pair_configs = {p.symbol: p for p in platform_config.pairs if requested is None or p.symbol in requested}
    if not pair_configs:
        logger.error("No matching active pairs found for --pairs %r", args.pairs)
        sys.exit(1)

    pair_specs = [PairSpec(symbol=p.symbol, broker_source=p.broker_source) for p in pair_configs.values()]
    spread_models = {symbol: SpreadModel(spread_price=args.spread, slippage_price=args.slippage) for symbol in pair_configs}

    if args.sweep and not args.sweep_values:
        logger.error("--sweep requires --sweep-values")
        sys.exit(1)
    sweep_values = [float(v) for v in args.sweep_values.split(",")] if args.sweep else None

    # M5 is fetched lazily, on demand, during each pair's simulation (see
    # data_pipeline.LazyM5Cache) -- so, unlike D1/H4/H1, it isn't all
    # pulled upfront. That means the simulation for a pair has to run
    # while iter_pair_history's connection for that pair's broker is
    # still open, not after a separate bulk-fetch phase.
    grouped_results = {}  # symbol -> List[SweepRunResult], for --sweep / --entry-preference-comparison
    pair_trades = {}  # symbol -> List[SimulatedTrade], for the normal single-config run
    seen_symbols = set()

    for symbol, data in iter_pair_history(
        pair_specs, deriv_terminal_path, forex_terminal_path, cache_dir,
        years=lookback_days / 365, force_refresh=args.refresh_cache,
    ):
        data = _trim_history(data, lookback_days)
        seen_symbols.add(symbol)
        config = pair_configs[symbol]
        spread = spread_models[symbol]

        if args.sweep:
            grouped_results.update(run_parameter_sweep(
                args.sweep, sweep_values, {symbol: config}, {symbol: data}, {symbol: spread}, risk_pct=args.risk_pct,
            ))
        elif args.entry_preference_comparison:
            grouped_results.update(run_entry_preference_comparison(
                {symbol: config}, {symbol: data}, {symbol: spread}, risk_pct=args.risk_pct,
            ))
        else:
            result = run_backtest(
                config, data.d1, data.h4, data.h1, data.m5, spread,
                risk_pct=args.risk_pct, history_end=data.history_end,
            )
            pair_trades[symbol] = result.trades
            summary = compute_performance_summary(result.trades)
            print(render_console_summary(symbol, summary))
            export_trade_log_csv(result.trades, str(output_dir / f"{_safe_name(symbol)}_trades.csv"))

    missing = set(pair_configs) - seen_symbols
    if missing:
        logger.warning("No historical data available for: %s (skipped)", ", ".join(sorted(missing)))

    if args.sweep or args.entry_preference_comparison:
        _report_grouped_results(grouped_results, output_dir, args)
    else:
        report_path = output_dir / "report.html"
        generate_html_report(pair_trades, str(report_path), args.starting_balance, args.risk_pct)
        print(f"\nFull report: {report_path}")


def _report_grouped_results(results, output_dir: Path, args: argparse.Namespace) -> None:
    """Shared by --sweep and --entry-preference-comparison: both produce
    `Dict[symbol, List[SweepRunResult]]` -- print a console summary per
    (pair, config) and fold everything into one HTML report, sectioned
    by "{symbol} [{label}]" so every pair/value combination is visible
    side by side, per spec (results must be reported per pair, not just
    in aggregate)."""
    sectioned_trades = {}
    for symbol, runs in results.items():
        for run in runs:
            print(render_console_summary(f"{symbol} [{run.config_label}]", run.summary))
            sectioned_trades[f"{symbol} [{run.config_label}]"] = run.trades
            export_trade_log_csv(run.trades, str(output_dir / f"{_safe_name(symbol)}_{_safe_name(run.config_label)}_trades.csv"))

    report_path = output_dir / "report.html"
    generate_html_report(sectioned_trades, str(report_path), args.starting_balance, args.risk_pct)
    print(f"\nFull report: {report_path}")


def _safe_name(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in value)


if __name__ == "__main__":
    try:
        main()
    except KeyError as exc:
        print(f"Missing required environment variable: {exc}", file=sys.stderr)
        sys.exit(1)
