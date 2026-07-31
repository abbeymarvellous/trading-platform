from datetime import datetime

import httpx

from analyzer.backend_client import BackendClient
from analyzer.strategy.models import Direction, ReasoningTrail, SignalDraft


def make_draft(**overrides):
    base = dict(
        pair_id=7, pair_symbol="EURUSD", direction=Direction.BUY, entry_price=1.1,
        sl_price=1.095, tp_price=1.115, entry_type="QMR", parent_signal_id=None,
        expiry_time=datetime(2026, 7, 6, 16, 0), reasoning=ReasoningTrail(
            daily_poi_type="resistance_key_level", entry_model_used="QMR", risk_reward_ratio=3.4,
        ), suggested_extended_tp=1.12,
    )
    base.update(overrides)
    return SignalDraft(**base)


def test_fetch_config_sends_bearer_token_and_returns_json(monkeypatch):
    captured = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return httpx.Response(200, json={"pairs": [], "settings": {}}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)

    client = BackendClient(base_url="http://localhost/api/", api_token="secret-token")
    result = client.fetch_config()

    assert captured["url"] == "http://localhost/api/internal/config"
    assert captured["headers"]["Authorization"] == "Bearer secret-token"
    assert result == {"pairs": [], "settings": {}}


def test_fetch_config_raises_on_error_status(monkeypatch):
    def fake_get(url, headers=None, timeout=None):
        return httpx.Response(401, json={"message": "Unauthenticated."}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)

    client = BackendClient(base_url="http://localhost/api", api_token="bad-token")
    try:
        client.fetch_config()
        assert False, "expected raise_for_status to raise"
    except httpx.HTTPStatusError:
        pass


def test_post_signal_sends_expected_payload_and_returns_created_resource(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return httpx.Response(
            201, json={"data": {"id": 42, **json}}, request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="secret-token")
    result = client.post_signal(make_draft())

    assert captured["url"] == "http://localhost/api/internal/signals"
    assert captured["headers"]["Authorization"] == "Bearer secret-token"
    body = captured["json"]
    assert body["pair_id"] == 7
    assert body["direction"] == "buy"
    assert body["entry_type"] == "QMR"
    # +1h: the verified, DST-independent cache-naive -> WAT wall-clock
    # offset for any intraday moment on this feed -- expiry_time is a
    # raw cache-naive H1-derived instant, corrected at this same
    # reporting boundary as daily_rejection_date.
    assert body["expiry_time"] == "2026-07-06T17:00:00"
    # suggested_extended_tp has no dedicated top-level field -- it's folded
    # into reasoning_metadata, which is explicitly schema-free.
    assert "suggested_extended_tp" not in body
    assert body["reasoning_metadata"]["suggested_extended_tp"] == 1.12
    assert body["reasoning_metadata"]["daily_poi_type"] == "resistance_key_level"
    assert result["id"] == 42


def test_post_signal_corrects_daily_rejection_date_to_the_wat_calendar_date(monkeypatch):
    # Real case: Volatility 75 Index's D1 candle for WAT July 2, 2026 is
    # stored cache-naive as 2026-07-01 21:00 (Deriv's D1 anchor hour).
    # state_deriver.py reports daily_rejection_date="2026-07-01" from that
    # candle's cache-naive .date() -- correct in server-time terms, but a
    # day behind what a human sees on their WAT/TradingView chart for the
    # same candle. The exported payload must show the WAT date, "2026-07-02".
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return httpx.Response(201, json={"data": {"id": 1}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="t")
    client.post_signal(make_draft(reasoning=ReasoningTrail(
        daily_poi_type="resistance_key_level", entry_model_used="QMR", risk_reward_ratio=3.4,
        daily_rejection_date="2026-07-01",
    )))

    assert captured["json"]["reasoning_metadata"]["daily_rejection_date"] == "2026-07-02"


def test_post_signal_omits_suggested_extended_tp_from_reasoning_when_none(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return httpx.Response(201, json={"data": {"id": 1}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="t")
    client.post_signal(make_draft(suggested_extended_tp=None))

    assert "suggested_extended_tp" not in captured["json"]["reasoning_metadata"]


def test_post_pair_event_sends_event_type_and_metadata(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return httpx.Response(202, json={"message": "Event recorded."}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="t")
    client.post_pair_event(7, "h4_breakout", metadata={"level": 1.0842})

    assert captured["url"] == "http://localhost/api/internal/pairs/7/events"
    assert captured["json"] == {"event_type": "h4_breakout", "metadata": {"level": 1.0842}}


def test_post_pair_event_defaults_metadata_to_empty_dict(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["json"] = json
        return httpx.Response(202, json={"message": "Event recorded."}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="t")
    client.post_pair_event(7, "daily_setup_sighted")

    assert captured["json"] == {"event_type": "daily_setup_sighted", "metadata": {}}


def test_post_health_check_sends_feed_and_iso_timestamp(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return httpx.Response(200, json={"message": "Health check recorded."}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)

    client = BackendClient(base_url="http://localhost/api", api_token="t")
    client.post_health_check("deriv", datetime(2026, 7, 6, 12, 0))

    assert captured["url"] == "http://localhost/api/internal/health-check"
    assert captured["json"] == {"feed": "deriv", "timestamp": "2026-07-06T12:00:00"}
