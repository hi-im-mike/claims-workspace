"""Golden fixtures for every product-line pack: mapper -> rules engine, and runtime skills on the offline stub."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest
import yaml

from claims_core import cards, evidence, mappers, skills
from claims_core.models import PRODUCT_LINES, Claim, Document, Jurisdiction

ROOT = Path(__file__).resolve().parents[1]
MAPPER_FIXTURES = sorted((ROOT / "product-lines").glob("*/workflows/*/fixtures/*.yaml"))


def _rules_engine():
    pytest.importorskip("jsonschema")
    sys.path.insert(0, str(ROOT / "services" / "rules"))
    from rules_engine import engine, model, store
    packs = {p.product_line: p for p in store.load_yaml_packs(ROOT / "product-lines")}
    return engine, model, packs


def _claim(spec: dict, product_line: str) -> Claim:
    return Claim(product_line=product_line, client_id="client-sunbelt", claimant="Fixture Claimant", status="open",
                 adjuster="Fixture Adjuster", team="Southeast", claim_version=spec.get("claim_version", 1),
                 claim_id=spec["claim_id"], jurisdiction=Jurisdiction(**spec.get("jurisdiction", {})),
                 loss_date=spec.get("loss_date"), notice_date=spec.get("notice_date"))


def _fact(raw: dict) -> dict:
    return {"fact_id": f"f-{raw['name']}", "status": "proposed", "source": "model", "document_id": "DOC-FIXTURE",
            "page": 1, "quote": "fixture", **raw}


def test_every_line_of_business_has_a_live_card():
    assert set(cards.load_cards()) == set(PRODUCT_LINES)
    for pl in PRODUCT_LINES:
        wf = cards.get_workflow(pl)
        assert wf.card_id == f"{pl}.{wf.id}" and wf.card_sha and wf.facts
        assert mappers.load(pl, wf.id) is not None, f"{pl} has no mapper"


def test_every_mapper_has_golden_fixtures():
    covered = {p.parents[3].name for p in MAPPER_FIXTURES}
    assert covered == set(PRODUCT_LINES)


@pytest.mark.parametrize("path", MAPPER_FIXTURES, ids=lambda p: f"{p.parents[3].name}/{p.stem}")
def test_mapper_fixture(path: Path):
    fx = yaml.safe_load(path.read_text())
    product_line, workflow = path.parents[3].name, path.parents[1].name
    mapper = mappers.load(product_line, workflow)
    claim = _claim(fx["claim"], product_line)
    docs = [Document(document_id=f"DOC-{i}", claim_id=claim.claim_id, doc_type=t, filename="f.pdf", claim_version=1)
            for i, t in enumerate(fx.get("documents", []))]
    out = mappers.apply(mapper, claim, docs, [_fact(f) for f in fx.get("facts", [])])
    expect = fx["expect"]
    for name, value in expect.get("inputs", {}).items():
        assert out["inputs"][name] == value, name
    assert sorted(out["missing"]) == sorted(expect.get("missing", []))
    assert out["provisional"] is expect.get("provisional", True)
    assert sorted(c["field"] for c in out["conflicts"]) == sorted(expect.get("conflicts", []))

    if "result" in expect:
        engine, model, packs = _rules_engine()
        request = model.EvaluateRequest(product_line=product_line, jurisdiction=claim.jurisdiction.model_dump(),
                                        workflow=workflow, facts=out["inputs"],
                                        as_of=date.fromisoformat(str(fx.get("as_of", "2026-06-09"))))
        result = engine.evaluate(packs[product_line], request)["result"]
        for key, value in expect["result"].items():
            if key in ("needs", "blockers", "labels"):
                assert set(value) <= set(result[key]), (key, result[key])
            else:
                assert result.get(key) == value, (key, result)


SKILL_FIXTURES = [(s, f) for s in skills.all_skills() for f in s.fixtures]


def test_every_skill_has_fixtures():
    assert all(s.fixtures for s in skills.all_skills())


@pytest.mark.parametrize("skill,path", SKILL_FIXTURES, ids=lambda v: Path(v).stem if isinstance(v, str) else v.name)
def test_skill_fixture_on_offline_stub(skill: skills.Skill, path: str, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")
    from claims_adapters.ai.offline import HANDLERS
    fx = skills.load_fixture(path)
    expect = fx["expect"]
    if skill.task == "extract_facts":
        product_line, _, workflow = fx["card"].partition(".")
        ctx = cards.workflow_context(product_line, workflow)
        pages = [{"document_id": p.get("document_id", "DOC-FIXTURE"), "page": p.get("page", 1), "text": p["text"]}
                 for p in fx["pages"]]
        result = evidence.extract(pages, ctx)
        got = {f["name"]: f["value"] for f in result["facts"]}
        for name, value in expect.get("facts", {}).items():
            assert got.get(name) == value, (name, got)
        for name in expect.get("absent", []):
            assert name not in got
        assert sorted(f["flag"] for f in result["flags"]) == sorted(expect.get("flags", []))
        assert result["rejected"] == []
    else:
        output = HANDLERS[skill.task](fx["context"])
        schema = skills.output_schema(skill)
        assert schema and set(schema["required"]) <= set(output)
        text = output["draft"]
        for needle in expect.get("contains", []):
            assert needle in text, (needle, text)
        for needle in expect.get("not_contains", []):
            assert needle not in text, (needle, text)


def test_skill_output_schemas_are_valid_json_schema():
    jsonschema = pytest.importorskip("jsonschema")
    for skill in skills.all_skills():
        schema = skills.output_schema(skill)
        assert schema is not None, skill.ref
        jsonschema.Draft202012Validator.check_schema(schema)


def test_registry_lists_every_skill_and_prompt():
    reg = skills.registry()
    refs = {s["ref"] for s in reg["skills"]}
    assert "evidence-citation@1" in refs and "property-inspection-review@1" in refs
    assert {p["ref"] for p in reg["prompts"]} >= {"draft_note@1", "extract_facts@1", "system_policy@1"}
    assert json.dumps(reg)
