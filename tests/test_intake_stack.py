"""Mail with an attachment through Mailpit, the running intake gateway and the event backbone."""
import os
import smtplib
import time
import uuid
from email.message import EmailMessage

import pytest

from claims_core.config import get_settings
from claims_core.db import fetch_all, fetch_one, tx


def _smtp_up() -> bool:
    s = get_settings()
    try:
        with smtplib.SMTP(s.mailpit_smtp_host, s.mailpit_smtp_port, timeout=2):
            return True
    except OSError:
        return False


pytestmark = [pytest.mark.stack, pytest.mark.skipif(not _smtp_up(), reason="mailpit not reachable")]


def test_mailpit_email_is_received_matched_and_published(db):
    s = get_settings()
    marker = uuid.uuid4().hex[:8]
    msg = EmailMessage()
    msg["From"] = "records@bayshore-occhealth.example"
    msg["To"] = "claims-intake@tpa.example"
    msg["Subject"] = f"FL-10428 work status {marker}"
    msg.set_content("Updated work status attached.")
    msg.add_attachment(b"%PDF-1.4 fictional", maintype="application", subtype="pdf", filename="work_status.pdf")
    with smtplib.SMTP(s.mailpit_smtp_host, s.mailpit_smtp_port, timeout=5) as smtp:
        smtp.send_message(msg)

    deadline = time.time() + float(os.environ.get("INTAKE_STACK_TIMEOUT", "40"))
    row = None
    while time.time() < deadline:
        with tx() as conn:
            row = fetch_one(conn, "select * from intake_items where subject = :s", s=msg["Subject"])
        if row and row["status"] != "received":
            break
        time.sleep(1)
    assert row is not None, "intake gateway did not pick up the message"
    assert (row["source"], row["status"], row["matched_claim_id"]) == ("mailpit", "matched", "FL-10428")
    assert [a["filename"] for a in row["attachments"]] == ["work_status.pdf"]

    while time.time() < deadline:
        with tx() as conn:
            published = fetch_all(conn, """select event_type from outbox where correlation_id = :c
                                           and published_at is not null order by id""", c=row["intake_id"])
        if len(published) == 2:
            break
        time.sleep(1)
    assert [e["event_type"] for e in published] == ["intake.item.received", "intake.item.classified"]
