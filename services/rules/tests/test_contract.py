"""Run the published contract fixtures through the HTTP API. Any replacement engine must pass these."""
import json
import os
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from rules_engine.actors import mint

from .conftest import FIXTURES


@pytest.fixture(scope="module")
def client():
    from rules_engine.app import app
    return TestClient(app)


FIXTURE_FILES = sorted(FIXTURES.glob("*.json"))


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=[p.stem for p in FIXTURE_FILES])
def test_replay_fixtures(client, path):
    response = client.post("/replay", json=json.loads(path.read_text()))
    assert response.status_code == 200
    failures = [r for r in response.json()["results"] if not r["passed"]]
    assert not failures, json.dumps(failures, indent=2)


@pytest.mark.parametrize("name,needle", [("invalid_cycle", "cycle"), ("invalid_unknown_ref", "unknown rule keys")])
def test_invalid_packs_rejected(client, name, needle):
    body = json.loads(json.dumps(yaml.safe_load((FIXTURES / "packs" / f"{name}.yaml").read_text()), default=str))
    response = client.post("/packs/validate", json=body)
    assert response.status_code == 422
    assert needle in json.dumps(response.json())


def _assert(who: tuple[str, str], action: str, cs: dict | None = None) -> dict:
    return {"X-Actor-Assertion": mint(subject=who[0], name=who[0], role=who[1], action=action,
                                      changeset_id=cs and cs["changeset_id"], changeset_sha256=cs and cs["sha256"])}


def _flood_change(version: str, description: str = "") -> dict:
    pack = yaml.safe_load((Path(os.environ["RULES_PACKS_DIR"]) / "flood/rules/proof-of-loss.yaml").read_text())
    pack["pack_version"] = version
    pack["description"] += description
    return {"product_line": "flood", "title": f"flood {version}",
            "files": {"product-lines/flood/rules/proof-of-loss.yaml": yaml.safe_dump(pack)}}


def test_publish_needs_two_person_approval(client):
    author, approver = ("pnguyen", "platform"), ("qharper", "compliance")
    assert client.post("/packs/publish", json={"changeset_id": "cs-x"}, headers={"X-Role": "compliance"}).status_code == 401
    cs = client.post("/changesets", json=_flood_change("2026.07.0"), headers=_assert(author, "submit")).json()
    assert cs["status"] == "awaiting_approval", cs["gate"]["findings"]
    early = client.post("/packs/publish", json={"changeset_id": cs["changeset_id"]}, headers=_assert(approver, "publish", cs))
    assert early.status_code == 409
    for who in (author, approver):
        response = client.post(f"/changesets/{cs['changeset_id']}/approvals", json={"decision": "approve"},
                               headers=_assert(who, "approve", cs))
        assert response.status_code == 200
    published = client.post("/packs/publish", json={"changeset_id": cs["changeset_id"]},
                            headers=_assert(approver, "publish", cs))
    assert published.status_code == 200 and published.json()["published_by"] == "qharper"
    verified = client.get("/packs/flood/2026.07.0/verify").json()
    assert verified["signature_valid"] and verified["content_matches"]


def test_published_version_is_immutable(client):
    cs = client.post("/changesets", json=_flood_change("2026.06.1", " tampered"),
                     headers=_assert(("pnguyen", "platform"), "submit")).json()
    assert cs["status"] == "gate_failed"
    assert any("already published" in f["message"] for f in cs["gate"]["findings"])


def test_gate_dry_run_and_sandbox(client):
    report = client.post("/gate", json=_flood_change("2026.09.0")).json()
    assert report["passed"] and "changes" not in report["impact"]
    pack = yaml.safe_load(_flood_change("2026.09.0")["files"]["product-lines/flood/rules/proof-of-loss.yaml"])
    body = {"pack": json.loads(json.dumps(pack, default=str)), "request": {
        "product_line": "flood", "workflow": "proof_of_loss", "jurisdiction": {"state": "FL"},
        "facts": {"loss_date": "2026-06-01"}, "as_of": "2026-06-09"}}
    assert client.post("/sandbox/evaluate", json=body).status_code == 200


def test_evaluate_reports_versions_and_input_hash(client):
    body = json.loads((FIXTURES / "workers_comp_fl_first_payment.json").read_text())[0]["request"]
    a = client.post("/evaluate", json=body).json()
    b = client.post("/evaluate", json=body).json()
    assert a["inputs_sha256"] == b["inputs_sha256"]
    assert "FL-440.20(2)(a)@v1" in a["rule_versions"]
    assert a["pack"]["sha256"]


def test_unknown_product_line_is_404(client):
    body = {"product_line": "nope", "jurisdiction": {}, "workflow": "x", "facts": {}, "as_of": "2026-06-09"}
    assert client.post("/evaluate", json=body).status_code == 404


def test_invalid_inputs_schema_is_422(client):
    pack = {"product_line": "x", "pack_version": "1", "effective_from": "2026-01-01", "rules": [
        {"id": "A", "key": "a", "version": "v1", "inputs": {"type": "not-a-type"}}]}
    response = client.post("/packs/validate", json=pack)
    assert response.status_code == 422
    assert "invalid inputs schema" in json.dumps(response.json())
