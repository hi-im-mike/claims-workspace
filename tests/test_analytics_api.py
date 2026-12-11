"""Department scorecard API: only signed-in principals with an analytics role, scoped by team."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

PERIOD = date(2026, 6, 15)
KPIS = [
    {"metric": "claims_open", "dimension": "all", "dim_value": "all", "value": 9},
    {"metric": "claims_open", "dimension": "team", "dim_value": "Gulf", "value": 1},
    {"metric": "claims_open", "dimension": "team", "dim_value": "Southeast", "value": 8},
    {"metric": "first_payments_due", "dimension": "all", "dim_value": "all", "value": 1},
    {"metric": "first_payments_due", "dimension": "team", "dim_value": "Southeast", "value": 1},
]


def _fake_rows(sql: str, **params) -> list[dict]:
    if "scorecard_snapshots" in sql:
        return [{"period_end": PERIOD, "run_id": "etl-2026-06-15", "due": 1, "on_time": 0, "on_time_rate": 0.0,
                 "claims_open": 9, "published_at": None}]
    if "etl.runs" in sql:
        return [{"run_id": "etl-2026-06-15", "source_through": PERIOD, "status": "published"}]
    team = params.get("team")
    if "metric, dimension" in sql:
        return [k for k in KPIS if team is None or (k["dimension"] == "team" and k["dim_value"] == team)]
    dim = params["dim"]
    return [{"period_end": PERIOD, "dim_value": k["dim_value"], "value": k["value"]} for k in KPIS
            if k["metric"] == params["m"] and k["dimension"] == dim and (team is None or k["dim_value"] == team)]


@pytest.fixture()
def client(monkeypatch):
    from workbench_api.app import app
    from workbench_api.routes import analytics

    monkeypatch.setattr(analytics, "_rows", _fake_rows)
    return TestClient(app)


def _login(client, subject):
    r = client.post("/api/auth/dev/login", json={"subject": subject})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


PATHS = ("/api/analytics/scorecard", "/api/analytics/kpis/claims_open", "/api/analytics/refreshes")


@pytest.mark.parametrize("path", PATHS)
def test_requires_a_session(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer junk"}).status_code == 401
    assert client.get(path, headers={"X-Dev-Role": "department_head"}).status_code == 401


@pytest.mark.parametrize("path", PATHS)
def test_adjusters_are_refused(client, path):
    assert client.get(path, headers=_login(client, "jlee")).status_code == 403


@pytest.mark.parametrize("subject", ["sortiz", "qharper", "pnguyen"])
def test_department_head_compliance_and_platform_see_every_team(client, subject):
    headers = _login(client, subject)
    body = client.get("/api/analytics/scorecard", headers=headers).json()
    assert body["scope"] == {"team": "all"} and set(body["by_team"]) == {"Gulf", "Southeast"}
    assert body["kpis"]["claims_open"] == 9 and body["snapshot"]["due"] == 1
    assert client.get("/api/analytics/kpis/claims_open", headers=headers).json()["scope"] == "all"
    assert client.get("/api/analytics/refreshes", headers=headers).status_code == 200


def test_supervisor_sees_only_their_team(client):
    headers = _login(client, "mpatel")
    body = client.get("/api/analytics/scorecard", headers=headers).json()
    assert body["scope"] == {"team": "Southeast"} and set(body["by_team"]) == {"Southeast"}
    assert body["kpis"]["claims_open"] == 8 and body["snapshot"]["claims_open"] == 8
    series = client.get("/api/analytics/kpis/claims_open", headers=headers).json()
    assert series["scope"] == "Southeast" and [p["value"] for p in series["series"]] == [8.0]
    assert client.get("/api/analytics/refreshes", headers=headers).status_code == 403


@pytest.mark.stack
def test_department_head_reads_the_real_warehouse(db):
    from warehouse_etl import pipeline
    from workbench_api.app import app

    try:
        pipeline.ensure_schema()
    except Exception:
        pytest.skip("warehouse database not available (run inside the compose stack)")
    pipeline.run(date(2026, 6, 8))
    client = TestClient(app)
    body = client.get("/api/analytics/scorecard?period_end=2026-06-08", headers=_login(client, "sortiz")).json()
    assert body["source_through"] == "2026-06-08" and body["kpis"]["claims_open"] > 0
