"""The review card as the adjuster sees it: Elena's continuous replay through the card API (UI milestone).

Everything goes through what the card host does in the browser: open a widget instance, read the view model,
send widget tools/call actions with the correlation ID, and read the SSE card stream. Each view must match
`product-lines/_shared/widgets/review/view.schema.json` and pass the card UX lint for a demo tenant.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import httpx
import jsonschema
import pytest

from claims_core import card_lint

from .harness.capabilities import requires

CLAIM = "FL-10428"
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "product-lines/_shared/widgets/review/view.schema.json").read_text())

pytestmark = requires("card_view", "identity", "review_api", "demo_admin")


def _check(view: dict) -> dict:
    jsonschema.validate(view, SCHEMA)
    assert not card_lint.lint_view(view, demo_tenant=True), card_lint.lint_view(view, demo_tenant=True)
    return view


def _actions(view: dict) -> dict:
    return {a["key"]: a for a in view["actions"]}


def _call(stack, owner: str, run_id: str, correlation_id: str, name: str, **args) -> dict:
    if not name.startswith("card."):
        args["action_id"] = f"act-{uuid.uuid4().hex}"
    response = stack.as_persona("POST", f"/api/cards/{run_id}/tools/call", owner,
                                json={"correlation_id": correlation_id, "name": name, "arguments": args})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def card(stack):
    stack.reset()
    stack.scenario("continuous")
    owner = stack.owner_persona(CLAIM)
    run_id = stack.claim_state(CLAIM)["run"]["run_id"]
    response = stack.as_persona("POST", f"/api/cards/{run_id}/instances", owner,
                                json={"audience": "workbench", "display_mode": "fullscreen"})
    assert response.status_code == 200, response.text
    return {"owner": owner, "run_id": run_id, **response.json()}


def test_provisional_due_date_and_gated_approval(card):
    view = _check(card["view"])
    assert view["obligation"]["due"] == "2026-06-15"
    assert view["obligation"]["provisional"] is True
    assert "employer_payroll_pending" in view["obligation"]["blockers"]
    approve = _actions(view)["review.approve_note"]
    assert approve["enabled"] is False and approve["reason"] == "Confirm facts first"
    assert view["status"]["state"] == "ready" and view["status"]["tone"] == "warning"
    assert all("citation" in f for f in view["facts"]), "the workbench audience carries cited excerpts"
    assert card["widget_url"].startswith("http") and "/cards/workers_comp/first_payment/widget.html" in card["widget_url"]


def test_widget_origin_serves_the_pinned_template_with_its_csp(card):
    url = card["widget_url"].replace("localhost", "widgets") if "localhost" in card["widget_url"] else card["widget_url"]
    try:
        response = httpx.get(url, timeout=10)
    except httpx.HTTPError:
        pytest.skip("widget origin not reachable from the evals container")
    assert response.status_code == 200
    csp = response.headers["content-security-policy"]
    assert "connect-src 'none'" in csp and "frame-ancestors" in csp
    assert "FL-10428" not in response.text, "widget templates never carry claim data"


def test_actions_outside_the_correlation_are_refused(stack, card):
    other = stack.as_persona("POST", f"/api/cards/{card['run_id']}/tools/call", "achen",
                             json={"correlation_id": card["correlation_id"], "name": "card.get_view", "arguments": {}})
    assert other.status_code in (403, 404), "another user's correlation ID must not work"
    undeclared = stack.as_persona("POST", f"/api/cards/{card['run_id']}/tools/call", card["owner"],
                                  json={"correlation_id": card["correlation_id"], "name": "intake.confirm_match",
                                        "arguments": {"action_id": "act-00000000"}})
    assert undeclared.status_code == 403


def test_confirm_then_approve_through_the_widget_reaches_legacy(stack, card):
    run_id, cid, owner = card["run_id"], card["correlation_id"], card["owner"]
    view = card["view"]
    confirm = _actions(view)["review.confirm_fact"]
    result = _call(stack, owner, run_id, cid, "review.confirm_fact", **confirm["args"])
    assert not result["isError"], result
    stack.settle()
    view = _check(_call(stack, owner, run_id, cid, "card.get_view")["structuredContent"]["view"])
    approve = _actions(view)["review.approve_note"]
    assert approve["enabled"], approve
    assert view["obligation"]["provisional"] is False

    result = _call(stack, owner, run_id, cid, "review.approve_note", **approve["args"])
    assert not result["isError"], result
    assert result["structuredContent"]["view"]["status"]["state"] == "success"

    stale = _call(stack, owner, run_id, cid, "review.approve_note", **approve["args"])
    assert stale["isError"] and stale["structuredContent"]["error"] == "review_not_current"

    stack.settle()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        view = _call(stack, owner, run_id, cid, "card.get_view")["structuredContent"]["view"]
        if view["draft"]["status"] == "written":
            break
        time.sleep(1)
    _check(view)
    assert view["draft"]["status"] == "written" and "receipt" in view["status"]["message"]


def test_stream_pushes_the_view_and_resumes_by_version(stack, card):
    url = f"/api/cards/{card['run_id']}/stream"
    headers = stack.headers(card["owner"])
    first = None
    with stack.api.stream("GET", url, headers=headers, timeout=httpx.Timeout(10, read=10)) as response:
        assert response.status_code == 200
        event_id, event = None, None
        for line in response.iter_lines():
            if line.startswith("id: "):
                event_id = int(line[4:])
            elif line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event == "view":
                first = (event_id, json.loads(line[6:]))
                break
    assert first is not None
    version, data = first
    assert data["view"]["view_version"] == version == data["view_version"]
    _check(data["view"])

    seen = []
    resume = {**headers, "Last-Event-ID": str(version)}
    try:
        with stack.api.stream("GET", url, headers=resume, timeout=httpx.Timeout(10, read=2.5)) as response:
            for line in response.iter_lines():
                if line.startswith("event: "):
                    seen.append(line[7:])
    except httpx.ReadTimeout:
        pass
    assert "view" not in seen, "resuming at the current view_version sends nothing new"
