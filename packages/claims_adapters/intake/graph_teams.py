"""Microsoft Graph Teams: top-level posts in one intake channel, app-only.

Application permission `ChannelMessage.Read.All` (a protected API: the tenant admin consents and
Microsoft may require the protected-API request form) plus `Files.Read.All` to download files
shared in posts. The cursor is the channel's messages delta link. Replies are not part of the delta
round and are not read. System event messages and deleted posts are skipped. File attachments are
SharePoint references; they are downloaded through `/shares/{id}/driveItem/content` and an
attachment that can't be read is left out rather than failing the post.
"""
from __future__ import annotations

import base64
import logging

import httpx

from claims_core.logging import log
from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore, html_to_text, parse_time, require
from .graph_mail import GraphClient

logger = logging.getLogger("intake.graph_teams")


def share_id(url: str) -> str:
    return "u!" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


class GraphTeamsSource(IntakeSourcePort):
    name = "graph_teams"

    def __init__(self, graph: GraphClient, team_id: str, channel_id: str, store: AttachmentStore):
        require(self.name, graph_team_id=team_id, graph_channel_id=channel_id)
        self.graph, self.team_id, self.channel_id, self.store = graph, team_id, channel_id, store

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        start = cursor or f"/teams/{self.team_id}/channels/{self.channel_id}/messages/delta"
        rows, link = self.graph.delta(start)
        items = []
        for msg in rows:
            if msg.get("messageType", "message") != "message" or msg.get("deletedDateTime") or "@removed" in msg:
                continue
            body = msg.get("body") or {}
            text = body.get("content") or ""
            if body.get("contentType") == "html":
                text = html_to_text(text)
            sender = (msg.get("from") or {})
            who = sender.get("user") or sender.get("application") or {}
            items.append(IntakeItem(
                source=self.name, external_id=f"{self.channel_id}:{msg['id']}",
                received_at=parse_time(msg.get("createdDateTime")),
                sender=(who.get("displayName") or who.get("id") or "unknown").strip(),
                subject=(msg.get("subject") or "").strip(), body=text,
                attachments=self._attachments(msg), thread_ref=msg.get("replyToId") or msg["id"],
            ))
        items.sort(key=lambda i: i.received_at)
        return items, link

    def _attachments(self, msg: dict) -> list:
        saved = []
        for att in msg.get("attachments") or []:
            if att.get("contentType") != "reference" or not att.get("contentUrl"):
                continue
            try:
                resp = self.graph.get(f"/shares/{share_id(att['contentUrl'])}/driveItem/content")
                if resp.is_redirect:
                    resp = self.graph.http.get(resp.headers["location"])
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                log(logger, "teams attachment skipped", message_id=msg.get("id"), error=type(exc).__name__)
                continue
            item = self.store.save(self.name, att.get("name") or "attachment",
                                   resp.headers.get("content-type", "application/octet-stream"), resp.content)
            if item:
                saved.append(item)
        return saved
