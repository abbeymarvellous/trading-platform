# SignalCopier EA

MQL5 Expert Advisor: a pure execution/risk-sizing layer for subscriber MT5
accounts. It has no trading strategy of its own -- it polls the Laravel
backend (`/api/ea/*`) for signals produced by the separate Python analyzer,
places/manages orders per the subscriber's own settings, and reports status
back. One instance runs per subscriber account, attached to any single chart.

## File layout

```
SignalCopier.mq5                    Main EA: OnInit/OnDeinit/OnTimer, the poll loop
Include/SignalCopier/
  Config.mqh       EA_VERSION, lifecycle-state constants, symbol suffix/prefix list
  Json.mqh          Hand-rolled JSON parser (tree) + flat-object writer (MQL5 has no built-in JSON)
  Http.mqh          WebRequest GET/POST wrapper
  State.mqh         Local SQLite-backed trade ledger (crash-safe signal/trade tracking)
  SymbolMap.mqh     Canonical pair -> broker symbol resolution
  LotSizing.mqh     Fixed-lot/percentage sizing, total-risk-cap enforcement, volume rounding
  Backend.mqh       Typed wrappers for each /api/ea/* endpoint
  Panel.mqh         On-chart status panel
```

## Setup (one-time per MT5 install)

1. **Copy files into the terminal's MQL5 data folder** (File > Open Data
   Folder in MT5):
   - `SignalCopier.mq5` -> `MQL5/Experts/`
   - `Include/SignalCopier/` (the whole folder) -> `MQL5/Include/SignalCopier/`

2. **Allow WebRequest for the backend domain.** This is a manual, one-time
   step per terminal install -- the EA cannot do this for itself:
   Tools menu > Options > Expert Advisors tab > check "Allow WebRequest for
   listed URL" > add your backend's base domain (e.g.
   `https://yourdomain.com`). If this isn't done, every poll will fail with
   a "URL not in MT5 allowed list" warning on the panel and in the Experts log.

3. **Compile in MetaEditor.** Open `SignalCopier.mq5` in MetaEditor (F4 from
   the terminal, or open the file directly) and press F7 to compile.
   Compilation and any Strategy Tester runs must happen in MetaEditor/the
   terminal -- they can't be done from this coding session.

4. **Attach to any chart** (the symbol doesn't matter -- the EA trades all
   pairs internally via `CTrade`, not by chart symbol) and set the inputs:

   | Input | Description |
   |---|---|
   | `LicenseKey` | The subscriber's license key, pasted from their dashboard |
   | `AccountToken` | The token for this specific registered MT5 account |
   | `BackendBaseUrl` | e.g. `https://yourdomain.com/api/ea` |
   | `PollIntervalSeconds` | 15-30s agreed range; defaults to 20 |
   | `SoftwareName` | Set once the brand name is final -- stamped as the comment on every order this EA places (truncated to 31 chars, the common MT5 comment limit) |

5. Make sure **AutoTrading** is enabled in the terminal toolbar.

## Local state database

Each account gets its own SQLite file: `MQL5/Files/SignalCopier_<login>.sqlite`
(created automatically on first run). This is not just a cache -- **the
backend hands out each signal exactly once** (`delivered_at` is stamped the
instant `pending-signals` returns it; there is no redelivery), so this local
ledger is the only record of "received but not yet placed/acknowledged" work
and is what makes the EA safe to restart or recover from a crash mid-flight.
It also doubles as the authoritative "positions this EA placed" list (by
exact ticket) used for the risk-cap sum and the panel's position count.

## Known backend-contract gaps (flagging, not silently working around)

- **Crypto-style symbol collisions.** Symbol mapping matches a broker symbol
  to the canonical pair by stripping a known, finite list of suffix/prefix
  noise (see `Config.mqh`) -- it does not fuzzy-match. A broker offering both
  e.g. `BTCUSD` and `BTCUSDT` will resolve `BTCUSD` correctly and leave
  `BTCUSDT` alone (it's not in the suffix list), but genuinely unusual
  broker naming schemes outside the known list will show up as "unmapped
  symbol" on the panel rather than silently guessing.
- **Rate limit.** `/api/ea/*` is throttled to 12 requests/minute per the
  backend's `RateLimiter`. At the default 20s poll interval that's 3
  `pending-signals` calls/minute, leaving headroom for acknowledges/status
  reports/tp-confirms, but a burst of many simultaneous signals could still
  hit it -- failed calls are logged and naturally retried next tick.

## Failure acknowledgement and manual-close reporting

Both now report precisely rather than approximating:

- **Failed placements** (all 3 `OrderSend` retries exhausted) call
  `/signals/{signal}/acknowledge` with `status="failed"` and
  `ticket_id`/`lot_size`/`open_price`/`suggested_extended_tp` all `null`
  (the backend's `AcknowledgeSignalRequest` only requires those fields when
  `status` isn't `"failed"`). The backend still creates a `trade_log` row
  (`status=failed`) for admin visibility, and the EA stores the returned
  `trade_log_id` locally like any other acknowledgement. If this call itself
  fails, it retries on later ticks the same way a normal acknowledgement does.
- **Position closes** are classified from the closing deal's `DEAL_REASON`
  rather than a nearest-price guess: `DEAL_REASON_SL` -> `closed_sl`,
  `DEAL_REASON_TP` -> `closed_tp`, and everything else (`DEAL_REASON_CLIENT`/
  `MOBILE`/`WEB`/`EXPERT`, `DEAL_REASON_SO`, `ROLLOVER`, `VMARGIN`, `SPLIT`,
  `CORPORATE_ACTION`) -> `closed_manually`, reported via the backend's
  `closed_manually` status. Since this EA never modifies or closes a trade
  itself, any non-SL/TP reason reliably means something else did (the
  subscriber by hand, a stop-out, or a broker-side action) -- there's no
  ambiguity to guess around. Both `DEAL_ENTRY_OUT` (normal close) and
  `DEAL_ENTRY_OUT_BY` (hedge-mode "close by" an opposite position) are
  treated as closing deals.

## What this EA deliberately does not do

No trade management (trailing stops, break-even, partial closes) and no
strategy/entry logic of its own -- it places exactly what the signal says
and otherwise leaves the trade alone, per the "set and forget" design.
