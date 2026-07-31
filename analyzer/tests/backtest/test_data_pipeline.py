from datetime import datetime, timedelta, timezone
from pathlib import Path

from analyzer.backtest.data_pipeline import (
    MAX_M5_CHUNK_DAYS,
    LazyM5Cache,
    PairSpec,
    fetch_pair_history,
    iter_pair_history,
    load_candles_from_cache,
    save_candles_to_cache,
)
from analyzer.strategy.models import Candle, Timeframe

BASE = datetime(2026, 1, 1)


def make_candles(n=5):
    return [Candle(time=BASE + timedelta(hours=i), open=100 + i, high=101 + i, low=99 + i, close=100.5 + i) for i in range(n)]


def m5_candles_between(date_from, date_to, step_minutes=5):
    """Grid-aligned (relative to BASE), like real MT5 bars: a request
    starting mid-interval still returns bars on the fixed 5-minute grid,
    not one starting exactly at the requested microsecond -- that grid
    alignment is what lets consecutive gap-fetches merge into a
    contiguous series with no artificial sub-5-minute gaps."""
    step = timedelta(minutes=step_minutes)
    offset = (date_from - BASE) % step
    first = date_from if offset == timedelta(0) else date_from + (step - offset)
    candles = []
    t = first
    while t <= date_to:
        candles.append(Candle(time=t, open=1.0, high=1.1, low=0.9, close=1.0))
        t += step
    return candles


def test_save_and_load_candles_round_trip(tmp_path):
    candles = make_candles()
    save_candles_to_cache(candles, tmp_path, "EURUSD", Timeframe.H1)

    loaded = load_candles_from_cache(tmp_path, "EURUSD", Timeframe.H1)
    assert loaded is not None
    assert len(loaded) == len(candles)
    assert loaded[0].time == candles[0].time
    assert loaded[0].open == candles[0].open
    assert loaded[-1].close == candles[-1].close


def test_load_candles_from_cache_returns_none_when_missing(tmp_path):
    assert load_candles_from_cache(tmp_path, "EURUSD", Timeframe.H1) is None


def test_cache_path_sanitizes_symbol_names_with_spaces(tmp_path):
    candles = make_candles()
    save_candles_to_cache(candles, tmp_path, "Volatility 75 Index", Timeframe.D1)
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert " " not in files[0].name


class FakeMt5Client:
    """Stand-in for Mt5Client -- records connect/fetch/shutdown calls
    without touching a real terminal. `fetch_candles_range` returns
    `make_candles(3)` regardless of the requested range/timeframe --
    fine for the D1/H4/H1 eager-fetch tests, which only care about call
    counts, not the returned data's timing."""

    instances = []

    def __init__(self, terminal_path):
        self.terminal_path = terminal_path
        self.connected = False
        self.shutdown_called = False
        self.fetch_calls = []
        FakeMt5Client.instances.append(self)

    def connect(self):
        self.connected = True
        return True

    def fetch_candles_range(self, symbol, timeframe, date_from, date_to):
        self.fetch_calls.append((symbol, timeframe, date_from, date_to))
        return make_candles(3)

    def shutdown(self):
        self.shutdown_called = True
        self.connected = False


class FailingConnectMt5Client(FakeMt5Client):
    def connect(self):
        self.connected = False
        return False


class RangeAwareMt5Client(FakeMt5Client):
    """Returns candles actually spanning the requested [date_from, date_to]
    at a 5-minute step -- needed for LazyM5Cache tests, which assert on
    which sub-ranges get fetched and what ends up cached."""

    def fetch_candles_range(self, symbol, timeframe, date_from, date_to):
        self.fetch_calls.append((symbol, timeframe, date_from, date_to))
        return m5_candles_between(date_from, date_to)


def test_fetch_pair_history_uses_cache_when_present(tmp_path):
    # Only H1 is ever cached now -- D1/H4 are derived from it (see
    # candle_construction), never separately cached, so seeding D1/H4
    # cache files here would just be inert leftovers.
    save_candles_to_cache(make_candles(2), tmp_path, "EURUSD", Timeframe.H1)

    client = FakeMt5Client("dummy")
    data = fetch_pair_history(client, "EURUSD", "deriv", tmp_path)

    assert client.fetch_calls == []  # never touched MT5 -- served entirely from cache
    assert len(data.h1) == 2
    assert isinstance(data.m5, LazyM5Cache)  # M5 is never eagerly fetched/cached here


def test_fetch_pair_history_fetches_and_caches_when_missing(tmp_path):
    client = FakeMt5Client("dummy")
    data = fetch_pair_history(client, "EURUSD", "deriv", tmp_path)

    assert len(client.fetch_calls) == 1  # H1 only now -- D1/H4 derived, M5 is lazy
    assert client.fetch_calls[0][1] == Timeframe.H1
    assert len(data.h1) == 3
    assert load_candles_from_cache(tmp_path, "EURUSD", Timeframe.H1) is not None
    assert load_candles_from_cache(tmp_path, "EURUSD", Timeframe.M5) is None  # untouched


def test_fetch_pair_history_force_refresh_ignores_existing_cache(tmp_path):
    save_candles_to_cache(make_candles(2), tmp_path, "EURUSD", Timeframe.H1)

    client = FakeMt5Client("dummy")
    fetch_pair_history(client, "EURUSD", "deriv", tmp_path, force_refresh=True)

    assert len(client.fetch_calls) == 1


def test_fetch_pair_history_derives_d1_and_h4_from_the_fetched_h1(tmp_path):
    # A realistic-length H1 range (5 days) so D1/H4 derivation actually
    # produces candles -- distinct from the cache/fetch-count tests above,
    # which use tiny H1 fixtures that intentionally never span a full
    # D1/H4 window.
    class RealisticClient(FakeMt5Client):
        def fetch_candles_range(self, symbol, timeframe, date_from, date_to):
            self.fetch_calls.append((symbol, timeframe, date_from, date_to))
            return [
                Candle(time=BASE + timedelta(hours=i), open=100 + i, high=101 + i, low=99 + i, close=100.5 + i)
                for i in range(24 * 5)
            ]

    client = RealisticClient("dummy")
    data = fetch_pair_history(client, "Volatility 75 Index", "deriv", tmp_path)

    assert len(client.fetch_calls) == 1
    assert len(data.h1) == 24 * 5
    assert len(data.d1) > 0
    assert len(data.h4) > 0
    # D1/H4 are derived, never independently cached.
    assert load_candles_from_cache(tmp_path, "Volatility 75 Index", Timeframe.D1) is None
    assert load_candles_from_cache(tmp_path, "Volatility 75 Index", Timeframe.H4) is None


def test_fetch_pair_history_sets_history_end_to_the_fetch_cutoff(tmp_path):
    client = FakeMt5Client("dummy")
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    data = fetch_pair_history(client, "EURUSD", "deriv", tmp_path)
    after = datetime.now(timezone.utc).replace(tzinfo=None)

    assert before <= data.history_end <= after


def test_iter_pair_history_is_sequential_deriv_then_forex(tmp_path):
    FakeMt5Client.instances = []
    pairs = [
        PairSpec(symbol="Volatility 75 Index", broker_source="deriv"),
        PairSpec(symbol="EURUSD", broker_source="forex_com"),
    ]

    results = dict(iter_pair_history(
        pairs, deriv_terminal_path="deriv/terminal64.exe", forex_terminal_path="forex/terminal64.exe",
        cache_dir=tmp_path, client_factory=FakeMt5Client,
    ))

    assert set(results.keys()) == {"Volatility 75 Index", "EURUSD"}
    assert len(FakeMt5Client.instances) == 2
    deriv_client, forex_client = FakeMt5Client.instances
    assert deriv_client.terminal_path == "deriv/terminal64.exe"
    assert forex_client.terminal_path == "forex/terminal64.exe"
    assert deriv_client.shutdown_called is True
    assert forex_client.shutdown_called is True
    assert [c[0] for c in deriv_client.fetch_calls] == ["Volatility 75 Index"]  # H1 only now
    assert [c[0] for c in forex_client.fetch_calls] == ["EURUSD"]


def test_iter_pair_history_keeps_the_connection_open_while_a_pair_is_being_consumed(tmp_path):
    """The whole point of the generator shape: the connection must still
    be open (not yet shut down) when the caller is doing per-pair work
    between two `next()` calls -- e.g. running a lazy M5 fetch mid-
    simulation."""
    FakeMt5Client.instances = []
    pairs = [
        PairSpec(symbol="EURUSD", broker_source="forex_com"),
        PairSpec(symbol="GBPUSD", broker_source="forex_com"),
    ]

    gen = iter_pair_history(
        pairs, deriv_terminal_path="deriv/terminal64.exe", forex_terminal_path="forex/terminal64.exe",
        cache_dir=tmp_path, client_factory=FakeMt5Client,
    )
    symbol, data = next(gen)
    client = FakeMt5Client.instances[0]
    assert symbol == "EURUSD"
    assert client.shutdown_called is False  # still mid-broker -- must not have disconnected yet

    list(gen)  # drain the rest
    assert client.shutdown_called is True


def test_iter_pair_history_skips_broker_with_no_pairs(tmp_path):
    FakeMt5Client.instances = []
    pairs = [PairSpec(symbol="EURUSD", broker_source="forex_com")]

    list(iter_pair_history(
        pairs, deriv_terminal_path="deriv/terminal64.exe", forex_terminal_path="forex/terminal64.exe",
        cache_dir=tmp_path, client_factory=FakeMt5Client,
    ))

    assert len(FakeMt5Client.instances) == 1  # never even instantiated a Deriv client


def test_iter_pair_history_continues_past_a_connect_failure(tmp_path):
    pairs = [
        PairSpec(symbol="Volatility 75 Index", broker_source="deriv"),
        PairSpec(symbol="EURUSD", broker_source="forex_com"),
    ]

    def factory(path):
        return FailingConnectMt5Client(path) if "deriv" in path else FakeMt5Client(path)

    results = dict(iter_pair_history(
        pairs, deriv_terminal_path="deriv/terminal64.exe", forex_terminal_path="forex/terminal64.exe",
        cache_dir=tmp_path, client_factory=factory,
    ))

    assert "Volatility 75 Index" not in results
    assert "EURUSD" in results


def test_iter_pair_history_continues_past_a_single_pair_failure(tmp_path):
    class PartiallyFailingClient(FakeMt5Client):
        def fetch_candles_range(self, symbol, timeframe, date_from, date_to):
            if symbol == "BROKEN":
                raise RuntimeError("simulated MT5 failure")
            return super().fetch_candles_range(symbol, timeframe, date_from, date_to)

    pairs = [
        PairSpec(symbol="BROKEN", broker_source="forex_com"),
        PairSpec(symbol="EURUSD", broker_source="forex_com"),
    ]
    results = dict(iter_pair_history(
        pairs, deriv_terminal_path="deriv/terminal64.exe", forex_terminal_path="forex/terminal64.exe",
        cache_dir=tmp_path, client_factory=PartiallyFailingClient,
    ))

    assert "BROKEN" not in results
    assert "EURUSD" in results


# -- LazyM5Cache --------------------------------------------------------

def test_lazy_m5_cache_fetches_and_returns_the_requested_range(tmp_path):
    client = RangeAwareMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)

    date_from, date_to = BASE, BASE + timedelta(hours=1)
    result = cache.get_range(date_from, date_to)

    assert len(client.fetch_calls) == 1
    assert client.fetch_calls[0][2] == date_from
    assert client.fetch_calls[0][3] == date_to
    assert result[0].time == date_from
    assert result[-1].time <= date_to


def test_lazy_m5_cache_repeat_call_within_covered_range_is_a_cache_hit(tmp_path):
    client = RangeAwareMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)

    date_from, date_to = BASE, BASE + timedelta(hours=1)
    cache.get_range(date_from, date_to)
    cache.get_range(date_from, date_to)  # fully within what's already covered

    assert len(client.fetch_calls) == 1


def test_lazy_m5_cache_only_fetches_the_missing_gap(tmp_path):
    client = RangeAwareMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)

    cache.get_range(BASE, BASE + timedelta(hours=1))
    cache.get_range(BASE, BASE + timedelta(hours=2))  # only the second hour is new

    assert len(client.fetch_calls) == 2
    second_call = client.fetch_calls[1]
    assert second_call[2] > BASE  # gap fetch starts after the first hour, not from BASE again
    assert second_call[3] == BASE + timedelta(hours=2)


def test_lazy_m5_cache_merges_results_across_multiple_gaps(tmp_path):
    client = RangeAwareMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)

    cache.get_range(BASE, BASE + timedelta(minutes=30))
    cache.get_range(BASE + timedelta(hours=2), BASE + timedelta(hours=2, minutes=30))
    # Bridges the gap between the two islands above -- should fetch only
    # the still-missing middle segment, not re-fetch either island.
    result = cache.get_range(BASE, BASE + timedelta(hours=2, minutes=30))

    assert len(client.fetch_calls) == 3
    assert result[0].time == BASE
    assert result[-1].time <= BASE + timedelta(hours=2, minutes=30)
    # No gaps in the merged, returned series.
    for a, b in zip(result, result[1:]):
        assert (b.time - a.time) == timedelta(minutes=5)


def test_lazy_m5_cache_splits_large_gap_into_chunks(tmp_path):
    # Plain FakeMt5Client here (not RangeAwareMt5Client) -- this test only
    # cares about call count/spans, and generating real 5-minute-step
    # candles across a 250-day gap would be needlessly slow.
    client = FakeMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)

    span_days = MAX_M5_CHUNK_DAYS * 2 + 10
    cache.get_range(BASE, BASE + timedelta(days=span_days))

    assert len(client.fetch_calls) == 3  # 2 full MAX_M5_CHUNK_DAYS chunks + a remainder
    for _, _, chunk_from, chunk_to in client.fetch_calls:
        assert (chunk_to - chunk_from) <= timedelta(days=MAX_M5_CHUNK_DAYS)


def test_lazy_m5_cache_force_refresh_ignores_existing_disk_cache(tmp_path):
    client = RangeAwareMt5Client("dummy")
    warm_cache = LazyM5Cache(client, "EURUSD", tmp_path)
    warm_cache.get_range(BASE, BASE + timedelta(hours=1))
    assert len(client.fetch_calls) == 1

    fresh_client = RangeAwareMt5Client("dummy")
    fresh_cache = LazyM5Cache(fresh_client, "EURUSD", tmp_path, force_refresh=True)
    fresh_cache.get_range(BASE, BASE + timedelta(hours=1))

    assert len(fresh_client.fetch_calls) == 1  # refetched despite the disk cache covering this range


def test_lazy_m5_cache_persists_and_reloads_from_disk(tmp_path):
    client = RangeAwareMt5Client("dummy")
    cache = LazyM5Cache(client, "EURUSD", tmp_path)
    cache.get_range(BASE, BASE + timedelta(hours=1))

    reloaded_client = RangeAwareMt5Client("dummy")
    reloaded_cache = LazyM5Cache(reloaded_client, "EURUSD", tmp_path)
    result = reloaded_cache.get_range(BASE, BASE + timedelta(hours=1))

    assert reloaded_client.fetch_calls == []  # served entirely from the prior run's disk cache
    assert len(result) > 0
