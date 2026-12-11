"""Change sets: the only way a new rule_pack_version gets published.

submit (gate runs) -> author sign-off + compliance approval by a different person -> publish (gate re-runs,
signed record, rule_pack.published). Approvals bind the change set's content hash, so any edit means a new
change set. Rollback is a new change set that republishes an earlier version's rules under a new
pack_version and effective date; nothing published is ever mutated.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timezone
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from .actors import Actor
from .gate import ChangeInput, run_gate
from .model import Pack
from .store import Store

AUTHOR_ROLES = {"platform", "compliance"}
APPROVER_ROLE = "compliance"


class ChangeSetError(Exception):
    def __init__(self, status: int, error: str, detail: str = ""):
        super().__init__(detail or error)
        self.status, self.error, self.detail = status, error, detail


class SubmitRequest(BaseModel):
    product_line: str
    title: str
    files: dict[str, str]
    acknowledged_overrides: list[str] = Field(default_factory=list)
    changelog: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    ai: dict[str, Any] | None = None
    source: Literal["ai_draft", "manual", "rollback"] = "manual"
    draft_id: str | None = None


class RollbackRequest(BaseModel):
    to_version: str
    pack_version: str
    effective_from: date


def content_sha256(product_line: str, files: dict[str, str], acknowledged: list[str]) -> str:
    body = json.dumps({"product_line": product_line, "files": files, "acknowledged_overrides": sorted(acknowledged)},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _actor(actor: Actor) -> dict[str, str]:
    return {"subject": actor.subject, "name": actor.name, "role": actor.role}


def _gate(store: Store, cs: dict[str, Any]) -> dict[str, Any]:
    return run_gate(ChangeInput(product_line=cs["product_line"], files=cs["files"],
                                acknowledged_overrides=cs["acknowledged_overrides"]), store)


def submit(store: Store, body: SubmitRequest, actor: Actor) -> dict[str, Any]:
    if actor.role not in AUTHOR_ROLES:
        raise ChangeSetError(403, "forbidden", f"role {actor.role!r} may not submit rule changes")
    cs: dict[str, Any] = {
        **body.model_dump(), "changeset_id": f"cs-{uuid.uuid4().hex[:12]}",
        "sha256": content_sha256(body.product_line, body.files, body.acknowledged_overrides),
        "requested_by": _actor(actor), "created_at": _now(), "approvals": [], "rejections": [], "published": None,
    }
    cs["gate"] = _gate(store, cs)
    cs["status"] = "awaiting_approval" if cs["gate"]["passed"] else "gate_failed"
    return store.save_changeset(cs)


def _load(store: Store, changeset_id: str) -> dict[str, Any]:
    cs = store.get_changeset(changeset_id)
    if cs is None:
        raise ChangeSetError(404, "not_found", changeset_id)
    return cs


def _bound(cs: dict[str, Any], actor: Actor) -> None:
    if actor.changeset_id != cs["changeset_id"] or actor.changeset_sha256 != cs["sha256"]:
        raise ChangeSetError(409, "stale_approval", "the assertion does not name this change set's current content")


def approved(cs: dict[str, Any]) -> bool:
    kinds = {a["kind"]: a["subject"] for a in cs["approvals"]}
    return "author" in kinds and "compliance" in kinds and kinds["author"] != kinds["compliance"]


def review(store: Store, changeset_id: str, actor: Actor, decision: Literal["approve", "reject"],
           comment: str = "") -> dict[str, Any]:
    with store.lock:
        cs = _load(store, changeset_id)
        _bound(cs, actor)
        if cs["status"] not in ("awaiting_approval", "approved"):
            raise ChangeSetError(409, "not_reviewable", f"change set is {cs['status']}")
        is_author = actor.subject == cs["requested_by"]["subject"]
        if not is_author and actor.role != APPROVER_ROLE:
            raise ChangeSetError(403, "forbidden", "only the author or a compliance approver may review")
        if decision == "reject":
            cs["rejections"].append({**_actor(actor), "comment": comment, "at": _now()})
            cs["status"] = "rejected"
            return store.save_changeset(cs)
        if any(a["subject"] == actor.subject for a in cs["approvals"]):
            return cs
        kind = "author" if is_author else "compliance"
        if any(a["kind"] == kind for a in cs["approvals"]):
            raise ChangeSetError(409, "already_approved", f"the {kind} approval is already recorded")
        cs["approvals"].append({**_actor(actor), "kind": kind, "changeset_sha256": cs["sha256"], "comment": comment,
                                "at": _now()})
        if approved(cs):
            cs["status"] = "approved"
        return store.save_changeset(cs)


def publish(store: Store, changeset_id: str, actor: Actor) -> dict[str, Any]:
    with store.lock:
        cs = _load(store, changeset_id)
        _bound(cs, actor)
        if cs["status"] != "approved" or not approved(cs):
            raise ChangeSetError(409, "not_approved", "publish needs the author's sign-off and a compliance approval"
                                 " from a different person")
        if actor.role != APPROVER_ROLE and actor.subject != cs["requested_by"]["subject"]:
            raise ChangeSetError(403, "forbidden", "only the author or a compliance approver may publish")
        gate = _gate(store, cs)
        if not gate["passed"]:
            cs["gate"] = gate
            store.save_changeset(cs)
            raise ChangeSetError(409, "gate_failed", "the gate no longer passes against what is published now")
        pack_path = next(p for p in cs["files"] if p.startswith("product-lines/") and "/rules/" in p)
        pack = Pack.model_validate(yaml.safe_load(cs["files"][pack_path]))
        approvals = [{k: a[k] for k in ("subject", "name", "role", "kind", "at")} for a in cs["approvals"]]
        entry = store.publish(pack, published_by=actor.subject, changeset=cs, approvals=approvals)
        cs.update(status="published", gate=gate, published=entry["record"])
        store.save_changeset(cs)
        return entry["record"]


def pack_yaml(pack: Pack) -> str:
    return yaml.safe_dump(pack.model_dump(mode="json", by_alias=True, exclude_defaults=True), sort_keys=False,
                          allow_unicode=True)


def rollback(store: Store, product_line: str, body: RollbackRequest, actor: Actor) -> dict[str, Any]:
    target = store.get(product_line, body.to_version)
    if target is None:
        raise ChangeSetError(404, "not_found", f"{product_line} {body.to_version} was never published")
    pack = target["pack"].model_copy(update={
        "pack_version": body.pack_version, "effective_from": body.effective_from, "effective_to": None,
        "description": f"Rollback to {body.to_version}. {target['pack'].description}".strip()})
    request = SubmitRequest(
        product_line=product_line, title=f"Roll back {product_line} to {body.to_version} from {body.effective_from}",
        files={store.pack_file(product_line): pack_yaml(pack)}, source="rollback",
        changelog=[f"Republishes the rules of {body.to_version} as {body.pack_version}, effective {body.effective_from}."],
        acknowledged_overrides=[r.id for r in pack.rules])
    return submit(store, request, actor)
