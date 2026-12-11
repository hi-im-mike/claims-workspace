"""Review, approval and write-back against the running stack (skipped outside it).

Drives the demo through the admin endpoints and the authorized claim API with dev-persona sessions:
facts must be confirmed before approval, approval binds draft_sha256 + claim_version, a timeout after the
legacy commit is reconciled to exactly one note, and a new claim_version supersedes the run.
"""
import os
import time
import uuid

import httpx
import pytest

API = os.environ.get("API_BASE_URL", "http://api:8000")
LEGACY = os.environ.get("LEGACY_BASE_URL", "http://legacy-sim:8001")
CLAIM = "FL-10428"


def _api_up() -> bool:
    try:
        return httpx.get(f"{API}/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="api not reachable")


def _headers(subject: str) -> dict:
    from claims_adapters.identity import dev, session
    from claims_core.config import get_settings

    token = session.issue(dev.PERSONAS[subject], secret=get_settings().dev_jwt_secret, ttl_minutes=30, idp="dev")
    return {"Authorization": f"Bearer {token}"}


def _detail(subject: str = "jlee") -> dict:
    response = httpx.get(f"{API}/api/claims/{CLAIM}", headers=_headers(subject), timeout=10)
    response.raise_for_status()
    return response.json()


def _wait(predicate, timeout: float = 120, what: str = "condition") -> dict:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = _detail()
        if predicate(last):
            return last
        time.sleep(1)
    raise AssertionError(f"timed out waiting for {what}; last run={last and last['run']}")


def _post(path: str, body: dict, subject: str = "jlee", method: str = "POST") -> httpx.Response:
    return httpx.request(method, f"{API}/api/claims/{CLAIM}{path}", json=body, headers=_headers(subject), timeout=30)


def _action() -> str:
    return f"act-{uuid.uuid4().hex}"


def _open(detail: dict, kind: str) -> dict | None:
    return next((cp for cp in detail["checkpoints"] if cp["kind"] == kind and cp["status"] == "open"), None)


def _start(scenario: str) -> dict:
    httpx.post(f"{API}/api/admin/reset", timeout=30).raise_for_status()
    _wait(lambda d: d["run"] and d["run"]["status"] == "waiting_human", what="initial run")
    httpx.post(f"{API}/api/admin/scenario/{scenario}", timeout=30).raise_for_status()
    return _wait(lambda d: d["run"]["claim_version"] == 7 and d["run"]["status"] == "waiting_human"
                 and d["review"] and d["review"]["claim_version"] == 7 and _open(d, "note_approval"),
                 what="review at claim_version 7")


def _confirm_all(detail: dict) -> dict:
    cp = _open(detail, "fact_review")
    for fact_id in (cp["payload_ref"]["fact_ids"] if cp else []):
        action_id = _action()
        first = _post(f"/facts/{fact_id}/confirm", {"action_id": action_id})
        assert first.status_code == 200, first.text
        again = _post(f"/facts/{fact_id}/confirm", {"action_id": action_id})
        assert again.status_code == 200 and again.json()["replayed"] is True
    return _wait(lambda d: not _open(d, "fact_review") and d["run"]["current_step"] == "note_approval"
                 and _open(d, "note_approval"), what="facts confirmed")


def _approve(detail: dict, subject: str = "jlee", **override) -> httpx.Response:
    body = {"action_id": _action(), "review_id": detail["review"]["review_id"],
            "draft_sha256": detail["review"]["draft_sha256"], "claim_version": detail["review"]["claim_version"]}
    return _post("/review/approve", {**body, **override}, subject=subject)


def test_review_requires_session_and_claim_access():
    assert httpx.get(f"{API}/api/claims/{CLAIM}", timeout=10).status_code == 401
    assert httpx.get(f"{API}/api/claims/{CLAIM}", headers=_headers("rkim"), timeout=10).status_code == 403
    queue = httpx.get(f"{API}/api/claims", headers=_headers("jlee"), timeout=10).json()
    assert CLAIM in {c["claim_id"] for c in queue}
    assert CLAIM not in {c["claim_id"] for c in httpx.get(f"{API}/api/claims", headers=_headers("rkim"), timeout=10).json()}


def test_approval_binding_and_timeout_reconciles_to_one_note():
    detail = _start("continuous")
    assert detail["run"]["card_id"] and detail["run"]["card_sha"]
    assert detail["obligation"]["first_payment_due"] == "2026-06-15"

    if _open(detail, "fact_review"):
        blocked = _approve(detail)
        assert blocked.status_code == 409 and blocked.json()["error"] == "facts_unconfirmed"
    detail = _confirm_all(detail)
    assert detail["obligation"]["provisional"] is False

    assert _approve(detail, draft_sha256="0" * 64).json()["error"] == "draft_changed"
    assert _approve(detail, claim_version=6).json()["error"] == "claim_version_changed"
    assert _approve(detail, subject="mpatel").status_code == 403

    edited = _post("/review/draft", {"action_id": _action(), "review_id": detail["review"]["review_id"],
                                     "base_draft_sha256": detail["review"]["draft_sha256"],
                                     "draft": detail["review"]["draft"] + "\nReviewed by adjuster."}, method="PUT")
    assert edited.status_code == 200, edited.text
    assert _approve(detail).json()["error"] == "draft_changed"
    detail = _wait(lambda d: d["review"]["draft_sha256"] == edited.json()["draft_sha256"]
                   and _open(d, "note_approval")["payload_ref"]["draft_sha256"] == edited.json()["draft_sha256"],
                   what="note_approval checkpoint re-bound to the edited draft")

    httpx.post(f"{API}/api/admin/faults", json={"mode": "timeout_after_commit"}, timeout=10).raise_for_status()
    body = {"action_id": _action(), "review_id": detail["review"]["review_id"],
            "draft_sha256": detail["review"]["draft_sha256"], "claim_version": 7}
    approved = _post("/review/approve", body)
    assert approved.status_code == 200, approved.text
    replay = _post("/review/approve", body)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    operation_id = approved.json()["operation_id"]
    assert replay.json()["operation_id"] == operation_id

    done = _wait(lambda d: d["writeback"] and d["writeback"]["status"] == "appended", timeout=90, what="write-back")
    assert done["writeback"]["reconciled"] is True and done["writeback"]["attempts"] >= 2
    assert done["review"]["status"] == "written"
    notes = httpx.get(f"{LEGACY}/api/v2/notes/search", params={"claim": CLAIM, "ext_ref": operation_id}, timeout=10).json()
    assert len(notes["data"]) == 1
    _wait(lambda d: d["run"]["status"] == "completed", timeout=30, what="run completed")

    from claims_core.db import fetch_all, tx
    with tx() as conn:
        kinds = [r["event_type"] for r in fetch_all(conn, """select event_type from outbox
                 where envelope->'payload'->>'operation_id' = :o order by id""", o=operation_id)]
    assert kinds[0] == "review.approved" and "legacy.note.unconfirmed" in kinds and kinds[-1] == "legacy.note.appended"


def test_new_claim_version_supersedes_run_and_rejects_stale_approval():
    detail = _confirm_all(_start("continuous"))
    old_run, old_review = detail["run"]["run_id"], detail["review"]

    httpx.post(f"{API}/api/admin/scenario/payroll", timeout=30).raise_for_status()
    fresh = _wait(lambda d: d["run"]["claim_version"] == 8 and d["run"]["status"] == "waiting_human",
                  what="run at claim_version 8")
    assert fresh["run"]["run_id"] != old_run

    stale = _post("/review/approve", {"action_id": _action(), "review_id": old_review["review_id"],
                                      "draft_sha256": old_review["draft_sha256"], "claim_version": 7})
    assert stale.status_code == 409 and stale.json()["error"] in ("review_not_current", "claim_version_changed")

    runs = httpx.get(f"{API}/api/claims/{CLAIM}/runs", headers=_headers("jlee"), timeout=10).json()
    previous = next(r for r in runs if r["run_id"] == old_run)
    assert previous["status"] == "superseded" and previous["superseded_by"] == fresh["run"]["run_id"]
    assert sum(1 for r in runs if r["status"] in ("pending", "running", "waiting_human", "waiting_event")) == 1
