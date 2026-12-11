import pytest

from claims_core import events


def test_envelope_carries_catalog_fields():
    evt = events.new_event(events.LEGACY_DOCUMENT_ADDED, subject_ref="claim/FL-10428",
                           correlation_id="doc-DOC-10428-002", claim_id="FL-10428", claim_version=7,
                           document_id="DOC-10428-002")
    data = evt.model_dump()
    for field in ("event_id", "event_type", "schema_version", "occurred_at", "correlation_id", "tenant_id", "subject_ref"):
        assert field in data
    assert data["event_id"].startswith("evt-")
    assert data["schema_version"] == 1


def test_envelope_rejects_claim_text_on_the_wire():
    with pytest.raises(ValueError, match="not allowed on the wire"):
        events.new_event(events.REVIEW_PREPARED, subject_ref="claim/FL-10428", correlation_id="r",
                         draft="Reviewed the June 9 clinic note")


def test_catalog_names_are_past_tense_dotted():
    for name in events.CATALOG:
        assert "." in name and name.rsplit(".", 1)[1].endswith("ed"), name
