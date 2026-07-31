"""Data model for the backtester. Plain dataclasses, no I/O -- mirrors
the live analyzer's model style. These describe *simulated* outcomes;
nothing here is sent anywhere."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import List, Optional

from ..strategy.models import Candle, Direction, PairConfig, ReasoningTrail


@dataclass
class PairHistoricalData:
    """One pair's cached historical candles across the four timeframes
    the strategy needs. Produced by data_pipeline.py; consumed by
    simulator.run_backtest and sweep.py.

    `d1`/`h4`/`h1` are eagerly fetched, in-memory candle lists (small
    enough not to need lazy loading). `m5` is NOT a plain list in
    production: it's an M5 source object (`data_pipeline.LazyM5Cache`)
    exposing `get_range(date_from, date_to) -> List[Candle]`, fetched
    on-demand in bounded windows only for the periods a signal is
    actually active (see simulator.py) -- pulling the full multi-year M5
    range upfront hits an MT5 history-depth/IPC limit that D1/H4/H1 never
    do. Tests may still pass a plain `List[Candle]` here; simulator.py
    auto-wraps it in a static adapter with the same interface.

    `history_end` is the fetch cutoff (the moment D1/H4/H1 were pulled
    up to) -- the ceiling `run_backtest`'s M5 window-growth loop won't
    fetch past. Defaults to None for test construction convenience;
    `run_backtest` falls back to inferring an end from a plain `m5` list
    (or the last H1 candle) when it isn't given."""

    symbol: str
    d1: List[Candle]
    h4: List[Candle]
    h1: List[Candle]
    m5: object  # LazyM5Cache in production; List[Candle] accepted in tests
    history_end: Optional[datetime] = None


@dataclass
class SimulatedTrade:
    pair_symbol: str
    entry_type: str  # QMR|SBR|RBS|SCOB_addon
    direction: Direction
    entry_price: float
    sl_price: float
    tp_price: float
    signal_time: datetime  # when derive_pair_state produced this candidate
    expiry_time: datetime

    filled_at: Optional[datetime] = None
    fill_price: Optional[float] = None  # entry_price adjusted for spread/slippage
    exit_time: Optional[datetime] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None  # "tp" | "sl" | "expired_unfilled"
    r_multiple: Optional[float] = None  # None until resolved; None forever if expired unfilled

    parent_trade_index: Optional[int] = None  # links a SCOB_addon to its parent's position in the trade list
    reasoning: ReasoningTrail = field(default_factory=ReasoningTrail)
    config_label: str = "default"


@dataclass
class BacktestConfigOverrides:
    """What a sweep run or an entry_model_preference override run varies
    -- everything else comes from resolve_platform_config as normal.
    `label` identifies this variant in reports (e.g. "tolerance_pct=0.15"
    or "entry_pref=SBR_RBS").

    Each field's unit convention is identical to the same-named
    PairConfig field (strategy/models.py) -- see its per-field comments
    for the audited scale of each. In particular, `scob_stacking_risk_cap_pct`
    here is also a whole-number percentage (2 = 2%), not a fraction; a
    --sweep-values grid for it should use e.g. `2,3,5`, not `0.02,0.03,0.05`."""

    label: str = "default"
    poi_tolerance_mode: Optional[str] = None  # "atr" | "price_pct"
    poi_tolerance_pct: Optional[float] = None
    poi_tolerance_price_pct: Optional[float] = None
    zone_width_atr_multiplier: Optional[float] = None
    poi_lookback_candles: Optional[int] = None
    scob_stacking_risk_cap_pct: Optional[float] = None
    sl_buffer_pct: Optional[float] = None
    entry_model_preference: Optional[str] = None  # forces QMR|SBR_RBS regardless of live config

    def apply(self, config: PairConfig) -> PairConfig:
        overrides = {}
        if self.poi_tolerance_mode is not None:
            overrides["poi_tolerance_mode"] = self.poi_tolerance_mode
        if self.poi_tolerance_pct is not None:
            overrides["poi_tolerance_pct"] = self.poi_tolerance_pct
        if self.poi_tolerance_price_pct is not None:
            overrides["poi_tolerance_price_pct"] = self.poi_tolerance_price_pct
        if self.zone_width_atr_multiplier is not None:
            overrides["zone_width_atr_multiplier"] = self.zone_width_atr_multiplier
        if self.poi_lookback_candles is not None:
            overrides["poi_lookback_candles"] = self.poi_lookback_candles
        if self.scob_stacking_risk_cap_pct is not None:
            overrides["scob_stacking_risk_cap_pct"] = self.scob_stacking_risk_cap_pct
        if self.sl_buffer_pct is not None:
            overrides["sl_buffer_pct"] = self.sl_buffer_pct
        if self.entry_model_preference is not None:
            overrides["entry_model_preference"] = self.entry_model_preference
        return replace(config, **overrides) if overrides else config


@dataclass
class SpreadModel:
    """Spread/slippage convention (see simulator.py's module docstring
    for the full rationale). Both expressed directly in price units --
    not points/pips -- so no per-instrument point-value table is needed.
    Pick defaults per pair type (forex majors/exotics/synthetics likely
    want different values)."""

    spread_price: float = 0.0
    slippage_price: float = 0.0


@dataclass
class BacktestResult:
    pair_symbol: str
    config_label: str
    trades: List[SimulatedTrade]
