"""Parameter sweep + entry-model-preference override runs.

Builds directly on `simulator.run_backtest` + `metrics.compute_performance_summary`
-- no separate simulation logic here, just orchestrating multiple runs
with varied config and collating results **per pair**. Per spec, this is
the actual mechanism for deciding final tunable values and per-pair
overrides -- aggregate-only results would hide exactly the kind of
per-pair divergence (e.g. XAUUSD wanting a different zone-width
multiplier than EURUSD) this is meant to surface.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from ..strategy.models import PairConfig
from .metrics import PerformanceSummary, compute_performance_summary
from .models import BacktestConfigOverrides, PairHistoricalData, SimulatedTrade, SpreadModel
from .simulator import run_backtest

# poi_tolerance_pct, poi_tolerance_price_pct, zone_width_atr_multiplier,
# poi_lookback_candles, scob_stacking_risk_cap_pct, sl_buffer_pct -- the
# numeric tunables pending backtesting per spec. poi_tolerance_mode is
# deliberately NOT here -- it's a categorical switch ("atr"|"price_pct"),
# not a float grid value, same reasoning as why entry_model_preference
# gets its own comparison function below rather than being swept.
# Validated against BacktestConfigOverrides' own field names so a typo
# fails loudly rather than silently no-op'ing.
SWEEPABLE_PARAMETERS = (
    "poi_tolerance_pct",
    "poi_tolerance_price_pct",
    "zone_width_atr_multiplier",
    "poi_lookback_candles",
    "scob_stacking_risk_cap_pct",
    "sl_buffer_pct",
)


@dataclass
class SweepRunResult:
    pair_symbol: str
    config_label: str
    trades: List[SimulatedTrade]
    summary: PerformanceSummary


def run_single_config(
    pair_config: PairConfig,
    data: PairHistoricalData,
    spread: SpreadModel,
    overrides: BacktestConfigOverrides,
    risk_pct: float = 0.01,
) -> SweepRunResult:
    resolved_config = overrides.apply(pair_config)
    result = run_backtest(
        resolved_config, data.d1, data.h4, data.h1, data.m5, spread,
        config_label=overrides.label, risk_pct=risk_pct, history_end=data.history_end,
    )
    return SweepRunResult(
        pair_symbol=pair_config.symbol,
        config_label=overrides.label,
        trades=result.trades,
        summary=compute_performance_summary(result.trades),
    )


def run_parameter_sweep(
    parameter_name: str,
    values: List[float],
    pair_configs: Dict[str, PairConfig],
    pair_data: Dict[str, PairHistoricalData],
    spread_models: Dict[str, SpreadModel],
    risk_pct: float = 0.01,
) -> Dict[str, List[SweepRunResult]]:
    """One entry per pair, one SweepRunResult per swept value -- e.g.
    `results["EURUSD"][1]` is the result of EURUSD's second grid value.
    Pairs with no cached historical data are silently skipped (the
    caller/CLI is responsible for warning about that -- this function
    just does the runs it has data for)."""
    if parameter_name not in SWEEPABLE_PARAMETERS:
        raise ValueError(f"Unknown sweep parameter: {parameter_name!r}. Valid: {sorted(SWEEPABLE_PARAMETERS)}")

    results: Dict[str, List[SweepRunResult]] = {}
    for symbol, pair_config in pair_configs.items():
        data = pair_data.get(symbol)
        if data is None:
            continue
        spread = spread_models.get(symbol, SpreadModel())
        results[symbol] = [
            run_single_config(
                pair_config, data, spread,
                BacktestConfigOverrides(label=f"{parameter_name}={value}", **{parameter_name: value}),
                risk_pct,
            )
            for value in values
        ]
    return results


def run_entry_preference_comparison(
    pair_configs: Dict[str, PairConfig],
    pair_data: Dict[str, PairHistoricalData],
    spread_models: Dict[str, SpreadModel],
    risk_pct: float = 0.01,
) -> Dict[str, List[SweepRunResult]]:
    """Forces QMR then SBR_RBS for each pair -- overriding whatever
    `entry_model_preference` the live config says -- so results can be
    compared side by side per pair. Per spec: "a data-driven basis for
    setting each pair's preference... rather than pure observation."."""
    results: Dict[str, List[SweepRunResult]] = {}
    for symbol, pair_config in pair_configs.items():
        data = pair_data.get(symbol)
        if data is None:
            continue
        spread = spread_models.get(symbol, SpreadModel())
        results[symbol] = [
            run_single_config(
                pair_config, data, spread,
                BacktestConfigOverrides(label=f"entry_pref={preference}", entry_model_preference=preference),
                risk_pct,
            )
            for preference in ("QMR", "SBR_RBS")
        ]
    return results


def run_tolerance_mode_comparison(
    pair_configs: Dict[str, PairConfig],
    pair_data: Dict[str, PairHistoricalData],
    spread_models: Dict[str, SpreadModel],
    risk_pct: float = 0.01,
) -> Dict[str, List[SweepRunResult]]:
    """Forces 'atr' then 'price_pct' for each pair -- overriding whatever
    `poi_tolerance_mode` the live config says -- so results can be
    compared side by side per pair, the same shape as
    `run_entry_preference_comparison`. Each mode uses that pair's own
    already-resolved tolerance value for the matching field
    (poi_tolerance_pct for 'atr', poi_tolerance_price_pct for
    'price_pct') -- this compares MODES, not magnitudes; use
    `run_parameter_sweep` against poi_tolerance_price_pct directly to
    grid-search the price-percentage value itself."""
    results: Dict[str, List[SweepRunResult]] = {}
    for symbol, pair_config in pair_configs.items():
        data = pair_data.get(symbol)
        if data is None:
            continue
        spread = spread_models.get(symbol, SpreadModel())
        results[symbol] = [
            run_single_config(
                pair_config, data, spread,
                BacktestConfigOverrides(label=f"tolerance_mode={mode}", poi_tolerance_mode=mode),
                risk_pct,
            )
            for mode in ("atr", "price_pct")
        ]
    return results
