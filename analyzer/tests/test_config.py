import pytest

from analyzer.config import resolve_platform_config
from analyzer.strategy.models import POIType

SETTINGS = {
    "trial_days": "14",
    "price_per_account_slot": "50",
    "default_poi_tolerance_mode": "atr",
    "default_poi_tolerance_pct": "0.1",
    "default_poi_tolerance_price_pct": "0.000125",
    "default_sl_buffer_pct": "0.05",
    "default_zone_width_atr_multiplier": "1.5",
    "default_poi_lookback_candles": "50",
    "default_scob_stacking_risk_cap_pct": "2",
    "deriv_analyzer_enabled": "1",
    "deriv_distribution_enabled": "1",
    "forex_analyzer_enabled": "0",
    "forex_distribution_enabled": "1",
    "abuse_detection_window_hours": "24",
    "default_enabled_daily_pois": '["ocl","resistance_key_level","support_key_level","rbs","sbr","inverse_ocl"]',
    "default_enabled_4h_pois": '["ocl","resistance_key_level","support_key_level","rbs","sbr","inverse_ocl"]',
}


def _pair(**overrides):
    base = {
        "id": 1,
        "symbol": "EURUSD",
        "broker_source": "forex_com",
        "entry_model_preference": "QMR",
        "is_active": True,
        "poi_tolerance_mode_override": None,
        "poi_tolerance_pct_override": None,
        "poi_tolerance_price_pct_override": None,
        "sl_buffer_pct_override": None,
        "zone_width_atr_multiplier_override": None,
        "poi_lookback_candles_override": None,
        "scob_stacking_risk_cap_pct_override": None,
        "enabled_daily_pois_override": None,
        "enabled_4h_pois_override": None,
    }
    base.update(overrides)
    return base


def test_falls_back_to_global_defaults_when_no_overrides_set():
    raw = {"pairs": [_pair()], "settings": SETTINGS}
    config = resolve_platform_config(raw)

    pair = config.pairs[0]
    assert pair.poi_tolerance_mode == "atr"
    assert pair.poi_tolerance_pct == 0.1
    assert pair.poi_tolerance_price_pct == 0.000125
    assert pair.sl_buffer_pct == 0.05
    assert pair.zone_width_atr_multiplier == 1.5
    assert pair.poi_lookback_candles == 50
    assert pair.scob_stacking_risk_cap_pct == 2.0
    assert pair.enabled_daily_pois == frozenset(POIType)
    assert pair.enabled_4h_pois == frozenset(POIType)


def test_per_pair_override_wins_over_global_default():
    raw = {
        "pairs": [_pair(
            poi_tolerance_mode_override="price_pct",
            poi_tolerance_pct_override=0.25,
            poi_tolerance_price_pct_override=0.00013,
            sl_buffer_pct_override=0.08,
            zone_width_atr_multiplier_override=2.0,
            poi_lookback_candles_override=30,
            scob_stacking_risk_cap_pct_override=5,
        )],
        "settings": SETTINGS,
    }
    config = resolve_platform_config(raw)

    pair = config.pairs[0]
    assert pair.poi_tolerance_mode == "price_pct"
    assert pair.poi_tolerance_pct == 0.25
    assert pair.poi_tolerance_price_pct == 0.00013
    assert pair.sl_buffer_pct == 0.08
    assert pair.zone_width_atr_multiplier == 2.0
    assert pair.poi_lookback_candles == 30
    assert pair.scob_stacking_risk_cap_pct == 5.0


def test_pair_config_poi_tolerance_property_reflects_the_active_mode():
    raw = {
        "pairs": [_pair(poi_tolerance_mode_override="price_pct", poi_tolerance_price_pct_override=0.00013)],
        "settings": SETTINGS,
    }
    pair = resolve_platform_config(raw).pairs[0]

    tolerance = pair.poi_tolerance
    assert tolerance.mode == "price_pct"
    assert tolerance.price_pct == 0.00013
    # atr_pct still carries the (unused-in-this-mode) resolved ATR value --
    # POITolerance always carries both, only `mode` selects which is read.
    assert tolerance.atr_pct == 0.1


def test_poi_override_is_already_a_decoded_list_not_a_json_string():
    raw = {
        "pairs": [_pair(enabled_4h_pois_override=["sbr", "inverse_ocl"])],
        "settings": SETTINGS,
    }
    config = resolve_platform_config(raw)

    pair = config.pairs[0]
    assert pair.enabled_4h_pois == frozenset({POIType.SBR, POIType.INVERSE_OCL})
    # daily wasn't overridden -- still falls back to the parsed global default
    assert pair.enabled_daily_pois == frozenset(POIType)


def test_global_poi_default_is_parsed_from_a_json_encoded_string():
    settings = dict(SETTINGS, default_enabled_daily_pois='["ocl","rbs"]')
    raw = {"pairs": [_pair()], "settings": settings}
    config = resolve_platform_config(raw)

    assert config.pairs[0].enabled_daily_pois == frozenset({POIType.OCL, POIType.RBS})


def test_feed_toggle_flags_are_parsed_as_booleans():
    raw = {"pairs": [], "settings": SETTINGS}
    config = resolve_platform_config(raw)

    assert config.deriv_analyzer_enabled is True
    assert config.forex_analyzer_enabled is False  # "0" in the fixture above
    assert config.deriv_distribution_enabled is True
    assert config.forex_distribution_enabled is True


def test_pairs_for_filters_by_broker_source():
    raw = {
        "pairs": [
            _pair(id=1, symbol="EURUSD", broker_source="forex_com"),
            _pair(id=2, symbol="Volatility 75 Index", broker_source="deriv"),
        ],
        "settings": SETTINGS,
    }
    config = resolve_platform_config(raw)

    assert [p.symbol for p in config.pairs_for("deriv")] == ["Volatility 75 Index"]
    assert [p.symbol for p in config.pairs_for("forex_com")] == ["EURUSD"]


def test_is_analyzer_enabled_and_is_distribution_enabled_per_feed():
    raw = {"pairs": [], "settings": SETTINGS}
    config = resolve_platform_config(raw)

    assert config.is_analyzer_enabled("deriv") is True
    assert config.is_analyzer_enabled("forex_com") is False
    assert config.is_distribution_enabled("forex_com") is True
