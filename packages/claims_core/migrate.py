"""Apply migrations and seed the demo clock. Used by the one-shot `migrate` compose service."""
from __future__ import annotations

import os
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from .config import get_settings
from .db import engine


def wait_for_db(attempts: int = 60) -> None:
    for _ in range(attempts):
        try:
            with engine().connect() as conn:
                conn.execute(text("select 1"))
            return
        except Exception:
            time.sleep(1)
    raise RuntimeError("database unreachable")


def main() -> None:
    wait_for_db()
    root = Path(os.environ.get("APP_ROOT", Path.cwd()))
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    # "heads": milestone branches each add a revision on top of 0002; a merge revision joins them.
    command.upgrade(cfg, "heads")
    with engine().begin() as conn:
        conn.execute(text("insert into demo_clock (id, as_of) values (1, :d) on conflict do nothing"),
                     {"d": get_settings().demo_as_of})
    print("migrations applied")


if __name__ == "__main__":
    main()
