"""Intake gateway persistence, routing events and the intake API (needs the workbench database)."""
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from claims_adapters import factory
from claims_adapters.ai.offline import OfflineChat
from claims_adapters.legacy.fake import FakeLegacy
from claims_core.db import fetch_all, fetch_one, tx
from claims_core.models import Attachment, IntakeItem
from claims_core.ports import Principal
from intake_gateway import gateway

OLD = datetime(2000, 1, 1, tzinfo=timezone.utc)


@pytest.fixture()
def fake_legacy(monkeypatch):
    legacy = FakeLegacy.with_demo_claims()
    monkeypatch.setattr(factory, "legacy", lambda: legacy)
    monkeypatch.setattr(factory, "chat_model", lambda: OfflineChat())
    return legacy


@pytest.fixture()
def source():
    return f"test-{uuid.uuid4().hex[:8]}"


def _item(external_id, subject, body="", attachments=()):
    return IntakeItem(source="x", external_id=external_id, received_at=OLD, sender="records@clinic.example",
                      subject=subject, body=body, attachments=list(attachments))


def _events(intake_id):
    with tx() as conn:
        return fetch_all(conn, "select event_type, subject_ref, envelope from outbox where correlation_id = :c order by id",
                         c=intake_id)


def _row(intake_id):
    with tx() as conn:
        return fetch_one(conn, "select * from intake_items where intake_id = :i", i=intake_id)


def test_ingest_is_idempotent_and_advances_the_cursor_atomically(db, source):
    att = Attachment(filename="ws.pdf", content_type="application/pdf", path="/data/intake/x/ws.pdf", size=10)
    first = gateway.ingest(source, [_item("m1", "FL-10428 work status", attachments=[att])], "c1")
    again = gateway.ingest(source, [_item("m1", "FL-10428 work status")], "c2")
    assert len(first) == 1 and again == []
    assert first[0] == gateway.intake_id_for(source, "m1")
    with tx() as conn:
        assert fetch_one(conn, "select cursor from intake_cursors where source = :s", s=source)["cursor"] == "c2"
    [received] = _events(first[0])
    assert received["event_type"] == "intake.item.received"
    assert received["envelope"]["payload"] == {"intake_id": first[0], "source": source, "attachment_count": 1}
    assert "work status" not in str(received["envelope"])


def test_classification_routes_and_emits_reference_only_events(db, source, fake_legacy):
    matched, routed, triage = gateway.ingest(source, [
        _item("a", "FL-10428 updated work status", "Off work through June 15."),
        _item("b", "New report", "Employee injured on a forklift, off work since Monday."),
        _item("c", "Lunch", "Pizza on Friday?"),
    ], None)
    assert gateway.classify_pending([source]) == 3

    assert _row(matched)["status"] == "matched" and _row(matched)["matched_claim_id"] == "FL-10428"
    assert _row(routed)["routed_to"] == "product_line/workers_comp"
    assert _row(triage)["status"] == "triage" and _row(triage)["routed_to"] == "triage"

    classified = _events(matched)[-1]
    assert classified["event_type"] == "intake.item.classified" and classified["subject_ref"] == "claim/FL-10428"
    assert classified["envelope"]["payload"]["classification"] == "claim_reference"
    assert _events(triage)[-1]["subject_ref"] == f"intake/{triage}"


def test_legacy_outage_defers_then_triages_after_max_attempts(db, source, fake_legacy, monkeypatch):
    [intake_id] = gateway.ingest(source, [_item("z", "FL-10428 status")], None)
    fake_legacy.faults.extend(["unavailable"] * gateway.MAX_ATTEMPTS)
    for attempt in range(1, gateway.MAX_ATTEMPTS):
        assert gateway.classify_pending([source]) == 0
        row = _row(intake_id)
        assert (row["status"], row["attempts"], row["last_error"]) == ("received", attempt, "LegacyUnavailable")
    assert gateway.classify_pending([source]) == 1
    row = _row(intake_id)
    assert row["status"] == "triage" and row["classification"]["method"] == "none"


# ---- API --------------------------------------------------------------------------------------

ADJUSTER = Principal(subject="u:jordan", name="Jordan Lee", role="adjuster", client_ids=["client-sunbelt"], team="Southeast")
OTHER_ADJUSTER = Principal(subject="u:avery", name="Avery Chen", role="adjuster", client_ids=["client-sunbelt"], team="Southeast")
SUPERVISOR = Principal(subject="u:sam", name="Sam Ortiz", role="supervisor", client_ids=["client-sunbelt"], team="Southeast")


@pytest.fixture()
def api(db, fake_legacy):
    from workbench_api import deps
    from workbench_api.app import app

    state = {"principal": None}
    app.dependency_overrides[deps.current_principal] = lambda: state["principal"]
    client = TestClient(app)

    def as_(principal):
        state["principal"] = principal
        return client
    yield as_
    app.dependency_overrides.clear()


def test_intake_api_requires_a_session(db):
    from workbench_api.app import app
    assert TestClient(app).get("/api/intake").status_code == 401


def test_intake_api_scopes_items_by_claim_access_and_triage_role(api, source):
    matched, triage = gateway.ingest(source, [_item("a", "FL-10428 status", "x"), _item("b", "Hello", "Pizza")], None)
    gateway.classify_pending([source])

    def ids(client):
        return {i["intake_id"] for i in client.get("/api/intake", params={"source": source}).json()}

    assert ids(api(ADJUSTER)) == {matched}
    assert ids(api(OTHER_ADJUSTER)) == set()
    assert ids(api(SUPERVISOR)) == {matched, triage}
    assert api(ADJUSTER).get(f"/api/intake/{triage}").status_code == 404
    detail = api(ADJUSTER).get(f"/api/intake/{matched}").json()
    assert detail["body"] == "x" and detail["matched_claim_id"] == "FL-10428"


def test_supervisor_resolves_triage_and_the_route_is_an_event(api, source):
    [intake_id] = gateway.ingest(source, [_item("t", "Hello", "Pizza")], None)
    gateway.classify_pending([source])

    assert api(ADJUSTER).post(f"/api/intake/{intake_id}/route", json={"claim_id": "FL-10428"}).status_code == 403
    assert api(SUPERVISOR).post(f"/api/intake/{intake_id}/route", json={}).status_code == 422
    assert api(SUPERVISOR).post(f"/api/intake/{intake_id}/route", json={"claim_id": "NO-0000"}).status_code == 404

    resp = api(SUPERVISOR).post(f"/api/intake/{intake_id}/route", json={"claim_id": "FL-10428"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "matched" and body["classified_by"] == "u:sam" and body["routed_to"] == "claim/FL-10428"
    last = _events(intake_id)[-1]
    assert last["envelope"]["payload"]["classification"] == "manual" and last["subject_ref"] == "claim/FL-10428"

    sources = api(SUPERVISOR).get("/api/intake/sources").json()
    assert [s["source"] for s in sources] == ["mailpit"]
    assert api(ADJUSTER).get("/api/intake/sources").status_code == 403
