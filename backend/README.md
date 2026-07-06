# Trading Platform — Backend (Phase 1)

Laravel API backend for a subscription-based automated trading signal platform. This phase covers: schema, licensing/billing, signal distribution, admin controls, and the APIs consumed by the Python analyzer (Phase 2) and MQL5 EA (Phase 3). There is no UI in this phase — admin functionality is API-only, to be given a UI in Phase 4.

## Stack

Laravel 13, MySQL, Redis (queues + cache), Sanctum (token auth, two guards: `subscriber` and `admin`), Paystack (billing, via stored `authorization_code` + scheduled `charge_authorization` calls — not Paystack Plans), Resend (all outbound email), MaxMind GeoLite2 (local IP→country lookups for abuse detection).

## Local setup

```bash
composer install
cp .env.example .env
php artisan key:generate
php artisan migrate
php artisan db:seed
```

The committed `.env.example` points at MySQL + Redis (the intended production setup). For a zero-dependency local loop, a working sqlite + `database`-driver `.env` is easiest — that's what this repo's own `.env` uses; `phpunit.xml` already forces sqlite/sync/array for the test suite regardless of `.env`.

`db:seed` runs three seeders: `PlatformSettingsSeeder` (trial length, price per slot, distribution-pause defaults, etc.), `PairsSeeder` (starting instrument list — see caveat below), and `AdminUserSeeder` (creates `admin@example.com` / `password` if no admin exists yet — change this before production).

Run tests: `php artisan test`. Run the queue worker for real (not `sync`) processing: `php artisan queue:work`.

## Manual setup steps (outside this codebase)

These are one-time, human steps — the backend is built assuming they've been done, but can't do them itself:

1. **Resend** — sign up, verify a sending domain (DNS records at your registrar), generate an API key. **Do not put the key in `.env`.** It's admin-panel-editable and stored encrypted in `platform_settings` (`POST/PUT /api/admin/platform-settings`) — see "Dynamic Resend key" below. `MAIL_FROM_ADDRESS` in `.env` should still be an address on your verified domain.
2. **Paystack** — get your secret/public keys into `.env` (`PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY`) and configure your webhook URL (`/api/webhooks/paystack`) in the Paystack dashboard.
3. **MaxMind GeoLite2** — create a free MaxMind account, generate a license key, and download `GeoLite2-Country.mmdb` into `storage/app/geoip/GeoLite2-Country.mmdb` (path configurable via `GEOIP_DATABASE_PATH`). Without this file, abuse-detection lookups are skipped (fail-open) rather than blocking EA requests — the app runs fine without it, just without that protection.
4. **MT5 symbol names** — `PairsSeeder`'s `symbol` values (e.g. `NAS100`, `Volatility 75 Index`) are a **reasonable starting guess, not verified**. Broker symbol naming varies (an index might be `NAS100`, `US100`, or `USTEC`; Deriv's volatility index naming can vary by platform/account type). Before running the seeder for real, open each MT5 terminal's Market Watch, search for each instrument, and copy the exact symbol string shown there — the analyzer (Phase 2) connects using these exact strings, and a mismatch means that pair silently fails to fetch candle data.

## Dynamic Resend key (non-standard pattern, worth reading before touching mail)

Laravel normally reads mailer config once at boot from `.env`. Since the Resend key must be admin-panel-editable instead, `App\Services\ResendKeyConfigurator::sync()` decrypts the current `platform_settings.resend_api_key` and re-applies it via `config(['services.resend.key' => ...])`, busting `MailManager`'s cached mailer so the new key takes effect immediately. It's called from two places:

- `AppServiceProvider::boot()` — covers normal web requests and a freshly started queue worker.
- The top of every queued job that sends mail (`SendSubscriberMail`, `SendAbuseSuspensionAdminAlert`, `SendFeedDownAlert`, `SendStageEventAlert`) — covers a long-running `queue:work` process picking up a key an admin changed after the worker booted, since `boot()` only runs once per process.

## Architecture notes worth knowing

- **Two independent Sanctum guards** (`subscriber`, `admin`). Sanctum resolves a token to its owner regardless of which guard name is used to ask, so `EnsureUserIsSubscriber` / `EnsureUserIsAdmin` middleware additionally reject a token that resolves to the wrong model type.
- **EA auth is not Sanctum** — `AuthenticateEaRequest` middleware validates `(license_key, account_token)` from the request body/query, since the EA is a thin MT5 client, not a browser/API-token consumer. This middleware is also the single choke point for the rolling-window abuse-detection check.
- **`signal_deliveries` has a `licensed_account_id` column** in addition to `subscriber_id` (not in the original spec's column list, added for correctness) — a subscriber can run one license across several MT5 accounts polling independently, so delivery/execution status is tracked per account, not per subscriber.
- **Signal fan-out vs. delivery filtering are deliberately split.** `SignalDistributionService` pre-creates an undelivered `signal_deliveries` row for every currently-eligible licensed account when a signal is created. The per-subscriber toggles (`allow_scob_addons`, `allow_continuation_entries`, `allow_multi_pair_positions`) and the admin distribution-pause flags are evaluated fresh on every `GET /api/ea/pending-signals` poll instead (`PendingSignalsResolver`), since those can change after fan-out and `allow_multi_pair_positions` depends on which trades are open *right now*. A filtered-out row just stays undelivered until conditions allow it, or it expires normally.
- **Admin audit logging is a model observer** (`AuditLogObserver`), attached to every admin-writable model in `AppServiceProvider::boot()`, not per-controller code. It only logs when the request is authenticated on the `admin` guard, which is also what stops it from mislogging changes made by subscribers or by automated jobs/webhooks.
- **Abuse detection** (`GeoAbuseDetectionService`) suspends a `licensed_account` when a poll's resolved country differs from its own recent history within a configurable rolling window (`platform_settings.abuse_detection_window_hours`, not in the original spec, defaults to 24h) — a deliberately narrower signal than "any IP change," to avoid false-positiving on ordinary IP churn within the same country.
- **Proration** (`ProrationService`) assumes the current billing cycle runs from `subscription_ends_at - 1 month` to `subscription_ends_at`, since no separate cycle-start column is tracked — documented assumption, not given explicitly in the spec.
- **Paystack Plans/Subscriptions are intentionally not used** — they only support a fixed recurring amount, which doesn't fit a seat-based model where the charge changes as a subscriber adds account slots. `App\Console\Commands\ChargeRecurringSubscriptions` re-charges the stored `authorization_code` for whatever the subscriber's current total happens to be at renewal time.
- **`resources/views/emails/generic.blade.php` + `App\Mail\GenericMail`** is the one Mailable used for every transactional email in this phase (admin alerts, subscriber notices) — the content differs but the delivery mechanism doesn't, so this avoids a near-identical class per email type.

## Scheduled jobs

Wired in `routes/console.php`: `signals:expire-stale` (every minute), `analyzer:check-feed-health` (every 5 minutes), `subscribers:expire-and-notify` (daily), `subscribers:charge-renewals` (daily at 01:00). Run `php artisan schedule:work` in development, or a real cron entry (`* * * * * php artisan schedule:run`) in production.
