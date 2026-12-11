"""Rules studio against the running stack: AI draft -> gate -> two-person approval -> signed publish ->
rule_pack.published on the outbox -> the new version decides -> rollback by a newer version.

Re-runnable: each run starts its change one day after the latest property pack (and after every existing
fixture's as_of, so those keep routing to the version they were written for) and ends with a rollback.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import date, timedelta

import httpx
import jwt
import pytest

API = os.environ.get("API_BASE_URL", "http://api:8000")
RULES = os.environ.get("RULES_BASE_URL", "http://rules:8002")
SECRET = os.environ.get("DEV_JWT_SECRET", "dev-only-change-me")
PERSONAS = {"pnguyen": ("Pat Nguyen", "platform"), "qharper": ("Quinn Harper", "compliance"),
            "jlee": ("Jordan Lee", "adjuster")}


def _up(url: str) -> bool:
    try:
        return httpx.get(url, timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not (_up(f"{API}/healthz") and _up(f"{RULES}/healthz")), reason="stack not reachable")


def session(subject: str) -> dict[str, str]:
    name, role = PERSONAS[subject]
    now = int(time.time())
    token = jwt.encode({"subject": subject, "name": name, "role": role, "client_ids": ["*"], "sub": subject,
                        "idp": "dev", "iat": now, "exp": now + 600, "jti": f"{subject}-{now}",
                        "aud": "claims-workbench", "iss": "claims-workbench-api"}, SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def api(method: str, path: str, who: str, **kw) -> httpx.Response:
    return httpx.request(method, f"{API}/api/rules-studio{path}", headers=session(who), timeout=60, **kw)


def ok(response: httpx.Response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def inspection_due(as_of: date) -> tuple[str, str]:
    body = {"product_line": "property", "workflow": "inspection", "as_of": as_of.isoformat(),
            "jurisdiction": {"state": "FL", "county": "Orange", "city": "Orlando"},
            "facts": {"notice_date": as_of.isoformat()}}
    out = httpx.post(f"{RULES}/evaluate", json=body, timeout=10).json()
    return out["pack"]["pack_version"], out["result"]["inspection_due"]


def approve_and_publish(cs: dict) -> dict:
    assert api("POST", f"/changesets/{cs['changeset_id']}/review", "jlee",
               json={"changeset_sha256": cs["sha256"]}).status_code == 403
    early = api("POST", f"/changesets/{cs['changeset_id']}/publish", "qharper", json={"changeset_sha256": cs["sha256"]})
    assert early.status_code == 409
    for who in ("pnguyen", "qharper"):
        ok(api("POST", f"/changesets/{cs['changeset_id']}/review", who, json={"changeset_sha256": cs["sha256"]}))
    return ok(api("POST", f"/changesets/{cs['changeset_id']}/publish", "qharper", json={"changeset_sha256": cs["sha256"]}))


def test_draft_to_signed_publish_and_rollback():
    packs = [p for p in httpx.get(f"{RULES}/packs", timeout=10).json() if p["product_line"] == "property"]
    latest = max(packs, key=lambda p: (p["effective_from"], p["pack_version"]))
    effective = max(date.fromisoformat(latest["effective_from"]) + timedelta(days=1), date(2026, 7, 1))
    assert inspection_due(effective)[1] == (effective + timedelta(days=14)).isoformat()

    draft = ok(api("POST", "/drafts", "pnguyen", json={
        "product_line": "property", "effective_from": effective.isoformat(),
        "text": "Florida shortens the property inspection window from 14 to 10 days.",
        "source_urls": ["https://rules-sources.example/fl/oir-2026-07-inspection"]}))
    assert draft["status"] == "drafted" and draft["gate"]["passed"], draft["gate"]
    assert draft["ai"] == {**draft["ai"], "generated": True, "tier": "large", "provider": "offline"}
    patch = api("GET", f"/drafts/{draft['draft_id']}/patch", "qharper")
    assert patch.headers["content-type"].startswith("text/x-patch") and "[AI draft]" in patch.text

    assert api("POST", f"/drafts/{draft['draft_id']}/submit", "qharper").status_code == 403
    cs = ok(api("POST", f"/drafts/{draft['draft_id']}/submit", "pnguyen"))
    assert cs["status"] == "awaiting_approval" and cs["source"] == "ai_draft"
    record = approve_and_publish(cs)
    version = record["pack_version"]
    assert {a["kind"] for a in record["approvals"]} == {"author", "compliance"}
    verified = httpx.get(f"{RULES}/packs/property/{version}/verify", timeout=10).json()
    assert verified["signature_valid"] and verified["content_matches"]
    assert inspection_due(effective) == (version, (effective + timedelta(days=10)).isoformat())

    events = []
    for _ in range(20):
        events = httpx.get(f"{API}/api/events/recent", params={"subject": f"rule_pack:property:{version}"},
                           timeout=10).json()
        if events and events[0]["published"]:
            break
        time.sleep(0.5)
    assert events[0]["event_type"] == "rule_pack.published" and events[0]["published"]
    assert events[0]["payload"]["changeset_id"] == cs["changeset_id"]

    year, month, n = version.split(".")[:3]
    rollback_version = f"{year}.{month}.{int(n) + 1}"
    rollback = ok(api("POST", "/rollback", "pnguyen", json={
        "product_line": "property", "to_version": latest["pack_version"], "pack_version": rollback_version,
        "effective_from": (effective + timedelta(days=1)).isoformat()}))
    assert rollback["status"] == "awaiting_approval", rollback["gate"]["findings"]
    approve_and_publish(rollback)
    after = effective + timedelta(days=1)
    assert inspection_due(after) == (rollback_version, (after + timedelta(days=14)).isoformat())
    assert inspection_due(effective)[0] == version


def test_published_rows_are_immutable_in_the_database():
    from sqlalchemy import text

    from claims_core.db import engine
    with engine().connect() as conn:
        with pytest.raises(Exception, match="immutable"):
            conn.execute(text("update rule_packs set published_by = 'x'"))


async def _session_tools(token: str, call: str | None = None):
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    async with sse_client(f"{API}/mcp/rules-authoring/sse", headers={"Authorization": f"Bearer {token}"}) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            result = await s.call_tool(call, {"product_line": "property"}) if call else None
            return names, result


def test_authoring_mcp_scope():
    token = ok(api("POST", "/mcp-token", "pnguyen"))["token"]
    names, result = asyncio.run(_session_tools(token, "list_fixtures"))
    assert set(names) == {"list_rule_packs", "get_rule_pack", "get_mapper", "list_fixtures", "fetch_source",
                          "sandbox_evaluate", "run_gate", "write_draft"}
    assert not result.isError and json.loads(result.content[0].text)
    _, refused = asyncio.run(_session_tools(token, "get_claim"))
    assert refused.isError
    assert httpx.get(f"{API}/mcp/sse", headers={"Authorization": f"Bearer {token}"}, timeout=5).status_code == 401
    run = httpx.post(f"{API}/api/admin/run-token", json={"claim_id": "FL-10428", "tools": ["get_claim"]}, timeout=10)
    assert httpx.get(f"{API}/mcp/rules-authoring/sse", headers={"Authorization": f"Bearer {run.json()['token']}"},
                     timeout=5).status_code == 401
