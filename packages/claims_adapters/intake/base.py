"""Shared pieces for intake adapters: attachment storage, text normalization, cursors.

Adapters return `IntakeItem`s with attachments already written under INTAKE_ATTACHMENT_DIR, so the
gateway and everything downstream only ever see local paths, never vendor download URLs or tokens.
"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from claims_core.models import Attachment, IntakeItem

MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


class IntakeConfigError(ValueError):
    """A source was enabled without the settings it needs."""


def require(source: str, **values: str) -> None:
    missing = [k.upper() for k, v in values.items() if not v]
    if missing:
        raise IntakeConfigError(f"intake source {source} needs {', '.join(missing)}")


def safe_filename(name: str) -> str:
    base = Path(name or "attachment").name
    cleaned = _UNSAFE.sub("_", base).strip("._") or "attachment"
    return cleaned[:120]


class AttachmentStore:
    """Content-addressed files: <root>/<source>/<sha256[:2]>/<sha256>-<filename>."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def save(self, source: str, filename: str, content_type: str, data: bytes) -> Attachment | None:
        if len(data) > MAX_ATTACHMENT_BYTES:
            return None
        digest = hashlib.sha256(data).hexdigest()
        name = safe_filename(filename)
        folder = self.root / safe_filename(source) / digest[:2]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{digest}-{name}"
        if not path.exists():
            path.write_bytes(data)
        return Attachment(filename=name, content_type=content_type or "application/octet-stream",
                          path=str(path), size=len(data))


def html_to_text(markup: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup or "")
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def email_address(raw: str) -> str:
    name, addr = parseaddr(raw or "")
    return (addr or name or raw or "").strip().lower()


def parse_time(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(timezone.utc)
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def parse_mime(source: str, external_id: str, raw: bytes, store: AttachmentStore,
               received_at: datetime | None = None) -> IntakeItem:
    """One RFC 822 parser for every mail source (Mailpit, IMAP, Gmail raw, Graph $value)."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    plain, markup, attachments = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        if disposition == "attachment" or filename:
            data = part.get_payload(decode=True) or b""
            saved = store.save(source, filename or "attachment", part.get_content_type(), data)
            if saved:
                attachments.append(saved)
        elif part.get_content_type() == "text/plain":
            plain.append(part.get_content())
        elif part.get_content_type() == "text/html":
            markup.append(part.get_content())
    body = "\n\n".join(p.strip() for p in plain if p.strip()) or html_to_text("\n".join(markup))
    when = received_at
    if when is None and msg["Date"]:
        try:
            when = parsedate_to_datetime(str(msg["Date"]))
        except (TypeError, ValueError):
            when = None
    references = str(msg.get("References", "") or "").split()
    thread = (str(msg.get("In-Reply-To", "") or "").strip() or (references[0] if references else None)
              or str(msg.get("Message-ID", "") or "").strip() or None)
    return IntakeItem(
        source=source, external_id=external_id, received_at=when or datetime.now(timezone.utc),
        sender=email_address(str(msg.get("From", ""))), subject=str(msg.get("Subject", "") or "").strip(),
        body=body, attachments=attachments, thread_ref=thread,
    )
