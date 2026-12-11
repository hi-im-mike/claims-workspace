from __future__ import annotations

import httpx
from fastapi import APIRouter

from claims_adapters import factory
from claims_core import clock
from claims_core.config import get_settings
from claims_core.db import engine, fetch_all

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    with engine().connect() as conn:
        fetch_all(conn, "select 1")
    return {"status": "ok"}


@router.get("/api/system")
def system() -> dict:
    s = get_settings()
    status: dict[str, object] = {"as_of": clock.today().isoformat(), "ai_mode": factory.ai_mode(),
                                 "identity_provider": s.identity_provider, "intake_sources": s.enabled_intake_sources,
                                 "legacy_adapter": s.legacy_adapter}
    for name, url in (("legacy", f"{s.legacy_base_url}/health"), ("rules", f"{s.rules_base_url}/healthz")):
        try:
            status[name] = httpx.get(url, timeout=2).status_code == 200
        except httpx.HTTPError:
            status[name] = False
    with engine().connect() as conn:
        status["queue"] = fetch_all(conn, """
            select (select count(*) from outbox where published_at is null) as unpublished,
                   (select count(*) from documents where status <> 'indexed') as pending_documents,
                   (select count(*) from writeback_operations where status = 'unconfirmed') as unconfirmed_writes
        """)[0]
    return status
