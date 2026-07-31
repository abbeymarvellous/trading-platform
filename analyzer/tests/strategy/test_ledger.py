from datetime import datetime

from analyzer.strategy.ledger import CycleRecord, Ledger, PairLedgerRecord
from analyzer.strategy.models import Direction, EmittedSignalInfo, POIType, Stage


def make_signal(**overrides):
    base = dict(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.0, sl_price=90.0,
        tp_price=170.0, emitted_at=datetime(2026, 1, 1, 12, 0), reset_at=datetime(2026, 1, 1, 0, 0),
        signal_id=42, scob_addon_count=1, scob_risk_used_pct=0.5,
    )
    base.update(overrides)
    return EmittedSignalInfo(**base)


def make_cycle(**overrides):
    base = dict(
        key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=datetime(2026, 1, 1, 8, 0),
        highest_notified_stage=Stage.H1_BREAKOUT, last_signal=make_signal(),
        emitted_scob_times=frozenset({datetime(2026, 1, 1, 13, 5), datetime(2026, 1, 1, 13, 20)}),
        cancelled=False,
    )
    base.update(overrides)
    return CycleRecord(**base)


def test_get_returns_default_record_when_nothing_stored(tmp_path):
    ledger = Ledger(str(tmp_path / "ledger.sqlite3"))
    record = ledger.get("EURUSD")
    assert record == PairLedgerRecord()
    assert record.daily_candidate_notified is False
    assert record.day_killed is False
    assert record.pair_stopped_out is False
    assert record.cycles == []


def test_save_and_get_round_trips_all_fields(tmp_path):
    ledger = Ledger(str(tmp_path / "ledger.sqlite3"))
    record = PairLedgerRecord(
        reset_at=datetime(2026, 1, 1, 0, 0),
        daily_candidate_notified=True,
        day_killed=False,
        pair_stopped_out=True,
        cycles=[make_cycle(), make_cycle(key_level_type=POIType.SUPPORT_KEY_LEVEL, key_level_formed_at=datetime(2026, 1, 1, 16, 0), cancelled=True)],
    )
    ledger.save("EURUSD", record)

    reloaded = ledger.get("EURUSD")
    assert reloaded.reset_at == record.reset_at
    assert reloaded.daily_candidate_notified is True
    assert reloaded.day_killed is False
    assert reloaded.pair_stopped_out is True
    assert len(reloaded.cycles) == 2

    first, second = sorted(reloaded.cycles, key=lambda c: c.key_level_formed_at)
    assert first.key_level_type == POIType.RESISTANCE_KEY_LEVEL
    assert first.key_level_formed_at == datetime(2026, 1, 1, 8, 0)
    assert first.highest_notified_stage == Stage.H1_BREAKOUT
    assert first.last_signal == make_signal()
    assert first.emitted_scob_times == frozenset({datetime(2026, 1, 1, 13, 5), datetime(2026, 1, 1, 13, 20)})
    assert first.cancelled is False

    assert second.key_level_type == POIType.SUPPORT_KEY_LEVEL
    assert second.cancelled is True


def test_save_upserts_an_existing_symbol(tmp_path):
    ledger = Ledger(str(tmp_path / "ledger.sqlite3"))
    ledger.save("EURUSD", PairLedgerRecord(daily_candidate_notified=True))
    ledger.save("EURUSD", PairLedgerRecord(daily_candidate_notified=True, pair_stopped_out=True))

    assert ledger.get("EURUSD").pair_stopped_out is True


def test_records_for_different_symbols_are_independent(tmp_path):
    ledger = Ledger(str(tmp_path / "ledger.sqlite3"))
    ledger.save("EURUSD", PairLedgerRecord(day_killed=True))
    ledger.save("GBPUSD", PairLedgerRecord(day_killed=False))

    assert ledger.get("EURUSD").day_killed is True
    assert ledger.get("GBPUSD").day_killed is False


def test_clear_wipes_progress_but_sets_the_new_reset_at(tmp_path):
    ledger = Ledger(str(tmp_path / "ledger.sqlite3"))
    ledger.save("EURUSD", PairLedgerRecord(
        daily_candidate_notified=True,
        day_killed=True,
        pair_stopped_out=True,
        cycles=[make_cycle()],
    ))

    new_reset_at = datetime(2026, 1, 2, 0, 0)
    ledger.clear("EURUSD", new_reset_at)

    record = ledger.get("EURUSD")
    assert record.reset_at == new_reset_at
    assert record.daily_candidate_notified is False
    assert record.day_killed is False
    assert record.pair_stopped_out is False
    assert record.cycles == []


def test_persists_to_disk_across_separate_ledger_instances(tmp_path):
    db_path = str(tmp_path / "ledger.sqlite3")
    Ledger(db_path).save("EURUSD", PairLedgerRecord(cycles=[make_cycle()]))

    reopened = Ledger(db_path)
    reloaded = reopened.get("EURUSD")
    assert len(reloaded.cycles) == 1
    assert reloaded.cycles[0].key_level_type == POIType.RESISTANCE_KEY_LEVEL
