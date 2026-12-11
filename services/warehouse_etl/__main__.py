"""Nightly warehouse load.

    python -m warehouse_etl                 # scheduler: at ETL_RUN_HOUR on the demo clock, load through today - lag
    python -m warehouse_etl --once          # load now (through today - lag)
    python -m warehouse_etl --through 2026-06-08
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import date

from claims_core import clock
from claims_core.config import get_settings
from claims_core.logging import configure, log

from . import pipeline

logger = logging.getLogger("warehouse-etl")


def tick() -> bool:
    """Run tonight's load if it is due and not yet published. Returns True when a load ran."""
    pipeline.republish_pending()
    if clock.now().hour < get_settings().etl_run_hour:
        return False
    through = pipeline.source_through()
    if pipeline.is_published(through):
        return False
    pipeline.run(through)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(prog="warehouse_etl")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--through", type=date.fromisoformat)
    args = parser.parse_args()
    configure("warehouse-etl")

    if args.once or args.through:
        result = pipeline.run(args.through or pipeline.source_through())
        print(json.dumps(result, default=str))
        return

    pipeline.ensure_schema()
    log(logger, "warehouse scheduler started", run_hour=get_settings().etl_run_hour, lag_days=get_settings().etl_lag_days)
    while True:
        try:
            tick()
        except Exception as exc:
            log(logger, "warehouse load failed", error=type(exc).__name__, detail=str(exc)[:300])
        time.sleep(get_settings().etl_poll_seconds)


if __name__ == "__main__":
    main()
