"""Salesforce Email-to-Case intake. Stub: text-only, mock-tested, not yet run against a real org.

Reads inbound `EmailMessage` rows created after the cursor (an ISO timestamp) through the REST
query API with a bearer token. Obtaining and refreshing that token (connected app, JWT bearer flow)
is not implemented; SALESFORCE_ACCESS_TOKEN must be supplied. Attachments (ContentDocumentLinks)
are not downloaded. The related Case number is kept as the thread reference.
"""
from __future__ import annotations

from datetime import timezone

import httpx

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import email_address, html_to_text, parse_time, require

API_VERSION = "v61.0"
EPOCH = "1970-01-01T00:00:00Z"


class SalesforceSource(IntakeSourcePort):
    name = "salesforce"

    def __init__(self, instance_url: str, access_token: str, *, client: httpx.Client | None = None):
        require(self.name, salesforce_instance_url=instance_url, salesforce_access_token=access_token)
        self.instance_url, self.token = instance_url.rstrip("/"), access_token
        self.client = client or httpx.Client(timeout=20)

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        since = cursor or EPOCH
        soql = ("SELECT Id, CreatedDate, FromAddress, Subject, TextBody, HtmlBody, Parent.CaseNumber "
                f"FROM EmailMessage WHERE Incoming = true AND CreatedDate > {since} ORDER BY CreatedDate LIMIT 200")
        headers = {"Authorization": f"Bearer {self.token}"}
        body = self.client.get(f"{self.instance_url}/services/data/{API_VERSION}/query",
                               params={"q": soql}, headers=headers).raise_for_status().json()
        records = body.get("records", [])
        items = [
            IntakeItem(
                source=self.name, external_id=r["Id"], received_at=parse_time(r["CreatedDate"]),
                sender=email_address(r.get("FromAddress") or ""), subject=(r.get("Subject") or "").strip(),
                body=r.get("TextBody") or html_to_text(r.get("HtmlBody") or ""),
                thread_ref=((r.get("Parent") or {}).get("CaseNumber")),
            )
            for r in records
        ]
        if not records:
            return items, cursor
        newest = max(parse_time(r["CreatedDate"]) for r in records).astimezone(timezone.utc)
        return items, newest.strftime("%Y-%m-%dT%H:%M:%SZ")
