from datetime import datetime

from analyzer.strategy.dispatch import plan_dispatch
from analyzer.strategy.ledger import CycleRecord, PairLedgerRecord
from analyzer.strategy.models import (
    Candle,
    DailyBiasResult,
    Direction,
    EmittedSignalInfo,
    MultiCycleState,
    POI,
    POIType,
    PairCycleState,
    PairState,
    RejectionEvent,
    ReasoningTrail,
    SignalDraft,
    Stage,
    Timeframe,
)

NOW = datetime(2026, 1, 1, 12, 0)
KEY_LEVEL_TYPE = POIType.RESISTANCE_KEY_LEVEL
KEY_LEVEL_FORMED_AT = datetime(2026, 1, 1, 8, 0)


def _dummy_candle(t=NOW):
    return Candle(time=t, open=100, high=101, low=99, close=100)


def make_daily_bias():
    poi = POI(
        type=POIType.RESISTANCE_KEY_LEVEL, direction=Direction.SELL, alignment_price=110.0,
        zone_high=112, zone_low=108, formed_at=NOW, formed_index=0, timeframe=Timeframe.D1,
        source_candles=(_dummy_candle(), _dummy_candle()),
    )
    rejection = RejectionEvent(
        level_price=110.0, direction=Direction.SELL, mitigation_candle=_dummy_candle(),
        mitigation_index=0, confirmation_candle=_dummy_candle(), confirmation_index=0,
        rejection_extreme=112,
    )
    return DailyBiasResult(poi=poi, rejection=rejection)


def make_state(stage: Stage, pending_signal=None):
    return PairState(symbol="EURUSD", as_of_time=NOW, stage=stage, reasoning=ReasoningTrail(), pending_signal=pending_signal)


def make_draft(entry_price=110.0):
    return SignalDraft(
        pair_id=1, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=entry_price, sl_price=95.0,
        tp_price=155.0, entry_type="RBS", expiry_time=NOW, reasoning=ReasoningTrail(),
    )


def make_multi_state(cycle_stage=Stage.DAILY_CANDIDATE, pending_signal=None, daily_bias=None, is_new=True,
                      key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT):
    cycles = []
    if cycle_stage is not None:
        cycles = [PairCycleState(
            key_level_type=key_level_type, key_level_formed_at=key_level_formed_at,
            is_new=is_new, state=make_state(cycle_stage, pending_signal=pending_signal),
        )]
    return MultiCycleState(daily_bias=daily_bias if daily_bias is not None else make_daily_bias(), day_killed=None, cycles=cycles)


def _emitted_signal_matching(draft: SignalDraft):
    return EmittedSignalInfo(
        entry_type=draft.entry_type, direction=draft.direction, entry_price=draft.entry_price,
        sl_price=draft.sl_price, tp_price=draft.tp_price, emitted_at=NOW, reset_at=NOW, signal_id=1,
    )


def test_daily_setup_event_fires_once_when_not_yet_notified():
    multi_state = make_multi_state(cycle_stage=None)  # no cycles yet -- daily_setup_event is independent of cycle progress
    record = PairLedgerRecord(daily_candidate_notified=False)

    plan = plan_dispatch(multi_state, record)

    assert plan.daily_setup_event is True
    assert plan.updated_record.daily_candidate_notified is True


def test_daily_setup_event_does_not_refire_once_already_notified():
    multi_state = make_multi_state(cycle_stage=None)
    record = PairLedgerRecord(daily_candidate_notified=True)

    plan = plan_dispatch(multi_state, record)

    assert plan.daily_setup_event is False
    assert plan.updated_record.daily_candidate_notified is True


def test_new_cycle_starts_its_own_notification_tracking_from_daily_candidate():
    # A brand-new cycle jumping straight to H4_REJECTION fires both
    # h4_breakout and h4_rejection together (its own highest_notified_stage
    # starts at DAILY_CANDIDATE, not NONE, so daily_setup_sighted never
    # re-fires per-cycle -- that's the top-level daily_setup_event's job).
    multi_state = make_multi_state(cycle_stage=Stage.H4_REJECTION, is_new=True)
    record = PairLedgerRecord(daily_candidate_notified=True)

    plan = plan_dispatch(multi_state, record)

    assert len(plan.cycles) == 1
    cycle_plan = plan.cycles[0]
    assert cycle_plan.events_to_fire == ["h4_breakout", "h4_rejection"]
    assert cycle_plan.updated_cycle_record.highest_notified_stage == Stage.H4_REJECTION


def test_no_events_when_a_tracked_cycles_stage_is_unchanged():
    multi_state = make_multi_state(cycle_stage=Stage.H4_BREAKOUT, is_new=False)
    record = PairLedgerRecord(
        daily_candidate_notified=True,
        cycles=[CycleRecord(key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT, highest_notified_stage=Stage.H4_BREAKOUT)],
    )

    plan = plan_dispatch(multi_state, record)

    assert plan.cycles[0].events_to_fire == []
    assert plan.cycles[0].updated_cycle_record.highest_notified_stage == Stage.H4_BREAKOUT


def test_a_tracked_cycle_never_regresses_its_own_highest_notified_stage():
    # e.g. a stop-out gate caps the freshly-derived stage at H1_BREAKOUT
    # even though SIGNAL_SENT was already reached (and notified) earlier
    # this same cycle's own life so far.
    multi_state = make_multi_state(cycle_stage=Stage.H1_BREAKOUT, is_new=False)
    record = PairLedgerRecord(
        daily_candidate_notified=True,
        cycles=[CycleRecord(key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT, highest_notified_stage=Stage.SIGNAL_SENT)],
    )

    plan = plan_dispatch(multi_state, record)

    assert plan.cycles[0].events_to_fire == []
    assert plan.cycles[0].updated_cycle_record.highest_notified_stage == Stage.SIGNAL_SENT


def test_a_new_cycle_reaching_signal_sent_fires_three_events_and_returns_the_signal():
    draft = make_draft()
    multi_state = make_multi_state(cycle_stage=Stage.SIGNAL_SENT, pending_signal=draft, is_new=True)
    record = PairLedgerRecord(daily_candidate_notified=True)

    plan = plan_dispatch(multi_state, record)

    cycle_plan = plan.cycles[0]
    assert cycle_plan.events_to_fire == ["h4_breakout", "h4_rejection", "h1_breakout"]
    assert cycle_plan.signal_to_send is draft
    assert cycle_plan.updated_cycle_record.highest_notified_stage == Stage.SIGNAL_SENT


def test_does_not_resend_an_identical_signal_already_recorded_for_that_cycle():
    draft = make_draft(entry_price=110.0)
    multi_state = make_multi_state(cycle_stage=Stage.SIGNAL_SENT, pending_signal=draft, is_new=False)
    record = PairLedgerRecord(
        daily_candidate_notified=True,
        cycles=[CycleRecord(
            key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT,
            highest_notified_stage=Stage.SIGNAL_SENT, last_signal=_emitted_signal_matching(draft),
        )],
    )

    plan = plan_dispatch(multi_state, record)

    assert plan.cycles[0].signal_to_send is None


def test_resends_when_the_pending_signal_differs_from_that_cycles_recorded_one():
    old_draft = make_draft(entry_price=110.0)
    new_draft = make_draft(entry_price=115.0)
    multi_state = make_multi_state(cycle_stage=Stage.SIGNAL_SENT, pending_signal=new_draft, is_new=False)
    record = PairLedgerRecord(
        daily_candidate_notified=True,
        cycles=[CycleRecord(
            key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT,
            highest_notified_stage=Stage.SIGNAL_SENT, last_signal=_emitted_signal_matching(old_draft),
        )],
    )

    plan = plan_dispatch(multi_state, record)

    assert plan.cycles[0].signal_to_send is new_draft


def test_multiple_cycles_are_diffed_independently_in_one_call():
    # Cycle A is brand new, already at H1_BREAKOUT. Cycle B is
    # already-tracked and unchanged. Each gets its own events/signal
    # decision, keyed by its own identity -- neither leaks into the other.
    a_state = PairCycleState(
        key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=datetime(2026, 1, 1, 8, 0),
        is_new=True, state=make_state(Stage.H1_BREAKOUT),
    )
    b_state = PairCycleState(
        key_level_type=POIType.SUPPORT_KEY_LEVEL, key_level_formed_at=datetime(2026, 1, 1, 16, 0),
        is_new=False, state=make_state(Stage.H4_REJECTION),
    )
    multi_state = MultiCycleState(daily_bias=make_daily_bias(), day_killed=None, cycles=[a_state, b_state])
    record = PairLedgerRecord(
        daily_candidate_notified=True,
        cycles=[CycleRecord(
            key_level_type=POIType.SUPPORT_KEY_LEVEL, key_level_formed_at=datetime(2026, 1, 1, 16, 0),
            highest_notified_stage=Stage.H4_REJECTION,
        )],
    )

    plan = plan_dispatch(multi_state, record)

    plans_by_type = {c.key_level_type: c for c in plan.cycles}
    assert plans_by_type[POIType.RESISTANCE_KEY_LEVEL].events_to_fire == ["h4_breakout", "h4_rejection", "h1_breakout"]
    assert plans_by_type[POIType.SUPPORT_KEY_LEVEL].events_to_fire == []
