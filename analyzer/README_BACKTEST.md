# Backtester — usage guide

This runs the exact same strategy code the live analyzer uses
(`derive_pair_state`, POI detection, the Daily→4H→1H cascade, QMR/SCOB
logic) against historical price data instead of a live MT5 feed, and
simulates trade outcomes instead of sending real signals to the backend.

**Status: unverified end-to-end.** Everything under `src/analyzer/backtest/`
is unit-tested and passing without a live terminal. The parts that talk
to a real MT5 terminal and the real backend (historical data fetch, and
this CLI's own config/history wiring) have not been exercised against
either — test on your machine before trusting the numbers for anything
important.

## Before you run anything

You need the same environment variables as the live analyzer, plus two
more for the historical pull:

```
ANALYZER_BACKEND_URL=https://your-backend.example.com/api
ANALYZER_API_TOKEN=...
DERIV_TERMINAL_PATH=C:\Path\To\Deriv\Terminal\terminal64.exe
FOREX_TERMINAL_PATH=C:\Path\To\Forex\Terminal\terminal64.exe
```

Put these in a `.env` file in this directory (same as the live analyzer)
— it's loaded automatically.

Both MT5 terminals need to be installed and logged in on this machine,
same as for live trading (see the main analyzer's deployment notes) —
the backtester connects to them one at a time (Deriv first, then
forex.com), pulling Daily/4H/1H history and running each pair's
simulation while that connection is open, before disconnecting.

Install the extra dependencies this needs beyond the live analyzer:

```
pip install pandas matplotlib
```

## Running a normal backtest

```
python run_backtest.py --pairs all
```

This fetches (or loads from cache) 3 years of history for every active
pair, runs the full backtest, and writes:

- `backtest_reports/report.html` — one section per pair plus an
  aggregate section, each with a metrics table and an equity curve
  chart (cumulative R, with a secondary hypothetical-dollar-account
  overlay)
- `backtest_reports/{PAIR}_trades.csv` — the full trade log per pair,
  including unfilled and risk-cap-excluded entries, for manual review
  in a spreadsheet

To run just one or two pairs instead of everything:

```
python run_backtest.py --pairs EURUSD,GBPUSD
```

Daily/4H/1H history (~3 years, a few thousand bars each) is pulled
upfront per pair, same as always. 5-minute (M5) candles are **not**
pulled upfront — pulling the full multi-year M5 range in one MT5 call
hits a history-depth/IPC limit that the coarser timeframes never
approach (M5 is ~300k bars over 3 years vs. a few thousand for D1/H4/H1).
Instead, M5 is fetched lazily, in small windows, only for the periods a
signal is actually active — which is also all the strategy ever needs it
for (pending-fill, in-drawdown SCOB scanning, walking to SL/TP). Each
window is cached by date range, so re-running the same pair/period again
won't re-hit MT5 for it.

The first run for any pair will still be the slowest (Daily/4H/1H pulled
fresh, plus on-demand M5 fetches as signals are found during the walk).
Subsequent runs reuse the local cache (`backtest_cache/` by default,
including per-range M5 coverage) and are fast. Force a fresh pull with:

```
python run_backtest.py --pairs all --refresh-cache
```

### Reading the report

- **Win rate / avg R / total R / max drawdown** — the headline numbers,
  in R-multiples (not currency), per pair and in aggregate.
- **By entry type** — QMR vs. SBR/RBS vs. SCOB add-ons broken out
  separately, so you can see which entry models are actually carrying
  performance for a given pair.
- **"Low sample size" warning** — shown whenever a pair has fewer than
  20 resolved trades. Treat those numbers as indicative only; don't set
  a per-pair override off 3–5 trades.
- **Equity curve chart** — the blue line is cumulative R (the number
  that matters); the dashed green line is a purely illustrative
  "$10,000 account risking 1%/trade" overlay (a fixed dollar-per-R
  multiply-through, not a real compounding account simulation).

## Running a parameter sweep

This is how the five still-pending tunables get finalized — not by
eyeballing one run, but by comparing a grid of values **per pair**:

```
python run_backtest.py --sweep poi_tolerance_pct --sweep-values 0.05,0.1,0.15
```

Valid values for `--sweep`: `poi_tolerance_pct`, `zone_width_atr_multiplier`,
`poi_lookback_candles`, `scob_stacking_risk_cap_pct`, `sl_buffer_pct`.

Watch the units on `scob_stacking_risk_cap_pct`: it's a whole-number
percentage, same convention as the admin panel/API (`3` means 3%, not
0.03) — unlike `--risk-pct` (see "Other flags" below), which is a
fraction. Sweep it with values like `--sweep-values 2,3,5`, not
`0.02,0.03,0.05`.

The report will have one section per `{pair} [{parameter}={value}]`
combination — e.g. `EURUSD [poi_tolerance_pct=0.05]`,
`EURUSD [poi_tolerance_pct=0.1]`, `EURUSD [poi_tolerance_pct=0.15]`,
then the same three for the next pair, and so on — so you can compare a
pair's win rate/RR/drawdown across the grid directly, and see whether
different pairs actually want different values (that's the signal for
"this pair needs a per-pair override" vs. "the global default is fine").

Combine with `--pairs` to sweep just one pair while you're narrowing
things down:

```
python run_backtest.py --sweep zone_width_atr_multiplier --sweep-values 1.0,1.5,2.0 --pairs XAUUSD
```

## Comparing QMR vs. SBR/RBS preference

```
python run_backtest.py --entry-preference-comparison --pairs XAUUSD
```

Forces both `QMR` and `SBR_RBS` for the given pair(s), overriding
whatever `entry_model_preference` is currently set in the admin panel,
and reports both side by side — the data-driven basis for actually
setting that preference per pair, instead of pure observation.

## Other flags

```
--years 2                 # pull 2 years of history instead of the default 3
--risk-pct 0.02            # hypothetical per-trade risk %, default 1%
--starting-balance 25000   # for the currency-overlay chart, default $10,000
--spread 0.0002             # fixed spread in price units (not pips/points),
--slippage 0.0001           # applied to every pair in this run
--cache-dir path/to/cache  # default: ./backtest_cache
--output-dir path/to/out   # default: ./backtest_reports
```

`--spread`/`--slippage` are a single global value for the whole run
right now — if you want different defaults per pair type (forex majors
vs. exotics vs. synthetics), run the CLI multiple times with different
values and merge the reports manually, or edit `run_backtest.py`'s
`spread_models` dict directly for a one-off.

## If something looks wrong

- **A pair is missing from the report entirely**: check the console
  output for a "No historical data available for: ..." warning — either
  the MT5 fetch failed for that symbol (check the symbol name matches
  exactly what's in your MT5 Market Watch) or the terminal connection
  itself failed.
- **Suspiciously few trades for a pair over 3 years**: check whether
  `enabled_daily_pois`/`enabled_4h_pois` are heavily restricted for that
  pair in the admin panel — the backtester automatically inherits
  whatever's configured there, so an overly narrow POI-type allowlist
  will show up here as "barely any signals," not as an error.
- **A bug in the strategy logic itself** (not just a parameter needing
  tuning) should be fixed in `src/analyzer/strategy/`, never patched
  around in `src/analyzer/backtest/` — the backtester is a consumer of
  that logic, not a second copy of it.
