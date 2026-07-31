"""SQLite-backed dedup ledger. Thin persistence only: this remembers
"has this already happened" facts across cycles so re-deriving the same
PairState fresh each cycle doesn't re-fire duplicate notifications,
signals, or SCOB add-ons. It never decides what counts as "new" -- that
diffing logic lives in the dispatch layer, which reads a record, compares
it against a freshly-derived PairState, and writes back an updated one.

Step 4 (see state_deriver.derive_pair_cycles): a pair can have MULTIPLE
concurrently-active cycles -- one Stage 2->3 pipeline instance per 4H
structure that has ever become the current tracking focus this reset
window. `CycleRecord` is what used to be the single flat
last_signal/locked_key_level_*/emitted_scob_times_json fields on
PairLedgerRecord; now there's a list of them, keyed by 4H key-level
identity (type + formed_at), same as before. `daily_candidate_notified`,
`day_killed`, and `pair_stopped_out` are the genuinely pair-wide facts --
there is exactly one Daily bias per reset window, and both full
invalidation and a stop-out are pair-wide terminal events that apply
across every cycle at once (see resolve_h4_validation and
derive_pair_cycles for where each of those gets decided).

Each of the two analyzer processes (Deriv / forex.com) gets its own
ledger file -- their pair sets never overlap, so there's no cross-process
locking to worry about.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from typing import FrozenSet, List, Optional

from .models import Direction, EmittedSignalInfo, LockedStructureRef, POIType, Stage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pair_ledger (
    symbol TEXT PRIMARY KEY,
    reset_at TEXT,
    daily_candidate_notified INTEGER NOT NULL DEFAULT 0,
    day_killed INTEGER NOT NULL DEFAULT 0,
    pair_stopped_out INTEGER NOT NULL DEFAULT 0,
    cycles_json TEXT NOT NULL DEFAULT '[]'
)
"""


@dataclass
class CycleRecord:
    """One Stage 2->3 pipeline instance, anchored to a specific 4H
    structure -- identified the same way `locked_key_level` always has
    been (type + formed_at; the raw POI itself isn't persisted, only its
    identity, re-located via state_deriver.find_poi_by_identity).

    `highest_notified_stage` starts at Stage.DAILY_CANDIDATE, not
    Stage.NONE -- daily_setup_sighted is a pair-wide, once-per-reset
    notification (see PairLedgerRecord.daily_candidate_notified), so a
    cycle's own per-cycle notification tracking (h4_breakout/h4_rejection/
    h1_breakout) only ever needs to start from the stage after that.
    """
    key_level_type: POIType
    key_level_formed_at: datetime
    highest_notified_stage: Stage = Stage.DAILY_CANDIDATE
    last_signal: Optional[EmittedSignalInfo] = None
    emitted_scob_times: FrozenSet[datetime] = field(default_factory=frozenset)
    # Set once a SIBLING cycle's own signal stops out. A cancelled cycle
    # is never given a new entry (or further SCOB add-on) from that point
    # on -- but any signal it had ALREADY placed is left exactly as it
    # was: the backend has no mechanism for the analyzer to cancel an
    # already-delivered pending order (see scheduler.py's own module
    # docstring), so this is deliberately "stop making it worse," not a
    # true cancellation, live. The backtester, which has no such
    # real-world constraint, still voids the pending order outright.
    cancelled: bool = False


@dataclass
class PairLedgerRecord:
    reset_at: Optional[datetime] = None
    daily_candidate_notified: bool = False
    day_killed: bool = False
    # Once True, no cycle may place a new entry or further SCOB add-on
    # for the rest of this reset window, and every not-yet-filled cycle
    # is marked cancelled (see CycleRecord.cancelled for what that does
    # and doesn't mean live vs. in the backtester).
    pair_stopped_out: bool = False
    cycles: List[CycleRecord] = field(default_factory=list)


def _locked_structure_to_dict(ref: LockedStructureRef) -> dict:
    return {
        "active_poi_type": ref.active_poi_type.value,
        "active_poi_formed_at": ref.active_poi_formed_at.isoformat(),
        "active_poi_path": ref.active_poi_path,
        "rejection_confirmed_at": ref.rejection_confirmed_at.isoformat(),
    }


def _locked_structure_from_dict(data: dict) -> LockedStructureRef:
    return LockedStructureRef(
        active_poi_type=POIType(data["active_poi_type"]),
        active_poi_formed_at=datetime.fromisoformat(data["active_poi_formed_at"]),
        active_poi_path=data["active_poi_path"],
        rejection_confirmed_at=datetime.fromisoformat(data["rejection_confirmed_at"]),
    )


def _signal_to_dict(signal: EmittedSignalInfo) -> dict:
    return {
        "entry_type": signal.entry_type,
        "direction": signal.direction.value,
        "entry_price": signal.entry_price,
        "sl_price": signal.sl_price,
        "tp_price": signal.tp_price,
        "emitted_at": signal.emitted_at.isoformat(),
        "reset_at": signal.reset_at.isoformat(),
        "locked_structure": _locked_structure_to_dict(signal.locked_structure) if signal.locked_structure is not None else None,
        "derived_at": signal.derived_at.isoformat() if signal.derived_at is not None else None,
        "signal_id": signal.signal_id,
        "scob_addon_count": signal.scob_addon_count,
        "scob_risk_used_pct": signal.scob_risk_used_pct,
    }


def _signal_from_dict(data: dict) -> EmittedSignalInfo:
    # locked_structure/derived_at: absent for records persisted before
    # these fields existed -- resolve_h4_validation treats a missing
    # locked_structure as "still racing" in that case (see
    # EmittedSignalInfo.locked_structure's own docstring), a safe,
    # self-describing degradation for whatever was already in-flight at
    # deploy time, not a crash risk.
    locked_structure = data.get("locked_structure")
    derived_at = data.get("derived_at")
    return EmittedSignalInfo(
        entry_type=data["entry_type"],
        direction=Direction(data["direction"]),
        entry_price=data["entry_price"],
        sl_price=data["sl_price"],
        tp_price=data["tp_price"],
        emitted_at=datetime.fromisoformat(data["emitted_at"]),
        reset_at=datetime.fromisoformat(data["reset_at"]),
        locked_structure=_locked_structure_from_dict(locked_structure) if locked_structure is not None else None,
        derived_at=datetime.fromisoformat(derived_at) if derived_at is not None else None,
        signal_id=data.get("signal_id"),
        scob_addon_count=data.get("scob_addon_count", 0),
        scob_risk_used_pct=data.get("scob_risk_used_pct", 0.0),
    )


def _cycle_to_dict(cycle: CycleRecord) -> dict:
    return {
        "key_level_type": cycle.key_level_type.value,
        "key_level_formed_at": cycle.key_level_formed_at.isoformat(),
        "highest_notified_stage": cycle.highest_notified_stage.value,
        "last_signal": _signal_to_dict(cycle.last_signal) if cycle.last_signal else None,
        "emitted_scob_times": sorted(t.isoformat() for t in cycle.emitted_scob_times),
        "cancelled": cycle.cancelled,
    }


def _cycle_from_dict(data: dict) -> CycleRecord:
    return CycleRecord(
        key_level_type=POIType(data["key_level_type"]),
        key_level_formed_at=datetime.fromisoformat(data["key_level_formed_at"]),
        highest_notified_stage=Stage(data["highest_notified_stage"]),
        last_signal=_signal_from_dict(data["last_signal"]) if data.get("last_signal") else None,
        emitted_scob_times=frozenset(datetime.fromisoformat(t) for t in data.get("emitted_scob_times", [])),
        cancelled=data.get("cancelled", False),
    )


class Ledger:
    def __init__(self, db_path: str):
        self._db_path = db_path
        with closing(self._connect()) as conn:
            conn.execute(_SCHEMA)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def get(self, symbol: str) -> PairLedgerRecord:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT reset_at, daily_candidate_notified, day_killed, pair_stopped_out, cycles_json "
                "FROM pair_ledger WHERE symbol = ?",
                (symbol,),
            ).fetchone()

        if row is None:
            return PairLedgerRecord()

        reset_at, daily_candidate_notified, day_killed, pair_stopped_out, cycles_json = row
        return PairLedgerRecord(
            reset_at=datetime.fromisoformat(reset_at) if reset_at else None,
            daily_candidate_notified=bool(daily_candidate_notified),
            day_killed=bool(day_killed),
            pair_stopped_out=bool(pair_stopped_out),
            cycles=[_cycle_from_dict(c) for c in json.loads(cycles_json)],
        )

    def save(self, symbol: str, record: PairLedgerRecord) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO pair_ledger "
                "(symbol, reset_at, daily_candidate_notified, day_killed, pair_stopped_out, cycles_json) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(symbol) DO UPDATE SET "
                "reset_at=excluded.reset_at, "
                "daily_candidate_notified=excluded.daily_candidate_notified, "
                "day_killed=excluded.day_killed, "
                "pair_stopped_out=excluded.pair_stopped_out, "
                "cycles_json=excluded.cycles_json",
                (
                    symbol,
                    record.reset_at.isoformat() if record.reset_at else None,
                    int(record.daily_candidate_notified),
                    int(record.day_killed),
                    int(record.pair_stopped_out),
                    json.dumps([_cycle_to_dict(c) for c in record.cycles]),
                ),
            )
            conn.commit()

    def clear(self, symbol: str, new_reset_at: Optional[datetime]) -> None:
        """Wipes a pair's stored progress on a new reset boundary, per
        spec: "Any unresolved candidate/pending signal state for that
        pair clears; fresh analysis starts from Daily next cycle." """
        self.save(symbol, PairLedgerRecord(reset_at=new_reset_at))
