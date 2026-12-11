"""A redelivered legacy.document.added must not redo OCR or leave the document stuck in 'indexing'."""
import uuid

import pytest

from claims_adapters import factory
from claims_adapters.legacy.fake import FakeLegacy
from claims_core import events
from claims_core.db import execute, fetch_one, tx
from claims_core.ports import OcrPage, OcrPort


class CountingOcr(OcrPort):
    def __init__(self):
        self.calls = 0

    def extract(self, data, content_type):
        self.calls += 1
        return [OcrPage(page=1, text="Work status: Off work")]


@pytest.fixture()
def setup(db, monkeypatch):
    legacy = FakeLegacy.with_demo_claims()
    doc = legacy.add_document("FL-10428", "clinic_note", f"t-{uuid.uuid4().hex[:6]}.pdf", b"%PDF-fake")
    ocr = CountingOcr()
    monkeypatch.setattr(factory, "legacy", lambda: legacy)
    monkeypatch.setattr(factory, "ocr", lambda: ocr)
    yield doc, ocr
    with tx() as conn:
        execute(conn, "delete from document_chunks where document_id = :d", d=doc.document_id)
        execute(conn, "delete from documents where document_id = :d", d=doc.document_id)


def test_redelivery_skips_work_and_keeps_indexed_status(setup):
    from workers.indexer import Indexer

    doc, ocr = setup
    indexer = Indexer()
    indexer.name = f"test-indexer-{uuid.uuid4().hex[:6]}"
    event = events.new_event(events.LEGACY_DOCUMENT_ADDED, subject_ref="claim/FL-10428", correlation_id="t",
                             claim_id="FL-10428", document_id=doc.document_id, claim_version=doc.claim_version)
    assert indexer.process(event) is True
    assert indexer.process(event) is False
    assert ocr.calls == 1
    with tx() as conn:
        assert fetch_one(conn, "select status from documents where document_id = :d", d=doc.document_id)["status"] == "indexed"
