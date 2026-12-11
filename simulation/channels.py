"""Where persona turns go.

External personas reach the system the way real parties do: through intake. Locally that is Mailpit (SMTP in,
REST out), which the intake gateway polls. Teams has no local stand-in, so Teams-channel parties are delivered to
Mailpit too, tagged `X-Simulated-Channel: teams` and prefixed `[Teams]`, until a Graph test tenant exists.
Internal staff act through the workbench APIs with a scoped run token.
"""
from __future__ import annotations

import os
import smtplib
import uuid
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

import httpx

INTAKE_ADDRESS = os.environ.get("SIM_INTAKE_ADDRESS", "claims-intake@tpa.example")


class MailpitTransport:
    def __init__(self, smtp_host: str, smtp_port: int, base_url: str, *, client: httpx.Client | None = None):
        self.smtp_host, self.smtp_port = smtp_host, smtp_port
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=10)

    def build(self, *, sender: str, sender_name: str, channel: str, subject: str, body: str, persona_ref: str,
              run_id: str) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = formataddr((sender_name, sender))
        msg["To"] = INTAKE_ADDRESS
        msg["Subject"] = f"[Teams] {subject}" if channel == "teams" else subject
        msg["Message-ID"] = f"<{uuid.uuid4()}@sim.claims.example>"
        msg["X-Simulated-Channel"] = channel
        msg["X-Simulated-Persona"] = persona_ref
        msg["X-Simulation-Run"] = run_id
        msg["X-Tags"] = f"simulation, {run_id}"
        msg.set_content(body)
        return msg

    def send(self, msg: EmailMessage) -> dict[str, Any]:
        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=5) as smtp:
            smtp.send_message(msg)
        return {"message_id": msg["Message-ID"]}

    def delivered(self, run_id: str) -> int:
        """How many messages from this run Mailpit holds (Mailpit tags messages from their X-Tags header)."""
        response = self.client.get(f"{self.base_url}/api/v1/search", params={"query": f"tag:{run_id}"})
        response.raise_for_status()
        return int(response.json().get("messages_count") or 0)


class DryRunTransport:
    """Keeps messages in memory; used by `--dry-run` and tests."""

    def __init__(self):
        self.sent: list[EmailMessage] = []

    build = MailpitTransport.build

    def send(self, msg: EmailMessage) -> dict[str, Any]:
        self.sent.append(msg)
        return {"message_id": msg["Message-ID"], "dry_run": True}

    def delivered(self, run_id: str) -> int:
        return sum(1 for m in self.sent if m["X-Simulation-Run"] == run_id)


class WorkbenchClient:
    def __init__(self, base_url: str, *, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=20)

    def run_token(self, claim_id: str, tools: list[str], step_id: str) -> str:
        response = self.client.post("/api/admin/run-token", json={"claim_id": claim_id, "tools": tools, "step_id": step_id})
        response.raise_for_status()
        return response.json()["token"]

    def tool(self, token: str, name: str, args: dict[str, Any] | None = None) -> Any:
        response = self.client.post(f"/api/tools/{name}", json=args or {}, headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        return response.json()
