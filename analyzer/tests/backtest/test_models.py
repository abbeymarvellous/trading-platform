from analyzer.backtest.models import BacktestConfigOverrides
from analyzer.strategy.models import ALL_POI_TYPES, PairConfig


def make_config(**overrides):
    base = dict(
        id=1, symbol="EURUSD", broker_source="forex_com", entry_model_preference="QMR",
        poi_tolerance_mode="atr", poi_tolerance_pct=0.1, poi_tolerance_price_pct=0.000125,
        sl_buffer_pct=0.05, zone_width_atr_multiplier=1.5,
        poi_lookback_candles=50, scob_stacking_risk_cap_pct=2.0,
        enabled_daily_pois=ALL_POI_TYPES, enabled_4h_pois=ALL_POI_TYPES,
    )
    base.update(overrides)
    return PairConfig(**base)


def test_apply_with_no_overrides_returns_config_unchanged():
    config = make_config()
    overrides = BacktestConfigOverrides()
    result = overrides.apply(config)
    assert result == config


def test_apply_overrides_only_the_specified_field():
    config = make_config()
    overrides = BacktestConfigOverrides(label="tolerance=0.15", poi_tolerance_pct=0.15)
    result = overrides.apply(config)

    assert result.poi_tolerance_pct == 0.15
    assert result.zone_width_atr_multiplier == config.zone_width_atr_multiplier
    assert result.sl_buffer_pct == config.sl_buffer_pct
    assert result.symbol == config.symbol


def test_apply_can_override_entry_model_preference():
    config = make_config(entry_model_preference="QMR")
    overrides = BacktestConfigOverrides(label="force_sbr_rbs", entry_model_preference="SBR_RBS")
    result = overrides.apply(config)
    assert result.entry_model_preference == "SBR_RBS"


def test_apply_can_override_multiple_fields_at_once():
    config = make_config()
    overrides = BacktestConfigOverrides(
        label="combo", poi_tolerance_pct=0.2, zone_width_atr_multiplier=2.0,
        poi_lookback_candles=30, scob_stacking_risk_cap_pct=5.0, sl_buffer_pct=0.08,
    )
    result = overrides.apply(config)

    assert result.poi_tolerance_pct == 0.2
    assert result.zone_width_atr_multiplier == 2.0
    assert result.poi_lookback_candles == 30
    assert result.scob_stacking_risk_cap_pct == 5.0
    assert result.sl_buffer_pct == 0.08


def test_apply_does_not_mutate_the_original_config():
    config = make_config()
    BacktestConfigOverrides(poi_tolerance_pct=0.99).apply(config)
    assert config.poi_tolerance_pct == 0.1
