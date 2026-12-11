"""Publish records are signed so a pinned rule_pack_version can be checked against what was approved.

HMAC-SHA256 over the canonical JSON of the record (everything except `signature`). `key_id` names the key
so it can be rotated; verification needs the same RULES_SIGNING_KEY.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from typing import Any


def _key() -> bytes:
    return os.environ.get("RULES_SIGNING_KEY", "dev-only-rules-signing-key").encode()


def key_id() -> str:
    return "hmac-sha256:" + hashlib.sha256(_key()).hexdigest()[:12]


def canonical(record: dict[str, Any]) -> bytes:
    body = {k: v for k, v in record.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()


def sign(record: dict[str, Any]) -> dict[str, Any]:
    signed = {**record, "key_id": key_id()}
    signed["signature"] = hmac.new(_key(), canonical(signed), hashlib.sha256).hexdigest()
    return signed


def verify(record: dict[str, Any]) -> bool:
    if not record.get("signature") or record.get("key_id") != key_id():
        return False
    expected = hmac.new(_key(), canonical(record), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, record["signature"])
