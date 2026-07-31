"""Thin wrapper around the Laravel backend's internal API
(`/api/internal/*`). No strategy logic here -- just HTTP plus the shared
bearer-token auth scheme.

UNVERIFIED beyond fetch_config: post_signal/post_pair_event/
post_health_check have never been exercised against a running backend in
this build environment (no live Laravel instance reachable here). The
request shapes below are built directly from the API reference doc, and
fetch_config's HTTP mechanics (headers, error handling via
raise_for_status) are shared/tested, but the actual round-trip for these
three has not been confirmed live -- test against your real backend
before relying on it.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

import httpx

from .strategy.models import SignalDraft, reported_daily_rejection_date, reported_intraday_wat_time


def _signal_payload(draft: SignalDraft) -> Dict[str, Any]:
    """Builds the POST /api/internal/signals body.

    Note: `suggested_extended_tp` has no dedicated field in the actual
    request contract (only `entry_price`/`sl_price`/`tp_price`/
    `reasoning_metadata`, per the API reference) -- `reasoning_metadata`
    is explicitly schema-free ("no sub-schema enforced"), so that's where
    it's folded in. This also means it naturally surfaces to subscribers
    via GET /api/subscriber/signals/{signal}/explanation, which returns
    the full reasoning object -- satisfying the spec's "surfaced to the
    subscriber via the dashboard" requirement through that view rather
    than a dedicated trade_logs column.
    """
    reasoning_metadata = draft.reasoning.to_dict()
    reasoning_metadata["daily_rejection_date"] = reported_daily_rejection_date(
        reasoning_metadata["daily_rejection_date"]
    )
    if draft.suggested_extended_tp is not None:
        reasoning_metadata = dict(reasoning_metadata, suggested_extended_tp=draft.suggested_extended_tp)

    return {
        "pair_id": draft.pair_id,
        "direction": draft.direction.value,
        "entry_price": draft.entry_price,
        "sl_price": draft.sl_price,
        "tp_price": draft.tp_price,
        "entry_type": draft.entry_type,
        "parent_signal_id": draft.parent_signal_id,
        "expiry_time": reported_intraday_wat_time(draft.expiry_time).isoformat(),
        "reasoning_metadata": reasoning_metadata,
    }


class BackendClient:
    def __init__(self, base_url: str, api_token: str, timeout: float = 10.0):
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_token}"}
        self._timeout = timeout

    def fetch_config(self) -> Dict[str, Any]:
        """GET /api/internal/config -- raw JSON body, untouched. Parsing
        and override/default resolution happens in `analyzer.config`,
        not here, so this stays a pure HTTP boundary."""
        response = httpx.get(
            f"{self._base_url}/internal/config",
            headers=self._headers,
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json()

    def post_signal(self, draft: SignalDraft) -> Dict[str, Any]:
        """POST /api/internal/signals. Returns the created signal
        resource (shape B's `data` -- includes the backend-assigned
        `id`, which the caller needs to record in the ledger as
        `last_signal.signal_id` and to pass as `parent_signal_id` for
        any SCOB add-ons)."""
        response = httpx.post(
            f"{self._base_url}/internal/signals",
            headers=self._headers,
            json=_signal_payload(draft),
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json()["data"]

    def post_pair_event(self, pair_id: int, event_type: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """POST /api/internal/pairs/{pair}/events. Fire-and-forget --
        queues an admin email, never creates a signal."""
        response = httpx.post(
            f"{self._base_url}/internal/pairs/{pair_id}/events",
            headers=self._headers,
            json={"event_type": event_type, "metadata": metadata or {}},
            timeout=self._timeout,
        )
        response.raise_for_status()

    def post_health_check(self, feed: str, timestamp: datetime) -> None:
        """POST /api/internal/health-check. Called once per cycle
        regardless of whether anything else happened, so
        GET /api/admin/feed-health can tell a live-but-quiet feed apart
        from a dead one."""
        response = httpx.post(
            f"{self._base_url}/internal/health-check",
            headers=self._headers,
            json={"feed": feed, "timestamp": timestamp.isoformat()},
            timeout=self._timeout,
        )
        response.raise_for_status()
