"""Resolves the raw JSON from GET /api/internal/config into typed,
override-else-default-applied config the strategy layer actually consumes.

This is the one place that knows about the tunables' names and the
override/default resolution pattern -- `state_deriver` and `poi_detection`
never hardcode a default or a POI-type list; they only ever receive
already-resolved values from here.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, List, Union

from .strategy.models import PairConfig, POIType


def _parse_poi_list(value: Union[str, List[str], None]) -> FrozenSet[POIType]:
    """`default_enabled_daily_pois`/`default_enabled_4h_pois` (the global
    settings) arrive as a JSON-encoded *string* -- the settings map is a
    raw string key/value store. A pair's `enabled_daily_pois_override`/
    `enabled_4h_pois_override` arrive already decoded (a native `json`
    column via Eloquent's array cast) -- a real list or None. Handle both."""
    if isinstance(value, str):
        value = json.loads(value)
    return frozenset(POIType(v) for v in value)


def _as_bool(value: str) -> bool:
    return value == "1"


@dataclass
class PlatformConfig:
    pairs: List[PairConfig]
    deriv_analyzer_enabled: bool
    deriv_distribution_enabled: bool
    forex_analyzer_enabled: bool
    forex_distribution_enabled: bool

    def pairs_for(self, broker_source: str) -> List[PairConfig]:
        return [p for p in self.pairs if p.broker_source == broker_source]

    def is_analyzer_enabled(self, broker_source: str) -> bool:
        return self.deriv_analyzer_enabled if broker_source == "deriv" else self.forex_analyzer_enabled

    def is_distribution_enabled(self, broker_source: str) -> bool:
        return self.deriv_distribution_enabled if broker_source == "deriv" else self.forex_distribution_enabled


def _resolve_pair(pair: Dict[str, Any], settings: Dict[str, Any]) -> PairConfig:
    # Deliberately no unit conversion here for any of the tunables --
    # `cast` only ever does a str->float/int type conversion, never a
    # scale conversion. Each PairConfig field carries through whatever
    # scale the backend actually stores it in (see PairConfig's per-field
    # comments in strategy/models.py: fraction for poi_tolerance_pct/
    # poi_tolerance_price_pct/sl_buffer_pct, whole-number percentage for
    # scob_stacking_risk_cap_pct, raw multiplier/count for the others,
    # and a bare mode string for poi_tolerance_mode). Any /100-style conversion
    # belongs at the point a value is actually compared against a
    # different-scale quantity (e.g. simulator.py/scheduler.py's SCOB cap
    # math), not here -- doing it here would silently double-convert
    # wherever that downstream conversion already happens.
    def override_or_default(override_key: str, default_key: str, cast):
        override = pair.get(override_key)
        return cast(override) if override is not None else cast(settings[default_key])

    return PairConfig(
        id=pair["id"],
        symbol=pair["symbol"],
        broker_source=pair["broker_source"],
        entry_model_preference=pair["entry_model_preference"],
        poi_tolerance_mode=override_or_default("poi_tolerance_mode_override", "default_poi_tolerance_mode", str),
        poi_tolerance_pct=override_or_default("poi_tolerance_pct_override", "default_poi_tolerance_pct", float),
        poi_tolerance_price_pct=override_or_default(
            "poi_tolerance_price_pct_override", "default_poi_tolerance_price_pct", float,
        ),
        sl_buffer_pct=override_or_default("sl_buffer_pct_override", "default_sl_buffer_pct", float),
        zone_width_atr_multiplier=override_or_default(
            "zone_width_atr_multiplier_override", "default_zone_width_atr_multiplier", float,
        ),
        poi_lookback_candles=override_or_default("poi_lookback_candles_override", "default_poi_lookback_candles", int),
        scob_stacking_risk_cap_pct=override_or_default(
            "scob_stacking_risk_cap_pct_override", "default_scob_stacking_risk_cap_pct", float,
        ),
        enabled_daily_pois=override_or_default(
            "enabled_daily_pois_override", "default_enabled_daily_pois", _parse_poi_list,
        ),
        enabled_4h_pois=override_or_default(
            "enabled_4h_pois_override", "default_enabled_4h_pois", _parse_poi_list,
        ),
    )


def resolve_platform_config(raw: Dict[str, Any]) -> PlatformConfig:
    """`raw` is the exact JSON body of GET /api/internal/config."""
    settings = raw["settings"]
    pairs = [_resolve_pair(pair, settings) for pair in raw["pairs"]]

    return PlatformConfig(
        pairs=pairs,
        deriv_analyzer_enabled=_as_bool(settings["deriv_analyzer_enabled"]),
        deriv_distribution_enabled=_as_bool(settings["deriv_distribution_enabled"]),
        forex_analyzer_enabled=_as_bool(settings["forex_analyzer_enabled"]),
        forex_distribution_enabled=_as_bool(settings["forex_distribution_enabled"]),
    )
