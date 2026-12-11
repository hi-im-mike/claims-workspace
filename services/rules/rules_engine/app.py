"""Rules engine HTTP API. The contract in contract/ is what any replacement must satisfy."""
from __future__ import annotations

from typing import Any

import yaml
from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel, ValidationError

from .engine import PackError, evaluate, validate_pack
from .model import EvaluateRequest, Pack
from .store import PublishConflict, from_env

app = FastAPI(title="Claims Rules Engine", version="1.0.0",
              description="Jurisdiction-layered (product line > state > county > city), chained, versioned rules.")
store = from_env()
store.bootstrap()


def _parse_pack(body: Any) -> Pack:
    try:
        data = yaml.safe_load(body) if isinstance(body, str) else body
        return Pack.model_validate(data)
    except (ValidationError, yaml.YAMLError) as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "packs": len(store.published)}


@app.post("/evaluate")
def evaluate_endpoint(request: EvaluateRequest) -> dict:
    pack = store.active(request.product_line, request.as_of)
    if pack is None:
        raise HTTPException(404, {"error": "no_active_pack", "product_line": request.product_line})
    return evaluate(pack, request)


class Fixture(BaseModel):
    name: str
    request: EvaluateRequest
    expected: dict[str, Any] = {}
    expect_error: str | None = None


@app.post("/replay")
def replay(fixtures: list[Fixture]) -> dict:
    results = []
    for fx in fixtures:
        pack = store.active(fx.request.product_line, fx.request.as_of)
        if pack is None:
            results.append({"name": fx.name, "passed": False, "diffs": [{"error": "no_active_pack"}]})
            continue
        actual = evaluate(pack, fx.request)
        diffs = compare(fx.expected, actual)
        results.append({"name": fx.name, "passed": not diffs, "diffs": diffs,
                        "rule_versions": actual["rule_versions"], "pack_sha256": pack.sha256})
    return {"passed": all(r["passed"] for r in results), "results": results}


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[dict[str, Any]]:
    """Expected is a subset of the response. `result` keys compare directly; `outcomes` by rule key."""
    diffs = []
    for key, want in (expected.get("result") or {}).items():
        got = actual["result"].get(key)
        if got != want:
            diffs.append({"path": f"result.{key}", "expected": want, "actual": got})
    by_key = {o["key"]: o for o in actual["outcomes"]}
    for rule_key, want in (expected.get("outcomes") or {}).items():
        got = by_key.get(rule_key)
        if want is None:
            if got is not None:
                diffs.append({"path": f"outcomes.{rule_key}", "expected": None, "actual": got["outcome"]})
            continue
        if got is None:
            diffs.append({"path": f"outcomes.{rule_key}", "expected": want, "actual": None})
            continue
        for field, value in (want if isinstance(want, dict) else {"outcome": want}).items():
            if got.get(field) != value:
                diffs.append({"path": f"outcomes.{rule_key}.{field}", "expected": value, "actual": got.get(field)})
    by_rule = {o["rule_id"]: o for o in actual["outcomes"]}
    for rule_id, want in (expected.get("outcomes_by_rule") or {}).items():
        got = by_rule.get(rule_id)
        if got is None:
            diffs.append({"path": f"outcomes_by_rule.{rule_id}", "expected": want, "actual": None})
            continue
        for field, value in (want if isinstance(want, dict) else {"outcome": want}).items():
            if got.get(field) != value:
                diffs.append({"path": f"outcomes_by_rule.{rule_id}.{field}", "expected": value, "actual": got.get(field)})
    for rule_ref in expected.get("rule_versions_include", []):
        if rule_ref not in actual["rule_versions"]:
            diffs.append({"path": "rule_versions", "expected": rule_ref, "actual": actual["rule_versions"]})
    for rule_ref in expected.get("rule_versions_exclude", []):
        if rule_ref in actual["rule_versions"]:
            diffs.append({"path": "rule_versions", "expected_absent": rule_ref})
    return diffs


@app.post("/packs/validate")
def validate(body: Any = Body(...)) -> dict:
    pack = _parse_pack(body)
    try:
        validate_pack(pack)
    except PackError as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc
    return {"valid": True, "sha256": pack.sha256, "rules": len(pack.rules)}


@app.post("/packs/publish")
def publish(body: Any = Body(...), x_role: str | None = Header(None), x_actor: str | None = Header(None)) -> dict:
    if x_role != "compliance":
        raise HTTPException(403, {"error": "publishing requires the compliance role"})
    pack = _parse_pack(body)
    try:
        record = store.publish(pack, published_by=x_actor or "compliance")
    except PackError as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc
    except PublishConflict as exc:
        raise HTTPException(409, {"error": "version_conflict", "detail": str(exc)}) from exc
    return {k: v for k, v in record.items() if k != "pack"}


@app.get("/packs")
def list_packs() -> list[dict]:
    return store.list()


@app.get("/packs/{product_line}/{version}")
def get_pack(product_line: str, version: str) -> dict:
    record = store.get(product_line, version)
    if not record:
        raise HTTPException(404)
    return {"sha256": record["sha256"], "published_by": record["published_by"],
            "pack": record["pack"].model_dump(mode="json", by_alias=True)}
