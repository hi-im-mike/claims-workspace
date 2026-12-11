"""Rules engine HTTP API. The contract in contract/ is what any replacement must satisfy."""
from __future__ import annotations

from typing import Any, Literal

import yaml
from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel, ValidationError

from . import actors, changesets, signing
from .compare import compare
from .engine import PackError, evaluate, validate_pack
from .gate import ChangeInput, Fixture, run_gate, summary_for_agent
from .model import EvaluateRequest, Pack
from .store import from_env

app = FastAPI(title="Claims Rules Engine", version="1.1.0",
              description="Jurisdiction-layered (product line > state > county > city), chained, versioned rules,"
                          " with a deterministic publish gate and two-person approval.")
store = from_env()
store.bootstrap()


def _parse_pack(body: Any) -> Pack:
    try:
        data = yaml.safe_load(body) if isinstance(body, str) else body
        return Pack.model_validate(data)
    except (ValidationError, yaml.YAMLError) as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc


def _actor(token: str | None, action: str) -> actors.Actor:
    try:
        return actors.verify(token, action)
    except actors.InvalidAssertion as exc:
        raise HTTPException(401, {"error": "invalid_actor_assertion", "detail": str(exc)}) from exc


def _run(fn, *args):
    try:
        return fn(*args)
    except changesets.ChangeSetError as exc:
        raise HTTPException(exc.status, {"error": exc.error, "detail": exc.detail}) from exc


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "packs": len(store.published)}


@app.post("/evaluate")
def evaluate_endpoint(request: EvaluateRequest) -> dict:
    pack = store.active(request.product_line, request.as_of)
    if pack is None:
        raise HTTPException(404, {"error": "no_active_pack", "product_line": request.product_line})
    response = evaluate(pack, request)
    store.record_evaluation(request, pack, response["inputs_sha256"])
    return response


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


@app.post("/packs/validate")
def validate(body: Any = Body(...)) -> dict:
    pack = _parse_pack(body)
    try:
        validate_pack(pack)
    except PackError as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc
    return {"valid": True, "sha256": pack.sha256, "rules": len(pack.rules)}


class SandboxRequest(BaseModel):
    pack: Any
    request: EvaluateRequest


@app.post("/sandbox/evaluate")
def sandbox_evaluate(body: SandboxRequest) -> dict:
    """Evaluate a candidate pack that is not published. Nothing is stored or logged."""
    pack = _parse_pack(body.pack)
    try:
        validate_pack(pack)
    except PackError as exc:
        raise HTTPException(422, {"error": "invalid_pack", "detail": str(exc)}) from exc
    return evaluate(pack, body.request.model_copy(update={"product_line": pack.product_line}))


@app.post("/gate")
def gate(change: ChangeInput) -> dict:
    """Dry-run the publish gate. Logged-evaluation impact is reduced to counts; reviewers see detail on the change set."""
    return summary_for_agent(run_gate(change, store))


@app.post("/changesets")
def submit_changeset(body: changesets.SubmitRequest,
                     x_actor_assertion: str | None = Header(None)) -> dict:
    return _run(changesets.submit, store, body, _actor(x_actor_assertion, "submit"))


@app.get("/changesets")
def list_changesets(product_line: str | None = None) -> list[dict]:
    return [{k: c[k] for k in ("changeset_id", "product_line", "title", "status", "sha256", "requested_by",
                               "created_at", "source")}
            | {"gate_passed": c["gate"]["passed"], "approvals": [a["kind"] for a in c["approvals"]]}
            for c in store.list_changesets(product_line)]


@app.get("/changesets/{changeset_id}")
def get_changeset(changeset_id: str) -> dict:
    cs = store.get_changeset(changeset_id)
    if cs is None:
        raise HTTPException(404)
    return cs


class Review(BaseModel):
    decision: Literal["approve", "reject"] = "approve"
    comment: str = ""


@app.post("/changesets/{changeset_id}/approvals")
def review_changeset(changeset_id: str, body: Review, x_actor_assertion: str | None = Header(None)) -> dict:
    actor = _actor(x_actor_assertion, body.decision)
    return _run(changesets.review, store, changeset_id, actor, body.decision, body.comment)


class PublishRequest(BaseModel):
    changeset_id: str


@app.post("/packs/publish")
def publish(body: PublishRequest, x_actor_assertion: str | None = Header(None)) -> dict:
    return _run(changesets.publish, store, body.changeset_id, _actor(x_actor_assertion, "publish"))


@app.post("/packs/{product_line}/rollback")
def rollback(product_line: str, body: changesets.RollbackRequest,
             x_actor_assertion: str | None = Header(None)) -> dict:
    return _run(changesets.rollback, store, product_line, body, _actor(x_actor_assertion, "rollback"))


@app.get("/packs")
def list_packs() -> list[dict]:
    return store.list()


@app.get("/packs/{product_line}/{version}")
def get_pack(product_line: str, version: str) -> dict:
    record = store.get(product_line, version)
    if not record:
        raise HTTPException(404)
    return {"sha256": record["sha256"], "published_by": record["published_by"], "record": record.get("record"),
            "pack": record["pack"].model_dump(mode="json", by_alias=True),
            "compact": record["pack"].model_dump(mode="json", by_alias=True, exclude_defaults=True)}


@app.get("/packs/{product_line}/{version}/verify")
def verify_pack(product_line: str, version: str) -> dict:
    record = store.get(product_line, version)
    if not record:
        raise HTTPException(404)
    signed = record.get("record") or {}
    return {"product_line": product_line, "pack_version": version, "signature_valid": signing.verify(signed),
            "content_matches": signed.get("sha256") == record["pack"].sha256 == record["sha256"],
            "key_id": signed.get("key_id"), "changeset_id": signed.get("changeset_id"),
            "approvals": signed.get("approvals", [])}
