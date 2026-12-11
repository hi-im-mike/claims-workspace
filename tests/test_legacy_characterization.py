"""Characterization tests: pin what the legacy simulator actually does, quirks included."""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from claims_adapters.legacy.csv_http import CsvLegacyAdapter, LegacyNotFound
from claims_core.ports import LegacyError, LegacyWriteUnconfirmed


@pytest.fixture()
def client(legacy_app):
    return TestClient(legacy_app.app)


@pytest.fixture()
def adapter(client):
    return CsvLegacyAdapter("http://legacy", client=client)


def test_missing_claim_is_http_200_with_error_body(client):
    response = client.get("/api/v2/claims/NOPE-1")
    assert response.status_code == 200
    assert response.json()["status"] == "ERROR"
    assert response.json()["error"]["code"] == "E404"


def test_adapter_reads_error_body_not_status_code(adapter):
    with pytest.raises(LegacyNotFound):
        adapter.get_claim("NOPE-1")


def test_versions_are_strings_on_the_wire(client):
    row = client.get("/api/v2/claims/FL-10428").json()["data"]
    assert row["VER_NO"] == "6"


def test_adapter_normalizes_elena(adapter):
    claim = adapter.get_claim("FL-10428")
    assert claim.claim_version == 6
    assert str(claim.notice_date) == "2026-06-01"
    assert claim.jurisdiction.city == "Tampa"


def test_scenario_adds_clinic_note_at_version_7(client, adapter):
    client.post("/admin/scenario/continuous")
    claim = adapter.get_claim("FL-10428")
    assert claim.claim_version == 7
    docs = adapter.list_documents("FL-10428")
    assert [d.doc_type for d in docs] == ["employer_report", "clinic_note"]
    assert docs[-1].claim_version == 7
    assert adapter.get_document(docs[-1].document_id).startswith(b"%PDF")


def test_change_feed_reports_new_document(client, adapter):
    _, cursor = adapter.changes_since(None)
    client.post("/admin/scenario/delayed")
    changes, _ = adapter.changes_since(cursor)
    assert [c.kind for c in changes] == ["document.added"]
    assert changes[0].claim_version == 7


def test_legacy_does_not_dedupe_retried_notes(adapter):
    for _ in range(2):
        adapter.append_claim_note(operation_id="op-dup", claim_id="FL-10428", claim_version=6, text="x", actor="t")
    assert adapter.count_notes_by_operation_id("FL-10428", "op-dup") == 2


def test_timeout_after_commit_still_commits(client, adapter, legacy_app, monkeypatch):
    async def no_sleep(_):
        return None

    monkeypatch.setattr(legacy_app.asyncio, "sleep", no_sleep)
    client.post("/admin/faults", json={"mode": "timeout_after_commit"})
    adapter.append_claim_note(operation_id="op-t1", claim_id="FL-10428", claim_version=6, text="x", actor="t")
    assert adapter.find_note_by_operation_id("FL-10428", "op-t1") is not None


def test_adapter_turns_write_timeout_into_unconfirmed():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    adapter = CsvLegacyAdapter("http://legacy", client=httpx.Client(base_url="http://legacy", transport=httpx.MockTransport(handler)))
    with pytest.raises(LegacyWriteUnconfirmed) as err:
        adapter.append_claim_note(operation_id="op-9", claim_id="FL-10428", claim_version=7, text="x", actor="t")
    assert err.value.operation_id == "op-9"


def test_malformed_payload_raises_without_echoing(client, adapter):
    client.post("/admin/faults", json={"mode": "malformed", "count": 3})
    with pytest.raises(LegacyError) as err:
        adapter.list_assigned()
    assert "CLM_NO" not in str(err.value)


def test_export_respects_reporting_lag(client):
    client.post("/admin/scenario/continuous")
    through_jun8 = client.get("/api/v2/export/files", params={"through": "2026-06-08"}).text
    assert "clinic_note" not in through_jun8.lower()
    assert "CLINIC_NOTE" in client.get("/api/v2/export/files").text


def test_every_write_is_audited(client):
    before = len(client.get("/api/v2/claims/FL-10428/audits").json()["data"])
    client.post("/admin/scenario/continuous")
    after = client.get("/api/v2/claims/FL-10428/audits").json()["data"]
    assert len(after) == before + 1 and after[-1]["ACTN"] == "FILE_ADD"
