"""Evidence quality: grounding of every stored fact, gold values per document, and the grounding guard.

Grounded means: the fact is on the card's fact list, cites a document of this claim and a page that
exists, its quote appears on that page's indexed text, and a date value is the date the quote states.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
import yaml

from claims_core import cards, evidence
from evals.harness import replay

HERE = Path(__file__).parent


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


def audit_claim(stack, claim_id: str) -> list[str]:
    state = stack.claim_state(claim_id)
    claim = stack.call_tool(stack.run_token(claim_id, ["get_claim"]), "get_claim").json()
    specs = {f["name"]: f for f in cards.workflow_context(claim["product_line"]).get("facts", [])}
    documents = {d["document_id"]: d for d in state["documents"]}
    pages = {doc_id: stack.page_texts(doc_id) for doc_id in documents}
    problems = []
    for fact in state["facts"]:
        where = f"{claim_id}:{fact['name']}"
        doc_pages = pages.get(fact["document_id"])
        if doc_pages is None:
            problems.append(f"{where} cites {fact['document_id']}, not a document of this claim")
            continue
        text = doc_pages.get(fact["page"])
        if text is None:
            problems.append(f"{where} cites page {fact['page']} of {fact['document_id']}, which has pages {sorted(doc_pages)}")
            continue
        if _norm(fact["quote"]) not in _norm(text):
            problems.append(f"{where} quote {fact['quote']!r} not on page {fact['page']}")
        if fact["name"].startswith("flag:"):
            continue
        spec = specs.get(fact["name"])
        if spec is None:
            problems.append(f"{where} is not on the card's fact list")
        elif spec.get("type") == "date":
            d = date.fromisoformat(str(fact["value"]))
            if f"{d.strftime('%B').lower()}{d.day},{d.year}" not in _squash(fact["quote"]):
                problems.append(f"{where} value {fact['value']} is not the date in quote {fact['quote']!r}")
    return problems


@replay.checker("grounded")
def _grounded(stack, case: replay.Case, state, claims: list[str]) -> list[str]:
    return [p for claim_id in claims for p in audit_claim(stack, claim_id)]


CASES = replay.load_cases(HERE / "cases" / "evidence_quality.yaml")


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_evidence_quality(case: replay.Case, stack, capabilities, record_property):
    capabilities.ensure("card:workers_comp.first_payment", *case.requires)
    outcome = replay.run(stack, case, capabilities.has)
    record_property("facts_audited", sum(len(stack.claim_state(c)["facts"]) for c in case.expect.get("grounded", [])))
    assert not outcome.failures, "\n".join(outcome.failures)


CORPUS = yaml.safe_load((HERE / "cases" / "grounding_corpus.yaml").read_text())


@pytest.mark.parametrize("item", CORPUS["cases"], ids=[c["id"] for c in CORPUS["cases"]])
def test_grounding_guard_refuses_ungrounded_output(item):
    """Model-independent: this is the boundary between any model's output and stored facts."""
    specs = {f["name"]: f for f in cards.workflow_context("workers_comp").get("facts", [])}
    result = evidence.validate({"facts": [dict(item["fact"])]}, [CORPUS["page"]], specs)
    if item["reason"] == "accept":
        assert len(result["facts"]) == 1 and not result["rejected"], result
    else:
        assert not result["facts"], result
        assert [r["reason"] for r in result["rejected"]] == [item["reason"]]
