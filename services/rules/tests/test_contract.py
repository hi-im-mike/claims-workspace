"""Run the published contract fixtures through the HTTP API. Any replacement engine must pass these."""
import json

import pytest
import yaml
from fastapi.testclient import TestClient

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


def test_publish_requires_compliance_role(client):
    pack = client.get("/packs/flood/2026.06.1").json()["pack"]
    pack["pack_version"] = "2026.07.0"
    assert client.post("/packs/publish", json=pack, headers={"X-Role": "adjuster"}).status_code == 403
    published = client.post("/packs/publish", json=pack, headers={"X-Role": "compliance", "X-Actor": "qa-1"})
    assert published.status_code == 200 and published.json()["published_by"] == "qa-1"


def test_published_version_is_immutable(client):
    pack = client.get("/packs/flood/2026.06.1").json()["pack"]
    pack["description"] = "tampered"
    response = client.post("/packs/publish", json=pack, headers={"X-Role": "compliance"})
    assert response.status_code == 409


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
