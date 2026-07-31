from datetime import timedelta

import pytest

from analyzer.backtest.models import PairHistoricalData, SpreadModel
from analyzer.backtest.sweep import (
    SWEEPABLE_PARAMETERS,
    run_entry_preference_comparison,
    run_parameter_sweep,
    run_single_config,
)
from analyzer.backtest.models import BacktestConfigOverrides
from analyzer.strategy.models import Candle

from tests.strategy.test_derive_pair_state import build_aligned_candles_for_backtest, make_config

NO_COST = SpreadModel()


def m5_series(base, rows):
    return [Candle(time=base + timedelta(minutes=5 * i), open=o, high=h, low=l, close=c) for i, (o, h, l, c) in enumerate(rows)]


def make_data():
    d1, h4, h1 = build_aligned_candles_for_backtest()
    signal_ready_at = d1[16].time + timedelta(hours=24)
    m5 = m5_series(signal_ready_at - timedelta(minutes=5), [
        (130, 131, 129, 130),
        (130, 131, 100, 105),
        (105, 300, 104, 250),
    ])
    return PairHistoricalData(symbol="EURUSD", d1=d1, h4=h4, h1=h1, m5=m5)


def test_run_single_config_applies_overrides_and_labels_result():
    config = make_config()
    data = make_data()
    overrides = BacktestConfigOverrides(label="tolerance=0.1", poi_tolerance_pct=0.1)

    result = run_single_config(config, data, NO_COST, overrides)

    assert result.pair_symbol == "EURUSD"
    assert result.config_label == "tolerance=0.1"
    assert len(result.trades) == 1
    assert result.summary.total_signals == 1


def test_run_single_config_with_an_unreasonably_tight_tolerance_finds_nothing():
    config = make_config()
    data = make_data()
    # An unrealistically tight tolerance means the key-level alignment
    # checks (which rely on tolerance-scaled ATR) no longer match.
    overrides = BacktestConfigOverrides(label="tolerance=0.00001", poi_tolerance_pct=0.00001)

    result = run_single_config(config, data, NO_COST, overrides)
    assert result.trades == []


def test_run_parameter_sweep_produces_one_result_per_value_per_pair():
    config = make_config()
    data = make_data()

    results = run_parameter_sweep(
        "poi_tolerance_pct", [0.1, 0.00001],
        pair_configs={"EURUSD": config}, pair_data={"EURUSD": data}, spread_models={"EURUSD": NO_COST},
    )

    assert list(results.keys()) == ["EURUSD"]
    assert len(results["EURUSD"]) == 2
    assert results["EURUSD"][0].config_label == "poi_tolerance_pct=0.1"
    assert len(results["EURUSD"][0].trades) == 1
    assert results["EURUSD"][1].config_label == "poi_tolerance_pct=1e-05"
    assert len(results["EURUSD"][1].trades) == 0


def test_run_parameter_sweep_rejects_unknown_parameter_name():
    with pytest.raises(ValueError):
        run_parameter_sweep("not_a_real_parameter", [1], {}, {}, {})


def test_run_parameter_sweep_skips_pairs_with_no_cached_data():
    config = make_config()
    results = run_parameter_sweep(
        "poi_tolerance_pct", [0.1],
        pair_configs={"EURUSD": config}, pair_data={}, spread_models={},
    )
    assert results == {}


def test_all_sweepable_parameters_are_valid_overrides_fields():
    # Every declared sweepable parameter must actually be settable via
    # BacktestConfigOverrides -- guards against the two lists drifting apart.
    overrides_fields = set(BacktestConfigOverrides.__dataclass_fields__) - {"label", "entry_model_preference"}
    assert set(SWEEPABLE_PARAMETERS) <= overrides_fields


def test_run_entry_preference_comparison_forces_both_preferences():
    config = make_config(entry_model_preference="QMR")
    data = make_data()

    results = run_entry_preference_comparison(
        pair_configs={"EURUSD": config}, pair_data={"EURUSD": data}, spread_models={"EURUSD": NO_COST},
    )

    labels = [r.config_label for r in results["EURUSD"]]
    assert labels == ["entry_pref=QMR", "entry_pref=SBR_RBS"]
    # Both runs still find the same RBS-based trade here (no QMR ever
    # forms in this fixture) -- proving the override wiring works is the
    # point, not re-proving QMR-vs-RBS selection (already covered in
    # test_entry.py).
    assert all(len(r.trades) == 1 for r in results["EURUSD"])
