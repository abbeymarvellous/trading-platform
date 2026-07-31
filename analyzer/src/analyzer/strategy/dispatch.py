"""Pure diffing logic: given a freshly-derived MultiCycleState and the
ledger's record of what's already been notified/sent for this pair,
decide what's genuinely NEW and needs acting on, per cycle. No I/O here
-- the scheduler executes whatever this returns (POSTing events/signals
via backend_client, then persisting the updated ledger record).

Note on the 5th admin notification event ("signal sent"): per the API
reference, `event_type` on POST /api/internal/pairs/{pair}/events only
accepts daily_setup_sighted|h4_breakout|h4_rejection|h1_breakout -- there
is no "signal_sent" event_type. The signal-sent notification is instead
an inherent side effect of POST /api/internal/signals itself (the spec
says as much: "this is in addition to the actual POST /signals call").
So `events_to_fire` below only ever contains those 4 values; reaching
Stage.SIGNAL_SENT is communicated purely by `signal_to_send` being set.

Step 4: `daily_setup_sighted` is genuinely pair-wide (there's exactly one
Daily bias per reset window) and is decided once, at the top level, from
`record.daily_candidate_notified` -- never per-cycle. Every other event
(h4_breakout/h4_rejection/h1_breakout) and the signal-to-send decision is
per-cycle, diffed against that specific cycle's own CycleRecord (which
starts its own `highest_notified_stage` at Stage.DAILY_CANDIDATE, so it
never independently re-fires daily_setup_sighted -- see
ledger.CycleRecord). day_killed and pair_stopped_out are read but not
acted on here -- persisting them, and updating each cycle's own
`last_signal` after a successful POST, stays the caller's job, same as
before (this function never has the backend-assigned `signal_id` needed
for that).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import List, Optional

from .ledger import CycleRecord, PairLedgerRecord
from .models import MultiCycleState, POIType, SignalDraft, Stage

STAGE_ORDER = [
    Stage.NONE,
    Stage.DAILY_CANDIDATE,
    Stage.H4_BREAKOUT,
    Stage.H4_REJECTION,
    Stage.H1_BREAKOUT,
    Stage.SIGNAL_SENT,
]

STAGE_EVENT_TYPE = {
    Stage.DAILY_CANDIDATE: "daily_setup_sighted",
    Stage.H4_BREAKOUT: "h4_breakout",
    Stage.H4_REJECTION: "h4_rejection",
    Stage.H1_BREAKOUT: "h1_breakout",
}


@dataclass
class CyclePlan:
    key_level_type: POIType
    key_level_formed_at: datetime
    is_new: bool
    events_to_fire: List[str]
    signal_to_send: Optional[SignalDraft]
    # highest_notified_stage bumped if needed; last_signal is UNCHANGED --
    # the caller sets that after a successful POST /internal/signals
    # returns the backend-assigned signal_id (see module docstring).
    updated_cycle_record: CycleRecord


@dataclass
class DispatchPlan:
    daily_setup_event: bool
    cycles: List[CyclePlan]
    # daily_candidate_notified bumped if needed; `.cycles` here still
    # mirrors whatever was passed in -- the caller replaces it with the
    # per-CyclePlan `updated_cycle_record`s (plus any last_signal/
    # day_killed/pair_stopped_out updates) before persisting.
    updated_record: PairLedgerRecord


def _is_same_signal(last_signal, draft: SignalDraft) -> bool:
    return (
        last_signal.entry_type == draft.entry_type
        and last_signal.direction == draft.direction
        and last_signal.entry_price == draft.entry_price
        and last_signal.sl_price == draft.sl_price
        and last_signal.tp_price == draft.tp_price
    )


def plan_dispatch(multi_state: MultiCycleState, record: PairLedgerRecord) -> DispatchPlan:
    """Compares each cycle's own `state.stage` against its matching
    CycleRecord's `highest_notified_stage` (a fresh, all-default
    CycleRecord for any cycle marked `is_new`) to find genuinely new
    per-cycle stage transitions, and `state.pending_signal` against that
    same CycleRecord's `last_signal` to decide whether a not-yet-sent
    signal actually needs sending -- same diffing logic as before,
    just run once per cycle instead of once per pair.
    """
    daily_setup_event = multi_state.daily_bias is not None and not record.daily_candidate_notified

    cycle_plans: List[CyclePlan] = []
    for cycle_state in multi_state.cycles:
        existing = next(
            (
                c for c in record.cycles
                if c.key_level_type == cycle_state.key_level_type
                and c.key_level_formed_at == cycle_state.key_level_formed_at
            ),
            None,
        )
        cycle_record = existing or CycleRecord(
            key_level_type=cycle_state.key_level_type, key_level_formed_at=cycle_state.key_level_formed_at,
        )

        previous_index = STAGE_ORDER.index(cycle_record.highest_notified_stage)
        current_index = STAGE_ORDER.index(cycle_state.state.stage)

        events_to_fire: List[str] = []
        if current_index > previous_index:
            for stage in STAGE_ORDER[previous_index + 1: current_index + 1]:
                event_type = STAGE_EVENT_TYPE.get(stage)
                if event_type is not None:
                    events_to_fire.append(event_type)

        signal_to_send: Optional[SignalDraft] = None
        if cycle_state.state.stage == Stage.SIGNAL_SENT and cycle_state.state.pending_signal is not None:
            if cycle_record.last_signal is None or not _is_same_signal(cycle_record.last_signal, cycle_state.state.pending_signal):
                signal_to_send = cycle_state.state.pending_signal

        updated_cycle_record = cycle_record
        if current_index > previous_index:
            updated_cycle_record = replace(cycle_record, highest_notified_stage=cycle_state.state.stage)

        cycle_plans.append(CyclePlan(
            key_level_type=cycle_state.key_level_type, key_level_formed_at=cycle_state.key_level_formed_at,
            is_new=cycle_state.is_new, events_to_fire=events_to_fire, signal_to_send=signal_to_send,
            updated_cycle_record=updated_cycle_record,
        ))

    updated_record = replace(record, daily_candidate_notified=record.daily_candidate_notified or daily_setup_event)

    return DispatchPlan(
        daily_setup_event=daily_setup_event,
        cycles=cycle_plans,
        updated_record=updated_record,
    )
