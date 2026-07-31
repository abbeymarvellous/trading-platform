"""Shared, MT5-independent data model for the strategy layer.

Everything here is a plain dataclass/enum with no I/O — importable by the
live scheduler, unit tests, and (later) a backtester alike.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from typing import FrozenSet, List, Optional, Tuple


class Direction(str, Enum):
    BUY = "buy"
    SELL = "sell"

    @property
    def opposite(self) -> "Direction":
        return Direction.SELL if self is Direction.BUY else Direction.BUY


class CandleColor(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    DOJI = "doji"


class Timeframe(str, Enum):
    D1 = "D1"
    H4 = "H4"
    H1 = "H1"
    M5 = "M5"


@dataclass(frozen=True)
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float

    @property
    def color(self) -> CandleColor:
        if self.close > self.open:
            return CandleColor.BULLISH
        if self.close < self.open:
            return CandleColor.BEARISH
        return CandleColor.DOJI

    @property
    def body_high(self) -> float:
        return max(self.open, self.close)

    @property
    def body_low(self) -> float:
        return min(self.open, self.close)


class POIType(str, Enum):
    OCL = "ocl"
    RESISTANCE_KEY_LEVEL = "resistance_key_level"
    SUPPORT_KEY_LEVEL = "support_key_level"
    RBS = "rbs"
    SBR = "sbr"
    INVERSE_OCL = "inverse_ocl"


# POI types whose *bias direction* implies price should reject downward
# (i.e. they sit above price acting as resistance / a bearish OCL).
RESISTANCE_LIKE_TYPES = (POIType.RESISTANCE_KEY_LEVEL, POIType.SBR)
SUPPORT_LIKE_TYPES = (POIType.SUPPORT_KEY_LEVEL, POIType.RBS)

# The type a raw POI becomes once broken (see poi_detection.flip_poi_after_break).
FLIPPED_TYPE = {
    POIType.RESISTANCE_KEY_LEVEL: POIType.RBS,
    POIType.SUPPORT_KEY_LEVEL: POIType.SBR,
    POIType.OCL: POIType.INVERSE_OCL,
}

# Convenience for callers/tests that want every POI type considered --
# production callers should instead always pass the config-resolved set
# (GET /api/internal/config -> enabled_daily_pois / enabled_4h_pois).
ALL_POI_TYPES = frozenset(POIType)


@dataclass
class POI:
    """A single point of interest.

    ``alignment_price`` is the exact close/open confluence price used for
    both tolerance-based detection AND body-close break confirmation.
    ``zone_high``/``zone_low`` is the full wick+body range spanning the two
    forming candles, used only for stop-loss sizing (never for break checks).
    """

    type: POIType
    direction: Direction  # bias this POI implies once respected/rejected
    alignment_price: float
    zone_high: float
    zone_low: float
    formed_at: datetime
    formed_index: int
    timeframe: Timeframe
    source_candles: Tuple[Candle, Candle]
    fresh: bool = True  # informational only per spec; not used in logic
    tolerance: float = 0.0

    # Populated once this POI is broken/invalidated (turns into RBS/SBR/
    # inverse-OCL, or is superseded per Rule A/B/C at the 4H stage).
    origin: Optional["POI"] = None  # the raw POI this one was derived from


@dataclass
class BreakEvent:
    """A confirmed body-close break of a POI's alignment_price."""

    poi: POI
    break_candle: Candle
    break_index: int
    new_direction: Direction  # direction after the flip
    swing_extreme: float  # furthest wick reached while the level was being invalidated


@dataclass
class RejectionEvent:
    """A confirmed rejection: price mitigated a level, then closed back
    on the expected side."""

    level_price: float
    direction: Direction  # direction of the expected move after rejection
    mitigation_candle: Candle
    mitigation_index: int
    confirmation_candle: Candle
    confirmation_index: int
    # The furthest price the confirmation candle itself reached before
    # closing back -- confirmation_candle.high for a SELL rejection
    # (wicks up, closes down), .low for a BUY rejection (wicks down,
    # closes up). The Stage 2 cutoff and QMR's Case A/B timing check
    # both anchor off this, not off confirmation_candle.time alone.
    rejection_extreme: float


@dataclass
class ReasoningTrail:
    """Mirrors the `reasoning_metadata` JSON contract exactly (see API
    reference). Built up incrementally as the state deriver progresses."""

    daily_poi_type: Optional[str] = None
    daily_rejection_date: Optional[str] = None
    # The TRACKED SLOT's own stable identity (H4Resolution.key_level's
    # own alignment_price) -- cycle 1's own raw pre-break anchor, or a
    # chain cycle's own identity. This does NOT move when Rule B
    # supersedes the slot's own active_poi to a different structure --
    # see h4_active_poi_level/h4_rejection_path below for what actually
    # produced the trade in that case.
    h4_breakout_level: Optional[float] = None
    # The structure that ACTUALLY produced (or is currently tracking
    # toward) this trade -- H4Resolution.active_poi's own
    # alignment_price. Equal to h4_breakout_level whenever this slot's
    # own tracked anchor hasn't been superseded (the common case). Once
    # Rule B supersedes it to a genuinely different candidate, this
    # DIVERGES from h4_breakout_level -- h4_rejection_path always
    # describes THIS field's own journey (how active_poi came to be
    # active_poi), never h4_breakout_level's. A real case that made this
    # distinction necessary: h4_breakout_level=29469.94 (the tracked
    # anchor, which itself resolved "original" and was never invalidated)
    # while h4_active_poi_level=29570.375 (an OCL that later confirmed
    # and won Rule B) with h4_rejection_path="rule_b_shifted" --
    # correctly describing the OCL's own path, not the anchor's.
    h4_active_poi_level: Optional[float] = None
    h4_rejection_path: Optional[str] = None  # original|rule_a_shifted|rule_b_shifted|rule_c_shifted -- describes h4_active_poi_level, NOT h4_breakout_level
    h1_breakout_level: Optional[float] = None
    entry_model_used: Optional[str] = None  # QMR|SBR|RBS|SCOB_addon
    entry_model_reason: Optional[str] = None
    zone_width_status: Optional[str] = None  # normal_edge|wide_50pct_midpoint
    risk_reward_ratio: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "daily_poi_type": self.daily_poi_type,
            "daily_rejection_date": self.daily_rejection_date,
            "h4_breakout_level": self.h4_breakout_level,
            "h4_active_poi_level": self.h4_active_poi_level,
            "h4_rejection_path": self.h4_rejection_path,
            "h1_breakout_level": self.h1_breakout_level,
            "entry_model_used": self.entry_model_used,
            "entry_model_reason": self.entry_model_reason,
            "zone_width_status": self.zone_width_status,
            "risk_reward_ratio": self.risk_reward_ratio,
        }


def reported_daily_rejection_date(daily_rejection_date: Optional[str]) -> Optional[str]:
    """Correct `ReasoningTrail.daily_rejection_date` for display/export.

    state_deriver.py sets this field from the Daily candle's cache-naive
    `.date()`, which is correct in broker-server-time terms but not what a
    human sees on a WAT/TradingView chart: every D1 candle is anchored late
    in the cache-naive day (21:00 for Deriv, 21:00/22:00 for forex.com
    depending on DST — see candle_construction.py), so the +3h WAT offset
    always rolls into the next calendar day, unconditionally. The reported
    date is therefore always exactly one day behind the date a human would
    actually see for that candle. Applied only at reporting/export
    boundaries (backend API payload, CSV export) — state_deriver.py itself
    stays broker/timezone-agnostic by design.
    """
    if daily_rejection_date is None:
        return None
    return (date.fromisoformat(daily_rejection_date) + timedelta(days=1)).isoformat()


def reported_intraday_wat_time(moment: Optional[datetime]) -> Optional[datetime]:
    """Corrects an intraday cache-naive timestamp (H1/H4/M5-derived --
    signal_time, filled_at, exit_time, expiry_time) to its WAT wall-clock
    equivalent for display/export.

    Verified this session: the broker-server-clock-to-WAT relationship is
    a fixed, DST-independent +1h offset for any intraday moment on this
    feed (confirmed via GBPUSD H1/H4 readings across DST boundaries --
    what shifts with DST is TradingView's own H4/D1 grid ANCHOR hour,
    a session-labeling convention, not this underlying clock offset
    itself). Independently confirmed for M5 specifically (not just
    inferred from sharing H1's feed) by cross-checking M5 and H1 candles
    for the same symbol: zero open-price mismatches and full 12-of-12
    sub-candle coverage across hundreds of real candles, proving M5 sits
    on the exact same real-time axis as H1 with no separate offset.

    Unlike `reported_daily_rejection_date`'s trading-day relabeling (+1
    day, a session-label convention), this is a genuine wall-clock
    conversion -- it can itself cross midnight for events late in the
    cache-naive day, which plain timedelta arithmetic handles correctly.
    """
    if moment is None:
        return None
    return moment + timedelta(hours=1)


class Stage(str, Enum):
    """Per-pair progress through the Daily -> 4H -> 1H pipeline. Each
    transition (except NONE) corresponds to one of the five admin
    notification events."""

    NONE = "none"
    DAILY_CANDIDATE = "daily_candidate"          # daily_setup_sighted
    H4_BREAKOUT = "h4_breakout"                  # h4_breakout
    H4_REJECTION = "h4_rejection"                # h4_rejection
    H1_BREAKOUT = "h1_breakout"                  # h1_breakout
    SIGNAL_SENT = "signal_sent"                  # signal_sent (+ POST /signals)


@dataclass
class SignalDraft:
    """Everything needed to call POST /api/internal/signals, plus the
    reasoning trail that produced it."""

    pair_id: int
    pair_symbol: str
    direction: Direction
    entry_price: float
    sl_price: float
    tp_price: float
    entry_type: str  # QMR|SBR|RBS|SCOB_addon (backend enum)
    expiry_time: datetime
    reasoning: ReasoningTrail
    parent_signal_id: Optional[int] = None
    suggested_extended_tp: Optional[float] = None


@dataclass(frozen=True)
class POITolerance:
    """Resolved POI-formation gap tolerance for one pair -- either mode's
    value is always carried (not just the active one), since `mode` alone
    selects which one `poi_detection._tolerance_at` actually reads; the
    other is inert but present so callers never need to special-case a
    missing field. Shared identically by key-level detection
    (`_detect_key_level`) and OCL's own magnitude check (`detect_ocls`) --
    OCL's separate directionality requirement (gap must be one-sided, in
    the trend direction) is untouched by this; only the "how big can the
    gap be" cap is governed by `mode`."""

    mode: str  # "atr" | "price_pct"
    atr_pct: float  # raw fraction (0.1 = 10%): multiplied against ATR at the candle's own index -- only read when mode == "atr", never /100'd
    price_pct: float  # raw fraction (0.000125 = 0.0125%): multiplied against a reference price (the candidate's own (c1.close + c2.open) / 2) -- only read when mode == "price_pct", never /100'd


@dataclass
class PairConfig:
    """Resolved (override-else-default already applied) tunables for one
    pair, as returned by GET /api/internal/config.

    Unit conventions below were audited 2026-07-09 by reading every
    consumer's actual arithmetic against the backend's storage/validation
    (see backend/database/seeders/PlatformSettingsSeeder.php,
    backend/database/migrations/*_create_pairs_table.php,
    backend/app/Models/Pair.php's casts) -- prompted by a real bug where
    scob_stacking_risk_cap_pct was silently ~100x too permissive because
    a fraction and a whole-number percentage got compared without
    conversion. The four *_pct/*_multiplier/*_candles fields here do NOT
    all share one scale -- check the per-field comment before doing new
    arithmetic with one, especially before comparing it against a value
    that wasn't resolved from this same config."""

    id: int  # pairs.id -- echoed back as pair_id on /signals and {pair} on /pairs/{pair}/events
    symbol: str
    broker_source: str  # deriv|forex_com
    entry_model_preference: str  # QMR|SBR_RBS
    poi_tolerance_mode: str  # "atr" | "price_pct" -- selects which of poi_tolerance_pct/poi_tolerance_price_pct is actually used; see POITolerance
    poi_tolerance_pct: float  # raw fraction (0.1 = 10%): multiplied directly against ATR in poi_detection.py -- never /100'd, never compared cross-scale. Only read when poi_tolerance_mode == "atr"
    poi_tolerance_price_pct: float  # raw fraction (0.000125 = 0.0125%): multiplied directly against a reference price in poi_detection.py -- never /100'd, never compared cross-scale. Only read when poi_tolerance_mode == "price_pct"
    sl_buffer_pct: float  # raw fraction (0.05 = 5%): multiplied directly against ATR in entry.py -- never /100'd, never compared cross-scale
    zone_width_atr_multiplier: float  # NOT a percentage despite sitting next to _pct fields -- a plain multiplier (1.5 = 1.5x ATR) in entry.py
    poi_lookback_candles: int  # NOT a percentage -- a plain integer candle count, used as a slice boundary in state_deriver.py
    scob_stacking_risk_cap_pct: float  # whole-number percentage (2 = 2%), same 0-100 convention as the EA's max_total_risk_pct -- MUST be divided by 100 before comparing against a fraction-scale risk value (see backtest/simulator.py::simulate_scob_addons and scheduler.py::process_scobs)
    enabled_daily_pois: FrozenSet[POIType]
    enabled_4h_pois: FrozenSet[POIType]

    @property
    def poi_tolerance(self) -> "POITolerance":
        return POITolerance(mode=self.poi_tolerance_mode, atr_pct=self.poi_tolerance_pct, price_pct=self.poi_tolerance_price_pct)


@dataclass
class DailyBiasResult:
    poi: POI
    rejection: RejectionEvent


@dataclass
class H4Resolution:
    key_level: POI          # for cycle 1 (the base anchor): the raw resistance/support
                             # key level Step 2 anchored on, BEFORE its own break. For
                             # every other cycle (discovered via the repeated-Rule-C
                             # chain): identical to active_poi -- OCL/resistance/support
                             # candidates confirm directly, with no breakout at all, so
                             # there is no separate "pre-break" object to reference.
    break_event: Optional[BreakEvent]  # the confirming breakout (-> RBS/SBR), if any.
                             # Only ever None for a cycle 2+ candidate that confirmed as
                             # a raw OCL/resistance/support level with no break involved
                             # -- RBS/SBR candidates (any cycle) and cycle 1's own anchor
                             # (which always breaks by construction) always populate this.
    active_poi: POI          # whichever POI's rejection actually confirmed (may differ
                             # from key_level under in_zone/rule_b/rule_c, for cycle 1 only)
    rejection: RejectionEvent
    path: str  # original|in_zone_recovered|in_zone_nested|rule_b_shifted|rule_c_shifted


@dataclass
class DayKilled:
    """Step 2's terminal state: the tracked 4H structure swept past its
    own far edge (full invalidation) before ever producing a qualifying
    rejection. Per spec this kills the day's bias for the WHOLE pair, not
    just this one structure -- no further Step 2/3 searching for the
    rest of the day (see state_deriver.resolve_h4_validation)."""

    key_level: POI  # the anchor whose zone got swept
    invalidated_at: datetime
    invalidated_index: int


@dataclass
class LockedStructureRef:
    """Identifies the EXACT H4 structure -- and its own specific
    rejection -- that was actually used to derive a now-locked signal.
    Persisted so `state_deriver.resolve_h4_validation` can
    deterministically rebuild the identical `H4Resolution` on every
    later call, for as long as this signal stays the pair's own
    last-emitted one.

    This exists because the more obvious approach -- persisting just the
    as_of_time the signal was derived at, then re-truncating h4_candles
    to that moment and re-running the race on every later call -- turns
    out to be impossible to make fully deterministic. H4 candle closure
    requires a LATER candle to prove itself (see
    time_utils.last_closed_index_at_or_before); immediately after a
    lock, whenever the lock's own derivation moment falls in the middle
    of an H4 candle's still-forming span (the common case, not an edge
    one -- H1 ticks hourly, H4 candles close every 4 hours), no amount
    of boundary-comparison cleverness can determine whether that candle
    should count, because the proof genuinely doesn't exist yet. This
    session hit that twice: two different truncation-boundary "fixes"
    each looked correct against the specific case being checked, then
    broke on a different real case.

    Persisting the WINNING POI's own identity instead sidesteps the
    whole problem: `active_poi_type`/`active_poi_formed_at` are a
    stable, monotonic fact (re-locatable via `find_poi_by_identity`
    regardless of how much more data has since arrived -- exactly like
    `TrackedCycle`'s own identity already is), and the winning
    rejection is uniquely, deterministically reconstructible from
    `rejection_confirmed_at` -- see
    `state_deriver._reconstruct_locked_resolution`'s own docstring for
    why bounding a `find_latest_rejection` search to end exactly at that
    known-correct candle reproduces the same answer regardless of
    whether the original winning search was a "first" (Rule C / a
    chain link's own natural resolution) or "latest" (Rule B same-POI
    repeat) one."""

    active_poi_type: POIType
    active_poi_formed_at: datetime
    active_poi_path: str  # the H4Resolution.path this structure actually won with
    rejection_confirmed_at: datetime


@dataclass
class EmittedSignalInfo:
    """Minimal facts about the most recent signal emitted for a pair,
    carried in from the ledger so the (otherwise pure) state deriver can
    determine stop-out/no-re-entry and SCOB-watch state without needing
    its own persistence."""

    entry_type: str  # QMR|SBR|RBS
    direction: Direction
    entry_price: float
    sl_price: float
    tp_price: float
    emitted_at: datetime
    reset_at: datetime  # which reset window this signal belongs to
    # The exact H4 structure this signal's entry was actually derived
    # from -- see LockedStructureRef's own docstring for why this,
    # rather than a re-derivable timestamp, is what
    # resolve_h4_validation's own freeze needs. None only for signals
    # from before this field existed (old persisted ledger records) or
    # tests exercising unrelated behavior -- resolve_h4_validation falls
    # back to treating the slot as still-racing in that case, matching
    # this session's own pre-fix baseline (not a regression, since Rule
    # B was already unreachable in production this entire session
    # before any of this work began). Every real caller (simulator.py,
    # scheduler.py, ledger.py's own deserialization) always sets it.
    locked_structure: Optional[LockedStructureRef] = None
    # The as_of_time this signal was actually derived/dispatched at --
    # NOT necessarily the same as emitted_at, which (in the backtester)
    # is the order's own FILL time and can lag derivation by hours for a
    # pending order. No longer consumed by resolve_h4_validation's own
    # freeze (see locked_structure), but kept for reporting/debugging --
    # e.g. distinguishing "decided at" from "filled at" in a trade log.
    derived_at: Optional[datetime] = None
    signal_id: Optional[int] = None
    # Cumulative SCOB stacking-cap bookkeeping for THIS parent signal only
    # -- reset to 0/0.0 whenever a new EmittedSignalInfo replaces this one
    # (a fresh parent has committed no add-on risk yet). Updated by
    # scheduler.process_scobs as each add-on is actually posted; read back
    # to decide whether the next candidate would exceed the pair's
    # resolved scob_stacking_risk_cap_pct. scob_risk_used_pct excludes the
    # parent's own risk -- see scob.py's module docstring.
    scob_addon_count: int = 0
    scob_risk_used_pct: float = 0.0


@dataclass
class PairState:
    """Fully re-derivable snapshot of a pair's progress through the
    strategy pipeline as of a given time. Produced fresh each cycle by
    `state_deriver.derive_pair_state` -- never mutated in place."""

    symbol: str
    as_of_time: datetime
    stage: Stage = Stage.NONE
    reasoning: ReasoningTrail = field(default_factory=ReasoningTrail)

    daily_bias: Optional[DailyBiasResult] = None
    h4_resolution: Optional[H4Resolution] = None
    day_killed: Optional[DayKilled] = None  # set instead of h4_resolution once Step 2 fully invalidates

    h1_key_level: Optional[POI] = None
    h1_breakout: Optional[BreakEvent] = None

    pending_signal: Optional[SignalDraft] = None
    emitted_signal_id: Optional[int] = None


@dataclass
class TrackedCycle:
    """Caller-supplied identity + resume state for an already-known
    Step-4 cycle -- the ledger's own CycleRecord translated into what
    `state_deriver.derive_pair_cycles` needs, mirroring how
    `locked_key_level`/`last_signal_this_reset` already work for
    `derive_pair_state`'s single-cycle case."""

    key_level_type: POIType
    key_level_formed_at: datetime
    last_signal: Optional[EmittedSignalInfo]


@dataclass
class PairCycleState:
    """One cycle's own freshly-derived state, paired with its identity
    so the caller can match it back against (or create a fresh)
    CycleRecord."""

    key_level_type: POIType
    key_level_formed_at: datetime
    is_new: bool  # True if this identity wasn't in the `tracked_cycles` passed in
    state: PairState


@dataclass
class MultiCycleState:
    """Step 4: the full multi-cycle result for one pair, one moment in
    time. `day_killed` is pair-wide (see `resolve_h4_validation`'s own
    notes on why full invalidation only ever propagates from whichever
    structure is actually tracked, never from a candidate that was only
    ever considered) -- once set, every cycle stops mattering for the
    rest of the reset window, not just the one that triggered it."""

    daily_bias: Optional[DailyBiasResult]
    day_killed: Optional[DayKilled]
    cycles: List["PairCycleState"]
