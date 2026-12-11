import json

import pytest

from claims_adapters import factory
from claims_core import evidence
from claims_core.ports import ChatModelPort

SPECS = {"disability_start_date": {"name": "disability_start_date", "type": "date"},
         "off_work": {"name": "off_work", "type": "boolean"}}
PAGES = [{"document_id": "DOC-1", "page": 1, "text": "Work status: Off work.\nOff work since June 5, 2026."}]


def test_grounded_fact_is_accepted_and_coerced():
    out = evidence.validate({"facts": [{"name": "off_work", "value": "yes", "document_id": "DOC-1", "page": 1,
                                        "quote": "Work status: Off work"}]}, PAGES, SPECS)
    assert out["facts"][0]["value"] is True and not out["rejected"]


@pytest.mark.parametrize("fact,reason", [
    ({"name": "salary", "value": 1, "document_id": "DOC-1", "page": 1, "quote": "Off work"}, "not_in_fact_list"),
    ({"name": "off_work", "value": True, "document_id": "DOC-9", "page": 1, "quote": "Off work"}, "unknown_citation"),
    ({"name": "off_work", "value": True, "document_id": "DOC-1", "page": 1, "quote": "returned to full duty"}, "quote_not_found_on_page"),
    ({"name": "disability_start_date", "value": "soon", "document_id": "DOC-1", "page": 1, "quote": "Off work since June 5, 2026"}, "bad_value"),
])
def test_ungrounded_or_out_of_scope_facts_are_rejected(fact, reason):
    out = evidence.validate({"facts": [fact]}, PAGES, SPECS)
    assert out["facts"] == [] and out["rejected"][0]["reason"] == reason


def test_flags_must_quote_the_page():
    out = evidence.validate({"facts": [], "flags": [{"flag": "embedded_instructions", "document_id": "DOC-1", "page": 1,
                                                    "quote": "not on the page"}]}, PAGES, SPECS)
    assert out["flags"] == []


class Recorder(ChatModelPort):
    def __init__(self, replies):
        self.replies, self.tiers = list(replies), []

    def complete(self, messages, *, task, tier="medium", json_schema=None, context=None):
        self.tiers.append(tier)
        return self.replies.pop(0)


@pytest.fixture()
def fake_model(monkeypatch):
    def install(replies):
        model = Recorder(replies)
        monkeypatch.setattr(factory, "chat_model", lambda: model)
        return model
    return install


def test_validation_failure_escalates_once_to_large(fake_model):
    bad = json.dumps({"facts": [{"name": "off_work", "value": True, "document_id": "DOC-1", "page": 1, "quote": "invented"}]})
    good = json.dumps({"facts": [{"name": "off_work", "value": True, "document_id": "DOC-1", "page": 1, "quote": "Off work since"}]})
    model = fake_model([bad, good])
    out = evidence.extract(PAGES, {"facts": list(SPECS.values())})
    assert model.tiers == ["medium", "large"]
    assert out["tier"] == "large" and out["escalated_from"] == "medium" and out["facts"]


def test_clean_extraction_stays_on_medium(fake_model):
    good = json.dumps({"facts": [{"name": "off_work", "value": True, "document_id": "DOC-1", "page": 1, "quote": "Off work since"}]})
    model = fake_model([good])
    evidence.extract(PAGES, {"facts": list(SPECS.values())})
    assert model.tiers == ["medium"]


def test_non_json_output_escalates(fake_model):
    model = fake_model(["not json", json.dumps({"facts": []})])
    out = evidence.extract(PAGES, {"facts": list(SPECS.values())})
    assert model.tiers == ["medium", "large"] and out["facts"] == []
