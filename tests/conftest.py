import os
import shutil
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("LEGACY_SEED_DIR", str(ROOT / "data" / "legacy-seed"))
os.environ.setdefault("PRODUCT_LINES_DIR", str(ROOT / "product-lines"))
_legacy_tmp = tempfile.mkdtemp(prefix="legacy-test-")
os.environ["LEGACY_DATA_DIR"] = _legacy_tmp


def _db_available() -> bool:
    try:
        from sqlalchemy import text

        from claims_core.db import engine

        with engine().connect() as conn:
            conn.execute(text("select 1 from outbox limit 1"))
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def db():
    if not _db_available():
        pytest.skip("workbench database not available (run inside the compose stack)")
    from claims_core.db import engine
    return engine()


@pytest.fixture()
def legacy_app():
    from legacy_sim import app as legacy_module

    legacy_module.store.reset()
    legacy_module.state["faults"].clear()
    yield legacy_module
    legacy_module.state["faults"].clear()


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_legacy_tmp, ignore_errors=True)
