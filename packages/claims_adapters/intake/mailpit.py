"""Mailpit: the offline default. Reads the local catch-all mailbox over Mailpit's REST API.

Mailpit has no IMAP server, so this adapter reads `/api/v1/messages` and each message's raw MIME
(`/api/v1/message/{id}/raw`) and parses it exactly like the IMAP, Gmail and Graph paths do. Messages
are never modified or deleted. The cursor is the newest `Created` timestamp seen plus the IDs that
share it, so ties at the boundary are neither skipped nor re-read.
"""
from __future__ import annotations

import json

import httpx

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore, parse_mime, parse_time

PAGE = 50


class MailpitSource(IntakeSourcePort):
    name = "mailpit"

    def __init__(self, base_url: str, store: AttachmentStore, *, client: httpx.Client | None = None,
                 max_items: int = 200):
        self.base_url = base_url.rstrip("/")
        self.store = store
        self.client = client or httpx.Client(timeout=10)
        self.max_items = max_items

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        state = json.loads(cursor) if cursor else {"created": None, "ids": []}
        since = parse_time(state["created"]) if state["created"] else None
        seen = set(state["ids"])
        unseen: list[dict] = []
        start, done = 0, False
        while not done:
            page = self.client.get(f"{self.base_url}/api/v1/messages",
                                   params={"start": start, "limit": PAGE}).raise_for_status().json()
            rows = page.get("messages") or []
            for row in rows:
                created = parse_time(row["Created"])
                if since and (created < since or (created == since and row["ID"] in seen)):
                    done = True
                    break
                unseen.append(row)
            done = done or len(rows) < PAGE
            start += PAGE
        batch = sorted(unseen, key=lambda r: parse_time(r["Created"]))[: self.max_items]
        if not batch:
            return [], cursor
        items = []
        for row in batch:
            raw = self.client.get(f"{self.base_url}/api/v1/message/{row['ID']}/raw").raise_for_status().content
            items.append(parse_mime(self.name, row["ID"], raw, self.store, received_at=parse_time(row["Created"])))
        newest = parse_time(batch[-1]["Created"])
        boundary = {r["ID"] for r in batch if parse_time(r["Created"]) == newest}
        if since == newest:
            boundary |= seen
        return items, json.dumps({"created": newest.isoformat(), "ids": sorted(boundary)})
