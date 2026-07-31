"""Entrypoint: forex.com-linked analyzer process.

UNVERIFIED end-to-end (see scheduler.py's module docstring) -- this just
wires the tested pieces together with env-var configuration and starts
the main loop. Run this as its own OS process, never in the same process
as main_deriv.py -- the MetaTrader5 package holds one connection per
process, per the deployment topology in the original brief. Each process
also gets its OWN ledger file (see FOREX_LEDGER_PATH below) -- this one
never shares its SQLite file with main_deriv.py's.

Required environment variables (a .env file in the working directory is
loaded automatically via python-dotenv):
  ANALYZER_BACKEND_URL              e.g. https://your-backend.example.com/api
  ANALYZER_API_TOKEN                the shared /api/internal/* bearer token
  FOREX_TERMINAL_PATH               full path to this machine's forex.com-
                                    linked terminal64.exe

Optional:
  FOREX_LEDGER_PATH                 default: ledger_forex.sqlite3
  CYCLE_INTERVAL_SECONDS            default: 60
  CONFIG_REFRESH_INTERVAL_SECONDS   default: 300
"""
from __future__ import annotations

import logging
import os
import sys

from dotenv import load_dotenv

from analyzer.backend_client import BackendClient
from analyzer.data.mt5_client import Mt5Client
from analyzer.scheduler import run_forever
from analyzer.strategy.ledger import Ledger


def main() -> None:
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [forex] %(name)s: %(message)s",
    )

    backend_url = os.environ["ANALYZER_BACKEND_URL"]
    api_token = os.environ["ANALYZER_API_TOKEN"]
    terminal_path = os.environ["FOREX_TERMINAL_PATH"]
    ledger_path = os.environ.get("FOREX_LEDGER_PATH", "ledger_forex.sqlite3")
    cycle_interval = float(os.environ.get("CYCLE_INTERVAL_SECONDS", "60"))
    config_refresh_interval = float(os.environ.get("CONFIG_REFRESH_INTERVAL_SECONDS", "300"))

    backend = BackendClient(base_url=backend_url, api_token=api_token)
    mt5_client = Mt5Client(terminal_path=terminal_path)
    ledger = Ledger(ledger_path)

    run_forever(
        backend=backend,
        mt5_client=mt5_client,
        ledger=ledger,
        broker_source="forex_com",
        cycle_interval_seconds=cycle_interval,
        config_refresh_interval_seconds=config_refresh_interval,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyError as exc:
        print(f"Missing required environment variable: {exc}", file=sys.stderr)
        sys.exit(1)
