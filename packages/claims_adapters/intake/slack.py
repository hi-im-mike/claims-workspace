"""Slack channel intake. Stub: text-only, mock-tested, not yet run against a real workspace.

Bot token scopes `channels:history` (or `groups:history` for a private channel). Reads top-level
messages in SLACK_CHANNEL_ID newer than the cursor (a Slack `ts`). Files and thread replies are not
read; bot and system subtypes are skipped.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import require

API = "https://slack.com/api"


class SlackSource(IntakeSourcePort):
    name = "slack"

    def __init__(self, token: str, channel_id: str, *, client: httpx.Client | None = None):
        require(self.name, slack_bot_token=token, slack_channel_id=channel_id)
        self.token, self.channel_id = token, channel_id
        self.client = client or httpx.Client(timeout=15)

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        params = {"channel": self.channel_id, "limit": 200}
        if cursor:
            params["oldest"] = cursor
        messages, page = [], None
        while True:
            if page:
                params["cursor"] = page
            body = self.client.get(f"{API}/conversations.history", params=params,
                                   headers={"Authorization": f"Bearer {self.token}"}).raise_for_status().json()
            if not body.get("ok"):
                raise RuntimeError(f"slack conversations.history: {body.get('error')}")
            messages += body.get("messages", [])
            page = (body.get("response_metadata") or {}).get("next_cursor")
            if not page:
                break
        items = [
            IntakeItem(
                source=self.name, external_id=f"{self.channel_id}:{m['ts']}",
                received_at=datetime.fromtimestamp(float(m["ts"]), tz=timezone.utc),
                sender=m.get("user", "unknown"), subject="", body=m.get("text", ""), thread_ref=m.get("thread_ts"),
            )
            for m in messages
            if m.get("type") == "message" and not m.get("subtype") and (not cursor or float(m["ts"]) > float(cursor))
        ]
        items.sort(key=lambda i: i.received_at)
        newest = max((m["ts"] for m in messages), key=float, default=cursor)
        return items, newest
