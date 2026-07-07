# API Reference — Phase 1 Backend

Base URL: `{APP_URL}/api` (e.g. `http://localhost/api` locally). All request/response bodies are JSON unless noted. All endpoints are versionless (no `/v1` prefix) in this phase.

This document is generated from the actual route/controller/FormRequest/Resource source, not from the original spec — it reflects what's implemented, including a few additions/clarifications made during the build (flagged inline where relevant).

---

## 1. Authentication schemes

Four independent schemes are used, one per API surface. There is no scheme that works across surfaces.

| Surface | Scheme | How |
|---|---|---|
| `/api/internal/*` | Shared bearer token | `Authorization: Bearer {ANALYZER_API_TOKEN}` — one static token, not per-user |
| `/api/ea/*` | License key + account token | `license_key` and `account_token` as request fields (query string for GET, body for POST) |
| `/api/subscriber/*` (except register/login) | Sanctum bearer token | `Authorization: Bearer {token}` from `/api/subscriber/login` or `/register` |
| `/api/admin/*` (except login) | Sanctum bearer token | `Authorization: Bearer {token}` from `/api/admin/login` |

Sanctum tokens are guard-specific in practice: a token issued to a subscriber will not authenticate against admin routes and vice versa (enforced by `EnsureUserIsSubscriber` / `EnsureUserIsAdmin` middleware), even though both guards share the same `personal_access_tokens` table.

A failed authentication of any kind returns:
```json
{ "message": "Unauthenticated." }
```
`401 Unauthorized` — except the EA scheme, which returns `401` with `{ "message": "license_key and account_token are required." }` (missing fields) or `{ "message": "Invalid license_key or account_token." }` (bad pair).

## 2. Rate limits

All limits are per-minute, keyed as shown. Exceeding one returns `429 Too Many Requests` with Laravel's standard `{ "message": "Too Many Attempts." }` body and `Retry-After` header.

| Limiter | Limit | Keyed by | Applies to |
|---|---|---|---|
| `analyzer` | 120/min | IP | `/api/internal/*` |
| `ea` | 12/min | `license_key` (falls back to IP) | `/api/ea/*` |
| `auth` | 10/min | IP | `/register`, `/login` (both subscriber and admin) |
| `subscriber-api` | 60/min | authenticated subscriber id (falls back to IP) | authenticated `/api/subscriber/*` |
| `admin-api` | 120/min | authenticated admin id (falls back to IP) | authenticated `/api/admin/*` |

## 3. Response envelope conventions

Three distinct shapes appear across this API — check which one applies per endpoint below:

**A. Unwrapped** — plain `response()->json([...])`. The fields listed are the top-level body.

**B. Single resource** — returned via Laravel API Resources, wrapped in `data`:
```json
{ "data": { /* fields as documented */ } }
```

**C. Paginated collection** — Laravel's default paginated resource envelope:
```json
{
  "data": [ /* array of resource objects */ ],
  "links": { "first": "...", "last": "...", "prev": null, "next": "..." },
  "meta": {
    "current_page": 1, "from": 1, "last_page": 3, "path": "...",
    "per_page": 25, "to": 25, "total": 62,
    "links": [ /* per-page-number link objects */ ]
  }
}
```
One endpoint (`GET /api/admin/signals`) uses a hand-rolled shape that looks similar but is **not** this envelope — its `meta` only has `current_page`/`last_page`/`total` and there is no `links` key. Noted at that endpoint.

**Non-paginated collections** (`.get()` rather than `.paginate()`) use shape B's collection form — `{ "data": [...] }` with no `links`/`meta` at all.

### Validation errors

Any `FormRequest` failure returns Laravel's standard shape, `422 Unprocessable Content`:
```json
{
  "message": "The email field is required.",
  "errors": { "email": ["The email field is required."] }
}
```

---

## 4. Enums

| Enum | Values |
|---|---|
| `license_status` | `trial`, `active`, `expired`, `cancelled`, `suspended` |
| `risk_mode` | `fixed_lot`, `percentage` |
| `broker_source` | `deriv`, `forex_com` |
| `entry_model_preference` | `QMR`, `SBR_RBS` |
| `direction` | `buy`, `sell` |
| `entry_type` | `QMR`, `SBR`, `RBS`, `SCOB_addon` |
| `execution_status` (signal_deliveries) | `pending`, `placed`, `filled`, `expired`, `rejected` |
| `status` (trade_logs) | `open`, `closed_tp`, `closed_sl`, `cancelled` |
| `sender_type` | `subscriber`, `admin` |
| `ticket status` | `open`, `in_progress`, `resolved` |
| `channel` (announcements) | `dashboard`, `email`, `both` |
| `audience_type` | `all`, `license_status`, `manual_list` |
| `notification type` | `admin_announcement`, `major_strategy_change`, `account_suspended`, `trial_ending_soon`, `payment_failed` |
| `poi_type` (used inside `enabled_daily_pois_override` / `enabled_4h_pois_override` and the matching `platform_settings` defaults) | `ocl`, `resistance_key_level`, `support_key_level`, `rbs`, `sbr`, `inverse_ocl` |

---

## 5. Internal Analyzer API

Base: `/api/internal`. Auth: analyzer bearer token. Rate limit: `analyzer`.

### `POST /api/internal/signals`

Request body:
```json
{
  "pair_id": 1,
  "direction": "buy",
  "entry_price": 1.1000,
  "sl_price": 1.0950,
  "tp_price": 1.1150,
  "entry_type": "QMR",
  "parent_signal_id": null,
  "expiry_time": "2026-07-06T16:00:00+00:00",
  "reasoning_metadata": {
    "daily_poi_type": "resistance_key_level",
    "daily_rejection_date": "2026-07-01",
    "h4_breakout_level": 1.0842,
    "h4_rejection_path": "original",
    "h1_breakout_level": 1.0835,
    "entry_model_used": "QMR",
    "entry_model_reason": "QMR preferred for this pair",
    "zone_width_status": "normal_edge",
    "risk_reward_ratio": 3.4
  }
}
```
Validation: `pair_id` required, must exist in `pairs`. `direction` required, `in:buy,sell`. `entry_price`/`sl_price`/`tp_price` required numeric. `entry_type` required, `in:QMR,SBR,RBS,SCOB_addon`. `parent_signal_id` nullable, must exist in `signals`. `expiry_time` required date. `reasoning_metadata` required array (no sub-schema enforced).

Side effect: dispatches `DistributeSignal` (queued) to fan out `signal_deliveries` rows to every currently-eligible licensed account.

Response `201` (shape B):
```json
{
  "data": {
    "id": 42,
    "pair_id": 1,
    "direction": "buy",
    "entry_price": 1.1,
    "sl_price": 1.095,
    "tp_price": 1.115,
    "entry_type": "QMR",
    "parent_signal_id": null,
    "expiry_time": "2026-07-06T16:00:00+00:00",
    "reasoning_metadata": { "...": "as submitted" },
    "created_at": "2026-07-06T12:00:00+00:00"
  }
}
```

### `POST /api/internal/pairs/{pair}/events`

`{pair}` is the numeric `pairs.id`. Does **not** create a signal — only queues an admin email.

Request body:
```json
{
  "event_type": "h4_breakout",
  "metadata": { "level": 1.0842 }
}
```
Validation: `event_type` required, `in:daily_setup_sighted,h4_breakout,h4_rejection,h1_breakout`. `metadata` optional array (any shape — rendered as `key: value` lines in the alert email).

Response `202` (shape A):
```json
{ "message": "Event recorded." }
```

### `POST /api/internal/health-check`

Request body:
```json
{ "feed": "deriv", "timestamp": "2026-07-06T12:00:00Z" }
```
Validation: `feed` required, `in:deriv,forex_com`. `timestamp` required date.

Response `200` (shape A):
```json
{ "message": "Health check recorded." }
```

### `GET /api/internal/config`

No parameters. Returns all **active** pairs plus all non-sensitive `platform_settings` key/values (`resend_api_key` is excluded even though it's stored encrypted — never sent to the analyzer at all).

Response `200` (shape A):
```json
{
  "pairs": [
    {
      "symbol": "EURUSD",
      "broker_source": "forex_com",
      "entry_model_preference": "QMR",
      "is_active": true,
      "poi_tolerance_pct_override": null,
      "sl_buffer_pct_override": null,
      "zone_width_atr_multiplier_override": null,
      "poi_lookback_candles_override": null,
      "scob_stacking_risk_cap_pct_override": null,
      "enabled_daily_pois_override": null,
      "enabled_4h_pois_override": ["ocl", "rbs"]
    }
  ],
  "settings": {
    "trial_days": "14",
    "price_per_account_slot": "50",
    "default_poi_tolerance_pct": "0.1",
    "default_sl_buffer_pct": "0.05",
    "default_zone_width_atr_multiplier": "1.5",
    "default_poi_lookback_candles": "50",
    "default_scob_stacking_risk_cap_pct": "2",
    "deriv_analyzer_enabled": "1",
    "deriv_distribution_enabled": "1",
    "forex_analyzer_enabled": "1",
    "forex_distribution_enabled": "1",
    "abuse_detection_window_hours": "24",
    "default_enabled_daily_pois": "[\"ocl\",\"resistance_key_level\",\"support_key_level\",\"rbs\",\"sbr\",\"inverse_ocl\"]",
    "default_enabled_4h_pois": "[\"ocl\",\"resistance_key_level\",\"support_key_level\",\"rbs\",\"sbr\",\"inverse_ocl\"]"
  }
}
```
Note `settings` values are always strings (raw `platform_settings.value` column) — the analyzer must cast as needed (e.g. `"1"` → boolean, `"14"` → int). `default_enabled_daily_pois` / `default_enabled_4h_pois` are strings containing JSON-encoded arrays — parse them, don't treat them as already-decoded arrays. Per-pair `enabled_daily_pois_override` / `enabled_4h_pois_override`, unlike the settings map, **are** already-decoded JSON arrays (or `null`) since they come from a native `json` column via Eloquent's array cast, not the raw settings key/value store.

---

## 6. EA API

Base: `/api/ea`. Auth: `license_key` + `account_token` request fields. Rate limit: `ea`.

Every request here also runs the rolling-window abuse-detection check as a side effect (see README) — it can flip `account_suspended` to `true` mid-session with no separate signal to the EA beyond the next poll's response.

### `GET /api/ea/pending-signals`

Query params: `license_key`, `account_token` (both required). Optional EA version, sent as **either** header `X-EA-Version` **or** query param `ea_version` (header takes precedence).

Response `200` (shape A) — this is the single most complex endpoint:
```json
{
  "license_status": "active",
  "account_suspended": false,
  "signals": [
    {
      "signal_delivery_id": 101,
      "signal_id": 42,
      "pair": "EURUSD",
      "direction": "buy",
      "entry_price": 1.1,
      "sl_price": 1.095,
      "tp_price": 1.115,
      "entry_type": "QMR",
      "expiry_time": "2026-07-06T16:00:00+00:00",
      "reasoning_metadata": { "...": "full object as stored" }
    }
  ],
  "settings": {
    "risk_mode": "percentage",
    "risk_value": 1.0,
    "max_total_risk_pct": null,
    "allow_scob_addons": true,
    "allow_continuation_entries": true,
    "allow_multi_pair_positions": true
  },
  "tp_updates": [
    { "trade_log_id": 7, "ticket_id": "123456", "confirmed_tp": 1.12 }
  ],
  "ea_outdated": false
}
```

Behavior notes:
- `license_status` is `"expired"` whenever the subscriber's trial has passed `trial_ends_at` even if the DB row hasn't been flipped by the daily job yet (computed live), otherwise the subscriber's actual `license_status` value.
- If `license_status` isn't usable, or the account is suspended, or the subscriber has no `subscriber_settings` row yet: `signals` is `[]` and nothing further is evaluated. `settings` is `null` only when no settings row exists at all (shouldn't normally happen — one is created at registration).
- `tp_updates` and `ea_outdated` are always computed regardless of license/suspension state (existing open trades are never gated).
- Each returned signal has its `delivered_at` timestamp set server-side at the moment it's included in a response — it will not appear again on a subsequent poll (excluded by `execution_status`/`delivered_at`, not by resending). A signal that becomes ineligible after being queued (toggle changed, distribution paused, expired) simply stays out of `signals` until conditions change or it expires — it isn't deleted.
- `X-EA-Version`/`ea_version` is recorded against the licensed_account on every poll regardless of outcome.

### `POST /api/ea/signals/{signal}/acknowledge`

`{signal}` is the numeric `signals.id`.

Request body:
```json
{
  "license_key": "TRD-ABCD-1234-WXYZ",
  "account_token": "…",
  "ticket_id": "123456",
  "lot_size": 0.10,
  "open_price": 1.1000,
  "suggested_extended_tp": 1.1200
}
```
Validation: `license_key`, `account_token`, `ticket_id` required strings. `lot_size`, `open_price` required numeric. `suggested_extended_tp` nullable numeric.

Effect: sets the matching `signal_deliveries` row's `execution_status` to `placed` and `acknowledged_at` to now; creates a `trade_logs` row with `status: "open"`.

Response `201` (shape A):
```json
{ "message": "Acknowledged.", "trade_log_id": 7 }
```
`404` (shape A, `{"message": "Not found."}`) if no undelivered-then-delivered `signal_deliveries` row exists for this `(signal, licensed_account)` pair (e.g. wrong account, or the signal was never actually delivered to this account).

### `POST /api/ea/trades/{tradeLog}/tp-updated`

`{tradeLog}` is the numeric `trade_logs.id`. EA confirms it applied a TP change queued via the subscriber's `confirm-tp` action.

Request body: `license_key`, `account_token` only (no other fields consumed).

Effect: sets `tp_update_pending` back to `false`.

Response `200` (shape A): `{ "message": "TP update confirmed." }`
`404` if the trade log doesn't belong to the authenticating account.

### `POST /api/ea/trades/{tradeLog}/status`

Request body:
```json
{
  "license_key": "…",
  "account_token": "…",
  "status": "closed_tp",
  "close_price": 1.1150
}
```
Validation: `status` required, `in:filled,closed_tp,closed_sl,cancelled`. `close_price` nullable numeric.

**Important distinction**: `"filled"` only updates the related `signal_deliveries.execution_status` to `filled` (the `trade_logs.status` enum has no `filled` value — a trade log is already `"open"` from the moment it's created at acknowledge-time). `"cancelled"` sets the delivery's `execution_status` to `rejected` **and** closes the trade log. `"closed_tp"`/`"closed_sl"` close the trade log (`close_price`, `closed_at` set) without touching the delivery's `execution_status`.

Response `200` (shape A): `{ "message": "Trade status updated." }`
`404` if the trade log doesn't belong to the authenticating account.

---

## 7. Paystack Webhook

### `POST /api/webhooks/paystack`

No Sanctum/EA auth — verified instead via the `x-paystack-signature` header (HMAC-SHA512 of the raw body using `PAYSTACK_SECRET_KEY`). Not rate-limited beyond global defaults.

Only reacts to `event: "charge.success"`; everything else returns `{"message": "Ignored."}`. Idempotent on `data.reference` — a reference already recorded in `payments` (e.g. by the recurring-charge command) short-circuits with `{"message": "Already processed."}`.

On a new `charge.success` for a known subscriber (matched by `data.customer.email`): records a `payments` row, stores `data.authorization.authorization_code` as the subscriber's `paystack_authorization_code`, sets `license_status: "active"`, `subscription_ends_at: now() + 1 month`.

Responses (all shape A, all `200` except signature failure):
- `401` `{"message": "Invalid signature."}`
- `200` `{"message": "Ignored."}` / `{"message": "Already processed."}` / `{"message": "Unknown subscriber."}` / `{"message": "ok"}`

---

## 8. Subscriber API

Base: `/api/subscriber`. `POST /register` and `POST /login` are unauthenticated (rate limit `auth`); everything else requires a Sanctum subscriber token (rate limit `subscriber-api`).

### `POST /api/subscriber/register`

Request body:
```json
{ "name": "Jane Trader", "email": "jane@example.com", "password": "secret123", "password_confirmation": "secret123" }
```
Validation: `name` required string. `email` required, valid email, unique in `subscribers`. `password` required, `confirmed`, min 8 chars.

Effect: creates the subscriber with `license_status: "trial"`, `num_licensed_accounts: 1`, `trial_ends_at = now() + platform_settings.trial_days` (locked in at signup, never retroactively changed by later admin edits to the global default), plus a default `subscriber_settings` row (`risk_mode: "percentage"`, `risk_value: 1`).

Response `201` (shape A — note `subscriber` here is a bare resource object, **not** `{"data": {...}}`, since it's nested rather than returned as the top-level resource):
```json
{
  "subscriber": {
    "id": 1,
    "name": "Jane Trader",
    "email": "jane@example.com",
    "license_key": "TRD-ABCD-1234-WXYZ",
    "num_licensed_accounts": 1,
    "license_status": "trial",
    "trial_ends_at": "2026-07-20T12:00:00+00:00",
    "subscription_ends_at": null
  },
  "token": "1|abcdef123456..."
}
```

### `POST /api/subscriber/login`

Request body: `{ "email": "...", "password": "..." }`.

`422` (shape: standard validation-error shape, but note this is thrown as a `ValidationException` on the `email` field, not a генuine field-format error) if credentials don't match:
```json
{ "message": "These credentials do not match our records.", "errors": { "email": ["These credentials do not match our records."] } }
```
Response `200`: same shape as register's success body (`subscriber` + `token`).

### `POST /api/subscriber/logout`

No body. Revokes the current access token. Response `200`: `{ "message": "Logged out." }`

### `POST /api/subscriber/accounts`

Request body:
```json
{ "mt5_account_number": "12345678", "broker_name": "Deriv" }
```
Validation: both required strings, max 255.

`422` if the subscriber already has `num_licensed_accounts` active accounts registered:
```json
{ "message": "You have reached the number of MT5 accounts included in your current plan. Add another account slot before registering a new one." }
```

Response `201` (shape B) — **`account_token` is only ever present in this create response**, never on subsequent reads of the same account (elsewhere it's a `MissingValue`, i.e. the key is absent from the JSON entirely, not null):
```json
{
  "data": {
    "id": 3,
    "mt5_account_number": "12345678",
    "broker_name": "Deriv",
    "account_token": "9f8a7b6c5d4e3f2a1b0c...",
    "is_active": true,
    "registered_at": "2026-07-06T12:00:00+00:00"
  }
}
```

### `POST /api/subscriber/accounts/{account}/add-slot`

`{account}` is any one of the subscriber's own `licensed_accounts.id` — used only as an ownership check, not as the thing being modified (slots aren't tied to a specific MT5 account; this increments `num_licensed_accounts` on the subscriber).

Request body (all optional): `{ "slots": 2 }` — `slots` defaults to `1`, must be integer 1–50.

Preconditions, both `422`:
- `{account}` doesn't belong to the caller → `404` `{"message": "Not found."}`
- No `paystack_authorization_code` on file yet → `{"message": "No payment method on file yet -- complete your first subscription payment before adding slots."}`

If the prorated Paystack charge fails: `402` `{"message": "The prorated charge for the additional slot(s) failed."}`

Response `200` on success (shape A):
```json
{ "message": "Added 2 slot(s).", "num_licensed_accounts": 4, "prorated_charge": 24.19 }
```

### `GET /api/subscriber/settings`

No params. Response `200` (shape B):
```json
{
  "data": {
    "risk_mode": "percentage",
    "risk_value": 1.0,
    "max_total_risk_pct": null,
    "allow_scob_addons": true,
    "allow_continuation_entries": true,
    "allow_multi_pair_positions": true
  }
}
```

### `PUT /api/subscriber/settings`

Request body (all fields optional — partial update):
```json
{
  "risk_mode": "fixed_lot",
  "risk_value": 0.5,
  "max_total_risk_pct": 5,
  "allow_scob_addons": false,
  "allow_continuation_entries": true,
  "allow_multi_pair_positions": false
}
```
Validation: `risk_mode` `in:fixed_lot,percentage`. `risk_value` numeric ≥ 0. `max_total_risk_pct` nullable numeric 0–100. Booleans for the three toggles.

Response `200`: same shape as GET, reflecting the update.

### `GET /api/subscriber/trades`

Query params: none currently (no filtering implemented). Paginated, 25/page.

Response `200` (shape C). Each item:
```json
{
  "id": 7,
  "signal_id": 42,
  "pair": "EURUSD",
  "licensed_account_id": 3,
  "ticket_id": "123456",
  "lot_size": 0.10,
  "open_price": 1.1,
  "close_price": null,
  "status": "open",
  "opened_at": "2026-07-06T12:05:00+00:00",
  "closed_at": null,
  "suggested_extended_tp": 1.12,
  "confirmed_tp": null,
  "tp_update_pending": false
}
```

### `POST /api/subscriber/trades/{tradeLog}/confirm-tp`

Request body: `{ "confirmed_tp": 1.1250 }` (required numeric).

Effect: sets `confirmed_tp` and `tp_update_pending: true` so the EA's next poll includes it under `tp_updates`.

`404` if the trade log doesn't belong to the caller. Response `200` (shape B), same item shape as the trades list.

### `GET /api/subscriber/performance`

No params. Response `200` (shape A):
```json
{
  "personal": {
    "total_signals": 34,
    "total_closed_trades": 12,
    "wins": 8,
    "losses": 4,
    "win_rate": 0.6667,
    "avg_risk_reward_ratio": 2.85,
    "signals_per_pair": { "EURUSD": 7, "GBPUSD": 5 }
  },
  "strategy_wide": {
    "total_signals": 512,
    "total_closed_trades": 301,
    "wins": 189,
    "losses": 112,
    "win_rate": 0.6279,
    "avg_risk_reward_ratio": 2.94,
    "signals_per_pair": { "EURUSD": 120, "GBPUSD": 98, "...": "..." }
  }
}
```
`personal.total_signals` counts `signal_deliveries` rows for this subscriber (i.e. signals ever made available to them); `strategy_wide.total_signals` is the raw `signals` table count. `win_rate`/`avg_risk_reward_ratio` are `null` when there are no closed trades / no RR data yet, rather than `0`.

### `GET /api/subscriber/signals/{signal}/explanation`

`{signal}` is `signals.id`. `404` unless this signal was actually delivered to the caller (checked via `signal_deliveries`).

Response `200` (shape A):
```json
{
  "signal_id": 42,
  "pair": "EURUSD",
  "direction": "buy",
  "entry_type": "QMR",
  "reasoning": { "...": "full reasoning_metadata object" }
}
```

### `GET /api/subscriber/notifications`

Paginated, 25/page, newest first. Response `200` (shape C), items:
```json
{
  "id": 15,
  "type": "trial_ending_soon",
  "title": "Your trial is ending soon",
  "body": "Your trial ends on Jul 20, 2026. Subscribe to keep receiving signals without interruption.",
  "read_at": null,
  "created_at": "2026-07-17T09:00:00+00:00"
}
```

### `POST /api/subscriber/notifications/{notification}/read`

No body. `404` if the notification isn't the caller's. Response `200` (shape B), same item shape as above with `read_at` now set.

### `GET /api/subscriber/support-tickets`

Paginated, 25/page. Response `200` (shape C), items:
```json
{
  "id": 4,
  "subject": "EA not placing trades",
  "status": "open",
  "messages": [],
  "created_at": "2026-07-06T10:00:00+00:00"
}
```
Note: `messages` is `[]` on the **list** endpoint (relation not eager-loaded there) — only populated on show/store/reply below.

### `POST /api/subscriber/support-tickets`

Request body:
```json
{ "subject": "EA not placing trades", "message": "It's been idle for an hour." }
```
Both required strings. Creates the ticket (`status: "open"`) plus its first message (`sender_type: "subscriber"`).

Response `201` (shape B):
```json
{
  "data": {
    "id": 4,
    "subject": "EA not placing trades",
    "status": "open",
    "messages": [
      { "id": 9, "sender_type": "subscriber", "message": "It's been idle for an hour.", "created_at": "2026-07-06T10:00:00+00:00" }
    ],
    "created_at": "2026-07-06T10:00:00+00:00"
  }
}
```

### `GET /api/subscriber/support-tickets/{supportTicket}`

`404` if not the caller's. Response `200` (shape B), same shape as store's response, with all messages loaded.

### `POST /api/subscriber/support-tickets/{supportTicket}/messages`

Request body: `{ "message": "..." }` (required string). `404` if not the caller's.

Response `201` (shape B), ticket with the new message appended to `messages`.

---

## 9. Admin API

Base: `/api/admin`. `POST /login` is unauthenticated (rate limit `auth`); everything else requires a Sanctum admin token (rate limit `admin-api`). Every mutating request here is recorded in `admin_audit_logs` automatically (model observer — no per-endpoint documentation of this needed, it's universal).

### `POST /api/admin/login`

Request body: `{ "email": "...", "password": "..." }`.

`422` on bad credentials (same shape as subscriber login). Response `200` (shape A — plain array, not a Resource):
```json
{ "admin": { "id": 1, "name": "Admin", "email": "admin@example.com" }, "token": "1|abcdef..." }
```

### `POST /api/admin/logout`

No body. Response `200`: `{ "message": "Logged out." }`

### Pairs — `/api/admin/pairs` (full REST resource)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/admin/pairs` | All pairs, ordered by symbol. **Not paginated** (`{"data": [...]}`, no meta/links) |
| POST | `/api/admin/pairs` | Create |
| GET | `/api/admin/pairs/{pair}` | Show |
| PUT/PATCH | `/api/admin/pairs/{pair}` | Update |
| DELETE | `/api/admin/pairs/{pair}` | Delete |

Create/update request body (create requires `symbol`+`broker_source`; update fields all optional):
```json
{
  "symbol": "EURUSD",
  "broker_source": "forex_com",
  "entry_model_preference": "QMR",
  "is_active": true,
  "poi_tolerance_pct_override": null,
  "sl_buffer_pct_override": null,
  "zone_width_atr_multiplier_override": null,
  "poi_lookback_candles_override": null,
  "scob_stacking_risk_cap_pct_override": null,
  "enabled_daily_pois_override": null,
  "enabled_4h_pois_override": ["sbr", "inverse_ocl"]
}
```
`broker_source` in `deriv,forex_com`. `entry_model_preference` in `QMR,SBR_RBS`. `enabled_daily_pois_override` / `enabled_4h_pois_override` are nullable arrays of `poi_type` values (§4) — `null` means "use the global `default_enabled_daily_pois` / `default_enabled_4h_pois` setting," same null-means-default convention as every other `*_override` column on this table. Sent/returned as a real JSON array here (unlike the raw-string settings map in `/api/internal/config`), since these are native `json` columns. Any element outside the six valid `poi_type` values is rejected with `422`.

**Side effect on update**: if `entry_model_preference` is included in the request and actually differs from the pair's previous value, a `major_strategy_change` notification is broadcast to every subscriber (dashboard-only, not email). No other field change triggers this.

Resource shape (all pair endpoints, shape B for single / `{"data":[...]}` for index):
```json
{
  "id": 1, "symbol": "EURUSD", "broker_source": "forex_com",
  "entry_model_preference": "QMR", "is_active": true,
  "poi_tolerance_pct_override": null, "sl_buffer_pct_override": null,
  "zone_width_atr_multiplier_override": null,
  "poi_lookback_candles_override": null, "scob_stacking_risk_cap_pct_override": null,
  "enabled_daily_pois_override": null, "enabled_4h_pois_override": ["sbr", "inverse_ocl"]
}
```
`DELETE` response: `200` `{ "message": "Pair deleted." }`

### Platform settings — `/api/admin/platform-settings`

| Method | Path |
|---|---|
| GET | `/api/admin/platform-settings` — all settings, **not paginated** |
| POST | `/api/admin/platform-settings` — create/upsert |
| GET | `/api/admin/platform-settings/{key}` |
| PUT | `/api/admin/platform-settings/{key}` |
| DELETE | `/api/admin/platform-settings/{key}` |

`{key}` is the literal string key (e.g. `trial_days`), not a numeric id.

Request body (POST includes `key`; PUT takes `key` from the URL but still requires it in the body per validation — send it either way):
```json
{ "key": "trial_days", "value": "21" }
```
Both `key` and `value` are required strings — there's no typed value, everything is stored/sent as a string.

**Sensitive keys** (currently just `resend_api_key`): the submitted `value` is encrypted before storage, and is **never** returned decrypted afterward — reads always show a masked placeholder once a value exists.

**POI-list keys** (`default_enabled_daily_pois`, `default_enabled_4h_pois`): `value` must be a JSON-encoded array (as a string) containing only valid `poi_type` values (§4) — anything else is rejected with `422`. Note the array goes in JSON-encoded as the string value, same as every other setting:
```json
{ "key": "default_enabled_daily_pois", "value": "[\"ocl\",\"rbs\"]" }
```

Resource shape:
```json
{ "key": "trial_days", "value": "21", "is_sensitive": false }
```
For a sensitive key with a value already set:
```json
{ "key": "resend_api_key", "value": "••••••••", "is_sensitive": true }
```
(`value` is `null` if a sensitive key has never been set.)

`DELETE` response: `200` `{ "message": "Setting deleted." }`

### Subscribers — `/api/admin/subscribers`

| Method | Path | Notes |
|---|---|---|
| GET | `/api/admin/subscribers` | Paginated 25/page. Query param `license_status` filters (exact match) |
| GET | `/api/admin/subscribers/{subscriber}` | Show |
| POST | `/api/admin/subscribers/{subscriber}/suspend` | → `license_status: "suspended"` |
| POST | `/api/admin/subscribers/{subscriber}/reactivate` | → `license_status: "active"` |
| POST | `/api/admin/subscribers/{subscriber}/issue-license` | See below |
| POST | `/api/admin/subscribers/{subscriber}/revoke-license` | → `license_status: "cancelled"` |

`issue-license` request body (all optional):
```json
{ "subscription_ends_at": "2026-08-06T00:00:00Z", "num_licensed_accounts": 3 }
```
Defaults: `subscription_ends_at` → now + 1 month if omitted; `num_licensed_accounts` → unchanged if omitted. Always sets `license_status: "active"`.

All five action endpoints and `show` return shape B using the same `SubscriberResource` shape shown in §8's register response (minus `password`/`paystack_authorization_code`, which are always hidden). `index` returns shape C of the same item shape.

### EA versions — `/api/admin/ea-versions`

| Method | Path |
|---|---|
| GET | `/api/admin/ea-versions` — all versions, newest-released first, **not paginated** |
| POST | `/api/admin/ea-versions` — upload |

`POST` is `multipart/form-data` (file upload), not JSON:
- `version_number` (required string, max 50)
- `release_notes` (optional string)
- `file` (required file, mimes `ex4,ex5,zip`, max 10MB) — stored under `storage/app/ea-versions/`, not publicly accessible

Resource shape:
```json
{
  "id": 3, "version_number": "1.2.0",
  "file_path": "ea-versions/AbC123.ex5",
  "release_notes": "Fixed lot sizing on synthetic indices.",
  "released_at": "2026-07-06T12:00:00+00:00"
}
```

### `GET /api/admin/feed-health`

No params. Response `200` (shape A):
```json
{
  "feeds": [
    {
      "feed": "deriv",
      "last_seen_at": "2026-07-06T12:00:00+00:00",
      "is_stale": false,
      "analyzer_enabled": true,
      "distribution_enabled": true
    },
    {
      "feed": "forex_com",
      "last_seen_at": null,
      "is_stale": true,
      "analyzer_enabled": true,
      "distribution_enabled": true
    }
  ]
}
```
`is_stale` is `true` whenever no health-check has ever been recorded, or the last one is more than 10 minutes old.

### Abuse suspensions — `/api/admin/suspended-accounts`

| Method | Path |
|---|---|
| GET | `/api/admin/suspended-accounts` | Paginated 25/page, `is_active = false` accounts only, newest-`last_seen_at`-first |
| POST | `/api/admin/suspended-accounts/{licensedAccount}/reinstate` | Sets `is_active: true` |

Both use the `LicensedAccountResource` shape (note: `account_token` will **not** appear here — it's only ever included on the subscriber's original create response).

### `GET /api/admin/audit-logs`

Query params (all optional, all `when filled`): `target_type` (exact match, e.g. `Pair`), `admin_user_id` (int), `action` (exact match, e.g. `pair.updated`), `from` / `to` (dates, inclusive bounds on `created_at`). Paginated, 50/page.

Item shape:
```json
{
  "id": 88,
  "admin_user_id": 1,
  "admin_name": "Admin",
  "action": "pair.updated",
  "target_type": "Pair",
  "target_id": 1,
  "changes": { "before": { "entry_model_preference": "QMR" }, "after": { "entry_model_preference": "SBR_RBS" } },
  "created_at": "2026-07-06T12:00:00+00:00"
}
```
`action` is always `{snake_case_model_name}.{created|updated|deleted}` (e.g. `pair.updated`, `platform_setting.updated`, `subscriber.updated`, `licensed_account.updated`, `announcement.created`, `support_ticket.updated`, `support_ticket_message.created`).

### `GET /api/admin/signals`

Paginated, 25/page. **Uses a hand-rolled envelope, not the standard shape C** — no `links` key, and `meta` only has three fields:
```json
{
  "data": [
    {
      "id": 42, "pair": "EURUSD", "direction": "buy", "entry_type": "QMR",
      "expiry_time": "2026-07-06T16:00:00+00:00",
      "delivered_count": 118, "filled_count": 94,
      "created_at": "2026-07-06T12:00:00+00:00"
    }
  ],
  "meta": { "current_page": 1, "last_page": 5, "total": 112 }
}
```
`delivered_count` / `filled_count` are counts of that signal's `signal_deliveries` rows (delivered-at-all vs. `execution_status: "filled"`).

### `GET /api/admin/performance`

No params. Response `200` (shape A) — same shape as `strategy_wide` in §8's subscriber performance endpoint:
```json
{
  "total_signals": 512, "total_closed_trades": 301, "wins": 189, "losses": 112,
  "win_rate": 0.6279, "avg_risk_reward_ratio": 2.94,
  "signals_per_pair": { "EURUSD": 120, "GBPUSD": 98 }
}
```

### Announcements — `/api/admin/announcements`

| Method | Path |
|---|---|
| GET | `/api/admin/announcements` | Paginated 25/page, newest first |
| POST | `/api/admin/announcements` | Compose + send immediately (synchronous audience resolution + fan-out) |

`POST` request body:
```json
{
  "title": "New EA version available",
  "body": "v1.2.0 fixes lot sizing on synthetic indices. Please update.",
  "channel": "both",
  "audience_type": "license_status",
  "audience_value": ["trial", "active"]
}
```
Validation: `title`/`body` required strings. `channel` required, `in:dashboard,email,both`. `audience_type` required, `in:all,license_status,manual_list`. `audience_value` required (as an array) when `audience_type` is `license_status` (array of status strings) or `manual_list` (array of subscriber ids) — omit/ignore it for `audience_type: "all"`.

There is no "send later" — sending happens synchronously in the request (dashboard notification rows inserted immediately; emails queued per-recipient).

Response `201` (shape B):
```json
{
  "data": {
    "id": 5, "title": "New EA version available", "body": "...",
    "channel": "both", "audience_type": "license_status", "audience_value": ["trial", "active"],
    "sent_at": "2026-07-06T12:00:00+00:00", "created_at": "2026-07-06T12:00:00+00:00"
  }
}
```

### Support tickets (admin) — `/api/admin/support-tickets`

| Method | Path | Notes |
|---|---|---|
| GET | `/api/admin/support-tickets` | Paginated 25/page. Query param `status` filters |
| GET | `/api/admin/support-tickets/{supportTicket}` | Full detail incl. messages |
| PUT | `/api/admin/support-tickets/{supportTicket}` | Change status |
| POST | `/api/admin/support-tickets/{supportTicket}/messages` | Reply |

`PUT` body: `{ "status": "resolved" }` — required, `in:open,in_progress,resolved`.

`POST .../messages` body: `{ "message": "..." }` — required string. Creates a `sender_type: "admin"` message and queues an email to the subscriber (`SendSubscriberMail`).

All four use the `SupportTicketResource` shape from §8 (note: `index` does **not** eager-load `messages`, same as the subscriber-facing list).

---

## 10. Things intentionally not covered here

- The exact retry/backoff behavior of queued jobs (`ChargeRecurringSubscriptions`, `SignalDistribution`, mail jobs) — this is operational, not part of the request/response contract.
- Scheduled command output — these aren't HTTP endpoints (`signals:expire-stale`, `analyzer:check-feed-health`, `subscribers:expire-and-notify`, `subscribers:charge-renewals`); see `routes/console.php` / README.
