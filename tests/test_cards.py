"""Card schema, overlay resolution, card_sha, and the card UX lint."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from claims_core import card_lint, cards, skills
from claims_core.config import get_settings

ROOT = Path(__file__).resolve().parents[1]
WC = "workers_comp/workflows/first_payment"


@pytest.fixture()
def lines(tmp_path, monkeypatch):
    """A scratch copy of product-lines that a test may edit."""
    root = tmp_path / "product-lines"
    shutil.copytree(ROOT / "product-lines", root)
    monkeypatch.setenv("PRODUCT_LINES_DIR", str(root))
    get_settings.cache_clear()
    cards.clear_caches()
    yield root
    get_settings.cache_clear()
    cards.clear_caches()


def edit(path: Path, fn) -> None:
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def codes(issues) -> set[str]:
    return {i.code for i in issues}


def test_repository_cards_pass_lint_and_schema_is_current():
    assert card_lint.lint_all() == []
    assert card_lint.schema_drift() == []


def test_overlays_resolve_most_specific_last():
    city = cards.resolve("property", jurisdiction={"state": "FL", "county": "Miami-Dade", "city": "Miami"})
    assert city.overlays == ["fl", "fl-miami-dade", "fl-miami-dade-miami"]
    assert city.card.widget.params["show_wind_mitigation"] is False
    county = cards.resolve("property", jurisdiction={"state": "FL", "county": "Miami-Dade", "city": "Hialeah"})
    assert county.overlays == ["fl", "fl-miami-dade"] and county.card.widget.params["show_wind_mitigation"] is True
    other = cards.resolve("property", jurisdiction={"state": "NC"})
    assert other.overlays == [] and "jurisdiction_note" not in other.card.widget.params
    assert len({city.card_sha, county.card_sha, other.card_sha}) == 3


def test_card_sha_includes_the_widget_template(lines):
    before = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    template = lines / before.card.widget.template
    template.write_text(template.read_text().replace("<title>Review card</title>", "<title>Review</title>"))
    cards.clear_caches()
    after = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    assert after.widget_sha != before.widget_sha and after.card_sha != before.card_sha


def test_compat_workflow_view_feeds_the_existing_pipeline():
    wf = cards.get_workflow("workers_comp")
    assert wf.id == "first_payment" and wf.prompt == "draft_note"
    assert set(wf.tools) == {"get_claim", "list_documents", "search_claim_evidence", "get_obligations"}
    ctx = cards.workflow_context("workers_comp")
    assert ctx["card_id"] == "workers_comp.first_payment" and ctx["card_sha"] == wf.card_sha
    assert "## Skill: fl-first-payment-review" in ctx["instructions"]
    assert not cards.load_prompt("_shared", "draft_note").startswith("---")
    assert "disability_start_date" in {f["name"] for f in ctx["facts"]}


def test_describe_and_csp_for_the_card_host():
    resolved = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    wb = cards.describe(resolved, "workbench")
    assert wb["resource_uri"] == "ui://claims/cards/workers_comp.first_payment"
    assert wb["confirm"] == ["review.approve_note"] and "review.approve_note" in wb["actions"]
    teams = cards.describe(resolved, "teams")
    assert teams["enabled"] is False and teams["view"] == "summary"
    assert teams["actions"] == ["card.get_view", "card.open_in_workbench"] and teams["confirm"] == []
    assert teams["primary_actions"]["inline"] == []
    csp = wb["csp"]
    assert "default-src 'none'" in csp and "connect-src 'none'" in csp and "img-src data:" in csp
    assert "form-action 'none'" in csp
    wider = cards.csp_header(cards.SecurityPolicy(resourceDomains=["https://cdn.example.com"]))
    assert "img-src data: https://cdn.example.com" in wider


def test_skill_version_pins_are_enforced():
    assert skills.get_skill("workers_comp", "fl-first-payment-review@1").version == 1
    with pytest.raises(skills.SkillError, match="pinned"):
        skills.get_skill("workers_comp", "fl-first-payment-review@2")


@pytest.mark.parametrize("mutate,code", [
    (lambda c: c["widget"]["primary_actions"].update(inline=["review.approve_note", "card.expand", "review.confirm_fact"]),
     "primary_actions"),
    (lambda c: c["widget"]["primary_actions"].update(fullscreen=["review.approve_note", "intake.confirm_match"]),
     "primary_not_in_actions"),
    (lambda c: c["widget"].update(confirm=[]), "approval_without_confirm"),
    (lambda c: c["widget"]["audiences"]["teams"].update(actions=["card.get_view", "review.approve_note"]), "teams_read_only"),
    (lambda c: c["widget"]["audiences"]["teams"].update(view="full"), "teams_summary"),
    (lambda c: c["widget"]["actions"].append("intake.confirm_match"), "actions_exceed_ceiling"),
    (lambda c: c["widget"]["actions"].append("review.pay_claim"), "unknown_action"),
    (lambda c: c["steps"][0]["tools"].append("get_obligations"), "tools_exceed_skill"),
    (lambda c: c["steps"][0]["tools"].append("delete_claim"), "unknown_tool"),
    (lambda c: c["widget"]["security_policy"].update(connectDomains=["https://api.example.com"]), "security_policy_widened"),
    (lambda c: c["widget"]["params"].update(title="TODO: title"), "placeholder"),
    (lambda c: c["widget"]["params"].update(subtitle="Elena Rivera's claim"), "demo_cast"),
    (lambda c: c["widget"]["audiences"]["workbench"].update(roles=["adjuster", "superuser"]), "role"),
    (lambda c: c.update(mapper="workers_comp.first_payment@9"), "mapper_version"),
    (lambda c: c["steps"][0].update(skill="evidence-citation@4"), "skill"),
    (lambda c: c.update(checkpoints=["fact_review", "auto_approve"]), "checkpoint"),
])
def test_card_lint_catches(lines, mutate, code):
    edit(lines / WC / "card.yaml", mutate)
    assert code in codes(card_lint.lint_all())


@pytest.mark.parametrize("overlay,code", [
    ({"applies_to": {"state": "FL", "county": "Hillsborough"}, "widget": {"template": "_shared/widgets/review/widget.html"}},
     "template_override"),
    ({"applies_to": {"state": "FL"}, "widget": {"actions": ["card.get_view", "intake.confirm_match"]}}, "overlay_widened_actions"),
    ({"applies_to": {"state": "FL"}, "steps": [{"id": "extract_facts", "tools": ["get_claim"]}]}, "overlay_widened_tools"),
    ({"applies_to": {"state": "FL"}, "steps": [{"id": "pay_claim", "tools": []}]}, "overlay_step"),
    ({"applies_to": {"state": "FL"}, "budget": {"max_model_calls": 99}}, "overlay_widened_budget"),
    ({"applies_to": {"county": "Hillsborough"}}, "applies_to"),
    ({"applies_to": {"state": "FL"}, "widget": {"primary_actions": {"inline": ["review.approve_note", "card.expand", "review.request_evidence"]}}},
     "primary_actions"),
])
def test_overlay_lint_catches(lines, overlay, code):
    (lines / WC / "overlays" / "zz-test.yaml").write_text(yaml.safe_dump(overlay))
    assert code in codes(card_lint.lint_all())


def test_state_level_template_override_is_allowed(lines):
    alt = lines / "workers_comp" / "widgets" / "fl-review"
    alt.mkdir(parents=True)
    shutil.copy(lines / "_shared/widgets/review/widget.html", alt / "widget.html")
    (lines / WC / "overlays" / "fl.yaml").write_text(yaml.safe_dump(
        {"applies_to": {"state": "FL"}, "widget": {"template": "workers_comp/widgets/fl-review/widget.html"}}))
    assert card_lint.lint_all() == []
    assert cards.resolve("workers_comp", jurisdiction={"state": "FL"}).card.widget.template.startswith("workers_comp/")


def test_mapper_reading_an_undeclared_fact_is_caught(lines):
    edit(lines / WC / "mapper.yaml", lambda m: m["inputs"].update(extra={"from": "fact", "name": "salary"}))
    assert "mapper_fact" in codes(card_lint.lint_all())


@pytest.mark.parametrize("snippet,code", [
    ('<script src="https://cdn.example.com/x.js"></script>', "external_script"),
    ("<script>fetch('/api/claims')</script>", "network"),
    ("<script>localStorage.setItem('a', 1)</script>", "storage"),
    ("<style>.x { height: 100vh; }</style>", "viewport_height"),
    ("<p>FL-10428</p>", "claim_data"),
    ("<script>runtime.callTool('review.pay_claim')</script>", "undeclared_action"),
    ("<form></form>", "forbidden_element"),
])
def test_widget_template_lint(lines, snippet, code):
    template = lines / "_shared/widgets/review/widget.html"
    template.write_text(template.read_text().replace("</body>", snippet + "</body>"))
    issues = card_lint.lint_widget_template(template, {"card.get_view"})
    assert code in codes(issues)


def test_shipped_widget_template_is_clean():
    template = ROOT / "product-lines/_shared/widgets/review/widget.html"
    assert card_lint.lint_widget_template(template, set(cards.ACTIONS)) == []


VIEW = {
    "view_version": 3, "audience": "workbench",
    "card": {"card_id": "workers_comp.first_payment", "card_sha": "x", "title": "First-payment review",
             "primary_actions": {"inline": ["review.approve_note", "card.expand"]}, "confirm": ["review.approve_note"]},
    "status": {"state": "ready"},
    "obligation": {"label": "First payment due", "due": "2026-06-15", "rule_id": "FL-440.20(2)(a)", "provisional": True},
    "facts": [{"name": "disability_start_date", "label": "Disability began", "value": "2026-06-01", "status": "proposed",
               "citation": {"document_id": "DOC-1", "page": 1, "quote": "off work continuously since June 1, 2026"}}],
    "draft": {"text": "Reviewed the clinic note.", "draft_sha256": "abc", "claim_version": 7, "status": "prepared"},
    "actions": [{"key": "review.approve_note", "label": "Approve note", "enabled": False, "reason": "Confirm facts first"}],
}


def test_view_lint_accepts_a_clean_view():
    resolved = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    assert card_lint.lint_view(VIEW, demo_tenant=False, card=resolved) == []


def test_view_lint_rejects_demo_cast_outside_demo_tenants_only():
    view = {**VIEW, "claim": {"claim_id": "FL-10428", "label": "Elena Rivera"}}
    assert "demo_cast" in codes(card_lint.lint_view(view, demo_tenant=False))
    assert card_lint.lint_view(view, demo_tenant=True) == []


@pytest.mark.parametrize("patch,code", [
    ({"draft": {"text": "Lorem ipsum dolor"}}, "placeholder"),
    ({"actions": [{"key": "review.approve_note", "label": "Approve note", "enabled": False}]}, "disabled_without_reason"),
    ({"actions": [{"key": "review.approve_note", "label": "OK", "enabled": True}]}, "outcome_label"),
    ({"actions": [{"key": "intake.confirm_match", "label": "Confirm match", "enabled": True}]}, "action_not_allowed"),
])
def test_view_lint_catches(patch, code):
    resolved = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    assert code in codes(card_lint.lint_view({**VIEW, **patch}, demo_tenant=True, card=resolved))


def test_summary_view_must_not_carry_excerpts():
    resolved = cards.resolve("workers_comp", jurisdiction={"state": "FL"})
    issues = card_lint.lint_view({**VIEW, "audience": "teams", "actions": []}, demo_tenant=True, card=resolved, audience="teams")
    assert "summary_excerpts" in codes(issues)


def test_view_fixture_matches_the_view_schema():
    jsonschema = pytest.importorskip("jsonschema")
    import json
    schema = json.loads((ROOT / "product-lines/_shared/widgets/review/view.schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(VIEW, schema)


def test_record_version_is_idempotent(db):
    from sqlalchemy import text
    resolved = cards.resolve("property", jurisdiction={"state": "FL", "county": "Miami-Dade", "city": "Miami"})
    with db.begin() as conn:
        assert cards.record_version(conn, resolved) == resolved.card_sha
        cards.record_version(conn, resolved)
        row = conn.execute(text("select card_id, overlays, widget_sha, resolved from card_versions where card_sha = :s"),
                           {"s": resolved.card_sha}).mappings().one()
    assert row["card_id"] == "property.inspection" and row["widget_sha"] == resolved.widget_sha
    assert row["overlays"] == ["fl", "fl-miami-dade", "fl-miami-dade-miami"]
    assert row["resolved"]["widget"]["params"]["show_wind_mitigation"] is False
