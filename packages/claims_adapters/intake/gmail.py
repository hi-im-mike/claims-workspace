"""Gmail API (Google Workspace or consumer Gmail) with an OAuth refresh token.

Scope: `https://www.googleapis.com/auth/gmail.readonly`. Only messages carrying GMAIL_LABEL are read,
so a Gmail filter decides what reaches intake. The cursor is a Gmail `historyId`: the first poll
reads the labelled messages that exist (newest `backfill` of them) and records the mailbox historyId
taken before the listing; later polls read `users.history` for messages added to or labelled into
the label. An expired historyId (HTTP 404) falls back to a fresh listing. Messages are fetched with
`format=raw` and parsed by the shared MIME parser.
"""
from __future__ import annotations

import base64
import time
from datetime import datetime, timezone

import httpx

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore, IntakeConfigError, parse_mime, require

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailSource(IntakeSourcePort):
    name = "gmail"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, label: str,
                 store: AttachmentStore, *, client: httpx.Client | None = None, backfill: int = 50):
        require(self.name, gmail_client_id=client_id, gmail_client_secret=client_secret,
                gmail_refresh_token=refresh_token, gmail_label=label)
        self.client_id, self.client_secret, self.refresh_token = client_id, client_secret, refresh_token
        self.label = label
        self.store = store
        self.client = client or httpx.Client(timeout=20)
        self.backfill = backfill
        self._token: tuple[str, float] | None = None
        self._label_id: str | None = None

    def _access_token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        resp = self.client.post(TOKEN_URL, data={
            "grant_type": "refresh_token", "refresh_token": self.refresh_token,
            "client_id": self.client_id, "client_secret": self.client_secret,
        }).raise_for_status().json()
        self._token = (resp["access_token"], time.time() + int(resp.get("expires_in", 3600)))
        return self._token[0]

    def _get(self, path: str, **params) -> httpx.Response:
        return self.client.get(f"{API}{path}", params=params,
                               headers={"Authorization": f"Bearer {self._access_token()}"})

    def _label(self) -> str:
        if self._label_id is None:
            labels = self._get("/labels").raise_for_status().json().get("labels", [])
            match = next((l for l in labels if l["name"] == self.label or l["id"] == self.label), None)
            if match is None:
                raise IntakeConfigError(f"gmail label {self.label!r} not found in the mailbox")
            self._label_id = match["id"]
        return self._label_id

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        label = self._label()
        ids: list[str] = []
        if cursor:
            ids, new_cursor = self._history(cursor, label)
        if not cursor or new_cursor is None:
            new_cursor = self._get("/profile").raise_for_status().json()["historyId"]
            ids = self._listing(label)
        items = []
        for message_id in dict.fromkeys(ids):
            resp = self._get(f"/messages/{message_id}", format="raw")
            if resp.status_code == 404:
                continue
            msg = resp.raise_for_status().json()
            if label not in msg.get("labelIds", []):
                continue
            raw = base64.urlsafe_b64decode(msg["raw"] + "=" * (-len(msg["raw"]) % 4))
            received = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, tz=timezone.utc)
            item = parse_mime(self.name, msg["id"], raw, self.store, received_at=received)
            items.append(item.model_copy(update={"thread_ref": msg.get("threadId") or item.thread_ref}))
        items.sort(key=lambda i: i.received_at)
        return items, str(new_cursor)

    def _listing(self, label: str) -> list[str]:
        ids: list[str] = []
        page_token = None
        while len(ids) < self.backfill:
            params = {"labelIds": label, "maxResults": min(100, self.backfill)}
            if page_token:
                params["pageToken"] = page_token
            body = self._get("/messages", **params).raise_for_status().json()
            ids += [m["id"] for m in body.get("messages", [])]
            page_token = body.get("nextPageToken")
            if not page_token:
                break
        return list(reversed(ids[: self.backfill]))

    def _history(self, cursor: str, label: str) -> tuple[list[str], str | None]:
        ids: list[str] = []
        page_token = None
        latest = cursor
        while True:
            params = {"startHistoryId": cursor, "labelId": label,
                      "historyTypes": ["messageAdded", "labelAdded"]}
            if page_token:
                params["pageToken"] = page_token
            resp = self._get("/history", **params)
            if resp.status_code == 404:
                return [], None
            body = resp.raise_for_status().json()
            for record in body.get("history", []):
                for added in record.get("messagesAdded", []):
                    ids.append(added["message"]["id"])
                for added in record.get("labelsAdded", []):
                    if label in added.get("labelIds", []):
                        ids.append(added["message"]["id"])
            latest = body.get("historyId", latest)
            page_token = body.get("nextPageToken")
            if not page_token:
                return ids, latest
