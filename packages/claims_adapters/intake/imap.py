"""Generic IMAP mailbox (any provider that still offers IMAP with a password or app password).

Reads by UID and never changes flags. The cursor is `<UIDVALIDITY>:<last UID>`; when the server
reports a new UIDVALIDITY the folder was rebuilt and is re-read from the start (the gateway dedupes
on source + external_id, and the external_id carries the UIDVALIDITY).
"""
from __future__ import annotations

import imaplib
import re
from typing import Callable

from claims_core.models import IntakeItem
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore, parse_mime, require

_UIDVALIDITY = re.compile(rb"UIDVALIDITY (\d+)")


class ImapSource(IntakeSourcePort):
    name = "imap"

    def __init__(self, host: str, user: str, password: str, folder: str, store: AttachmentStore, *,
                 port: int = 993, connect: Callable[[str, int], imaplib.IMAP4] | None = None,
                 max_items: int = 100):
        require(self.name, imap_host=host, imap_user=user, imap_password=password)
        self.host, self.port, self.user, self.password, self.folder = host, port, user, password, folder
        self.store = store
        self.connect = connect or (lambda h, p: imaplib.IMAP4_SSL(h, p, timeout=30))
        self.max_items = max_items

    def poll(self, cursor: str | None) -> tuple[list[IntakeItem], str | None]:
        conn = self.connect(self.host, self.port)
        try:
            conn.login(self.user, self.password)
            conn.select(self.folder, readonly=True)
            validity = self._uidvalidity(conn)
            last = 0
            if cursor:
                old_validity, _, old_last = cursor.partition(":")
                last = int(old_last) if old_validity == validity else 0
            status, data = conn.uid("SEARCH", None, f"UID {last + 1}:*")
            if status != "OK":
                raise RuntimeError(f"imap search failed: {status}")
            uids = sorted(int(u) for u in (data[0] or b"").split() if int(u) > last)[: self.max_items]
            items = []
            for uid in uids:
                status, parts = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if status != "OK" or raw is None:
                    raise RuntimeError(f"imap fetch {uid} failed: {status}")
                items.append(parse_mime(self.name, f"{validity}:{uid}", raw, self.store))
            return items, f"{validity}:{uids[-1] if uids else last}"
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def _uidvalidity(self, conn: imaplib.IMAP4) -> str:
        _, data = conn.response("UIDVALIDITY")
        if data and data[0]:
            return data[0].decode() if isinstance(data[0], bytes) else str(data[0])
        _, data = conn.status(self.folder, "(UIDVALIDITY)")
        match = _UIDVALIDITY.search(data[0] or b"")
        return match.group(1).decode() if match else "0"
