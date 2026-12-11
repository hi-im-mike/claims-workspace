"""Live event stream for the infrastructure map. Envelope metadata and references only."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from claims_core.db import engine, fetch_all
from claims_core.outbox import events_after

router = APIRouter(prefix="/api/events", tags=["events"])


def _load(after: int) -> list[dict]:
    with engine().connect() as conn:
        return events_after(conn, after)


def _latest_id() -> int:
    with engine().connect() as conn:
        rows = fetch_all(conn, "select coalesce(max(id), 0) as id from outbox")
        return rows[0]["id"]


@router.get("/recent")
def recent(limit: int = 50, subject: str | None = None) -> list[dict]:
    with engine().connect() as conn:
        rows = fetch_all(
            conn,
            """select id, envelope, published_at from outbox
               where (cast(:subject as text) is null or subject_ref = :subject)
               order by id desc limit :limit""",
            limit=limit, subject=subject,
        )
    return [{"id": r["id"], **r["envelope"], "published": r["published_at"] is not None} for r in rows]


@router.get("/stream")
async def stream(request: Request, after: int | None = None, last_event_id: str | None = Header(None)):
    cursor = int(last_event_id) if last_event_id else after if after is not None else await run_in_threadpool(_latest_id)

    async def gen():
        nonlocal cursor
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            rows = await run_in_threadpool(_load, cursor)
            for row in rows:
                cursor = row["id"]
                yield f"id: {row['id']}\nevent: {row['envelope']['event_type']}\ndata: {json.dumps(row['envelope'])}\n\n"
            if not rows:
                yield ": keepalive\n\n"
                await asyncio.sleep(1.0)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
