from datetime import datetime, timedelta

import pytest

from analyzer.scheduler import ASSUMED_SCOB_RISK_PCT, process_scobs
from analyzer.strategy.ledger import CycleRecord, PairLedgerRecord
from analyzer.strategy.models import Candle, Direction, EmittedSignalInfo, POIType

from tests.strategy.test_derive_pair_state import make_config

BASE = datetime(2026, 1, 1)
KEY_LEVEL_TYPE = POIType.RESISTANCE_KEY_LEVEL
KEY_LEVEL_FORMED_AT = BASE


def m5(rows, start=1):
    return [Candle(time=BASE + timedelta(minutes=5 * (start + i)), open=o, high=h, low=l, close=c)
            for i, (o, h, l, c) in enumerate(rows)]


def make_parent(scob_addon_count=0, scob_risk_used_pct=0.0):
    return EmittedSignalInfo(
        entry_type="RBS", direction=Direction.BUY, entry_price=110.0, sl_price=90.0, tp_price=200.0,
        emitted_at=BASE, reset_at=BASE, signal_id=42,
        scob_addon_count=scob_addon_count, scob_risk_used_pct=scob_risk_used_pct,
    )


def make_cycle_record(last_signal=None, emitted_scob_times=frozenset()):
    return CycleRecord(
        key_level_type=KEY_LEVEL_TYPE, key_level_formed_at=KEY_LEVEL_FORMED_AT,
        last_signal=last_signal, emitted_scob_times=emitted_scob_times,
    )


# Two clean SCOB patterns, both well within the parent's drawdown zone
# (90-110) -- same fixture shape as the backtester's equivalent test.
TWO_SCOB_ROWS = [
    (105, 106, 104, 105),
    (105, 106, 95, 97),      # sweep #1
    (97, 108, 96, 107),      # confirm #1 -> entry at 106
    (107, 108, 106, 107),
    (107, 108, 96, 98),      # sweep #2
    (98, 109, 97, 108.5),    # confirm #2 -> entry at 108
]


class FakeBackend:
    def __init__(self):
        self.posted = []

    def post_signal(self, draft):
        self.posted.append(draft)
        return {"id": len(self.posted)}


class FailingBackend(FakeBackend):
    def post_signal(self, draft):
        raise RuntimeError("simulated POST failure")


class FakeLedger:
    """In-memory stand-in matching the real Ledger's get/save contract --
    process_scobs re-reads via `get` before merging its own cycle update
    back in, so a FakeLedger needs to actually round-trip, not just
    record calls."""

    def __init__(self, initial: PairLedgerRecord):
        self._records = {}
        self._initial = initial
        self.saved = []

    def get(self, symbol):
        return self._records.get(symbol, self._initial)

    def save(self, symbol, record):
        self._records[symbol] = record
        self.saved.append((symbol, record))


# scob_stacking_risk_cap_pct is a whole-number percentage in config (e.g.
# "3" means 3%) -- the same 0-100 convention as the EA's own
# max_total_risk_pct -- NOT a fraction like ASSUMED_SCOB_RISK_PCT (0.01 =
# 1%). This constant converts an assumed-risk-fraction budget into the
# equivalent config-style cap value, so test cap values stay expressed in
# terms of "how many ASSUMED_SCOB_RISK_PCT units," not magic numbers.
def _cap_for_n_units(n):
    return n * ASSUMED_SCOB_RISK_PCT * 100


def _config(cap_pct):
    return make_config(scob_stacking_risk_cap_pct=cap_pct)


def test_process_scobs_does_nothing_without_a_parent_signal():
    record = PairLedgerRecord()
    ledger = FakeLedger(record)
    process_scobs(_config(100), FakeBackend(), ledger, record, make_cycle_record(), [])
    assert ledger.saved == []


def test_process_scobs_does_nothing_once_the_parent_has_stopped_out():
    parent = make_parent()
    cycle = make_cycle_record(last_signal=parent)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    # Stop-out check and SCOB detection now share the SAME m5_candles list
    # (both fetched once by process_pair) -- a single M5 candle whose low
    # <= sl(90) is enough; has_stopped_out short-circuits before any SCOB
    # pattern in the rest of the list would even be considered.
    m5_stopped_out = [Candle(time=BASE + timedelta(minutes=5), open=95, high=96, low=85, close=90)]

    backend = FakeBackend()
    ledger = FakeLedger(record)
    process_scobs(_config(100), backend, ledger, record, cycle, m5_stopped_out)

    assert backend.posted == []
    assert ledger.saved == []


def test_process_scobs_emits_every_scob_when_the_cap_is_generous():
    parent = make_parent()
    cycle = make_cycle_record(last_signal=parent)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    backend = FakeBackend()
    ledger = FakeLedger(record)

    process_scobs(_config(cap_pct=100), backend, ledger, record, cycle, m5(TWO_SCOB_ROWS))

    assert len(backend.posted) == 2
    _, saved_record = ledger.saved[-1]
    saved_cycle = saved_record.cycles[0]
    assert saved_cycle.last_signal.scob_addon_count == 2
    assert saved_cycle.last_signal.scob_risk_used_pct == pytest.approx(2 * ASSUMED_SCOB_RISK_PCT)
    assert len(saved_cycle.emitted_scob_times) == 2


def test_process_scobs_stops_once_the_cap_would_be_exceeded():
    # Parent's own 1% + one addon's 1% = 2%, exactly at the cap (config
    # value "2" = 2%); a second addon would push it to 3%, over the cap
    # -- so only the first fires.
    parent = make_parent()
    cycle = make_cycle_record(last_signal=parent)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    backend = FakeBackend()
    ledger = FakeLedger(record)

    process_scobs(_config(cap_pct=_cap_for_n_units(2)), backend, ledger, record, cycle, m5(TWO_SCOB_ROWS))

    assert len(backend.posted) == 1
    _, saved_record = ledger.saved[-1]
    saved_cycle = saved_record.cycles[0]
    assert saved_cycle.last_signal.scob_addon_count == 1
    assert saved_cycle.last_signal.scob_risk_used_pct == pytest.approx(ASSUMED_SCOB_RISK_PCT)
    assert len(saved_cycle.emitted_scob_times) == 1


def test_process_scobs_blocks_everything_when_prior_cycles_already_used_up_the_cap():
    # scob_risk_used_pct on the parent simulates addons already emitted in
    # earlier calls -- the cap check must account for those, not just
    # what's found in this single call.
    parent = make_parent(scob_addon_count=2, scob_risk_used_pct=2 * ASSUMED_SCOB_RISK_PCT)
    cycle = make_cycle_record(last_signal=parent)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    backend = FakeBackend()
    ledger = FakeLedger(record)

    process_scobs(_config(cap_pct=_cap_for_n_units(3)), backend, ledger, record, cycle, m5(TWO_SCOB_ROWS))

    assert backend.posted == []
    assert ledger.saved == []  # nothing changed -- no save needed


def test_process_scobs_does_not_re_emit_already_dispatched_sweeps():
    parent = make_parent()
    candles = m5(TWO_SCOB_ROWS)
    already_emitted = frozenset([candles[1].time])  # SCOB #1's sweep candle
    cycle = make_cycle_record(last_signal=parent, emitted_scob_times=already_emitted)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    backend = FakeBackend()
    ledger = FakeLedger(record)

    process_scobs(_config(cap_pct=100), backend, ledger, record, cycle, candles)

    assert len(backend.posted) == 1  # only SCOB #2, #1 already dispatched
    assert backend.posted[0].entry_price == 108


def test_process_scobs_does_not_count_risk_for_a_failed_post():
    parent = make_parent()
    cycle = make_cycle_record(last_signal=parent)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle])
    backend = FailingBackend()
    ledger = FakeLedger(record)

    process_scobs(_config(cap_pct=100), backend, ledger, record, cycle, m5(TWO_SCOB_ROWS))

    assert ledger.saved == []  # neither post succeeded -- nothing to persist


def test_process_scobs_does_not_clobber_a_sibling_cycles_own_concurrent_update():
    # Simulates process_pair calling process_scobs for cycle A, then for
    # cycle B -- B's own save must merge against a fresh read, not
    # against the stale `record` snapshot A was originally given.
    parent_a = make_parent()
    cycle_a = CycleRecord(key_level_type=POIType.RESISTANCE_KEY_LEVEL, key_level_formed_at=BASE, last_signal=parent_a)
    parent_b = make_parent()
    cycle_b = CycleRecord(key_level_type=POIType.SUPPORT_KEY_LEVEL, key_level_formed_at=BASE + timedelta(hours=4), last_signal=parent_b)
    record = PairLedgerRecord(reset_at=BASE, cycles=[cycle_a, cycle_b])
    ledger = FakeLedger(record)

    # A's own SCOB pass saves first (as process_pair would do, in order).
    process_scobs(_config(cap_pct=100), FakeBackend(), ledger, record, cycle_a, m5(TWO_SCOB_ROWS))
    # B's own pass, still holding the ORIGINAL (now-stale) `record` snapshot.
    process_scobs(_config(cap_pct=100), FakeBackend(), ledger, record, cycle_b, m5(TWO_SCOB_ROWS))

    final = ledger.get("EURUSD")  # matches make_config()'s default symbol -- what process_scobs itself reads/writes under
    final_by_type = {c.key_level_type: c for c in final.cycles}
    assert final_by_type[POIType.RESISTANCE_KEY_LEVEL].last_signal.scob_addon_count == 2
    assert final_by_type[POIType.SUPPORT_KEY_LEVEL].last_signal.scob_addon_count == 2
