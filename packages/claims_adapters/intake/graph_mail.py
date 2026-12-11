"""Microsoft Graph mail: a shared Exchange Online intake mailbox, app-only (client credentials).

Application permission `Mail.Read`, scoped to the intake mailbox with an Exchange application access
policy (see docs/intake.md). The cursor is the folder's delta link: the first poll walks the folder
(optionally only mail received after GRAPH_MAIL_SINCE), later polls return only new or changed
messages. Each new message is fetched as MIME (`/$value`) and parsed by the shared parser, so
attachments are handled the same way as every other mail source.
"""
from __future__ import annotations

import time
from urllib.parse import quote

import httpx

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore, parse_mime, parse_time, require

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"


class GraphClient:
    """Client-credentials token cache plus GET helpers that follow Graph paging."""

    def __init__(self, tenant_id: str, client_id: str, client_secret: str, *,
                 client: httpx.Client | None = None):
        self.tenant_id, self.client_id, self.client_secret = tenant_id, client_id, client_secret
        self.http = client or httpx.Client(timeout=30)
        self._token: tuple[str, float] | None = None

    def token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        resp = self.http.post(f"{LOGIN}/{self.tenant_id}/oauth2/v2.0/token", data={
            "grant_type": "client_credentials", "client_id": self.client_id,
            "client_secret": self.client_secret, "scope": "https://graph.microsoft.com/.default",
        }).raise_for_status().json()
        self._token = (resp["access_token"], time.time() + int(resp.get("expires_in", 3600)))
        return self._token[0]

    def get(self, url: str, **params) -> httpx.Response:
        full = url if url.startswith("http") else f"{GRAPH}{url}"
        return self.http.get(full, params=params or None, headers={
            "Authorization": f"Bearer {self.token()}", "Prefer": "odata.maxpagesize=50",
        })

    def delta(self, start_url: str, **params) -> tuple[list[dict], str]:
        """Walk a delta round to its deltaLink. Returns (changed entities, new deltaLink)."""
        rows: list[dict] = []
        resp = self.get(start_url, **params).raise_for_status().json()
        while True:
            rows += resp.get("value", [])
            if "@odata.nextLink" in resp:
                resp = self.get(resp["@odata.nextLink"]).raise_for_status().json()
                continue
            return rows, resp["@odata.deltaLink"]


def graph_client(settings, client: httpx.Client | None = None) -> GraphClient:
    tenant = settings.graph_tenant_id or settings.entra_tenant_id
    client_id = settings.graph_client_id or settings.entra_client_id
    secret = settings.graph_client_secret or settings.entra_client_secret
    require("graph", graph_tenant_id=tenant, graph_client_id=client_id, graph_client_secret=secret)
    return GraphClient(tenant, client_id, secret, client=client)


class GraphMailSource(IntakeSourcePort):
    name = "graph_mail"

    def __init__(self, graph: GraphClient, mailbox: str, folder: str, store: AttachmentStore, *,
                 since: str = ""):
        require(self.name, graph_mailbox=mailbox)
        self.graph, self.mailbox, self.folder, self.store, self.since = graph, mailbox, folder, store, since

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        user = quote(self.mailbox)
        if cursor:
            rows, link = self.graph.delta(cursor)
        else:
            params = {"$select": "id,receivedDateTime,subject"}
            if self.since:
                params["$filter"] = f"receivedDateTime ge {self.since}"
            rows, link = self.graph.delta(f"/users/{user}/mailFolders/{quote(self.folder)}/messages/delta", **params)
        items = []
        for row in rows:
            if "@removed" in row:
                continue
            resp = self.graph.get(f"/users/{user}/messages/{row['id']}/$value")
            if resp.status_code == 404:
                continue
            items.append(parse_mime(self.name, row["id"], resp.raise_for_status().content, self.store,
                                    received_at=parse_time(row.get("receivedDateTime"))))
        items.sort(key=lambda i: i.received_at)
        return items, link
