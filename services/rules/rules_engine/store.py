"""Pack storage. Authored packs come from YAML; published packs are immutable, content-addressed and signed.

Without RULES_DATABASE_URL, everything lives in memory (published packs are bootstrapped from the YAML on
startup). With it, published packs, change sets and the de-identified evaluation log are persisted, and
each publish writes `rule_pack.published` to the workbench outbox in the same transaction.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from . import signing
from .engine import validate_pack
from .model import EvaluateRequest, Pack

RULE_PACK_PUBLISHED = "rule_pack.published"
# Keys that could identify a person or claim never enter the evaluation log, whatever a caller sends.
IDENTIFYING = re.compile(r"(name|claimant|address|phone|email|ssn|dob|birth|claim_id|policy|member|note|text)", re.I)

SCHEMA = """
create table if not exists rule_packs (
    product_line text not null, pack_version text not null, sha256 text not null,
    pack jsonb not null, published_by text not null, published_at timestamptz not null default now(),
    primary key (product_line, pack_version));
alter table rule_packs add column if not exists effective_from date;
alter table rule_packs add column if not exists effective_to date;
alter table rule_packs add column if not exists changeset_id text;
alter table rule_packs add column if not exists record jsonb;
create table if not exists rule_changesets (
    changeset_id text primary key, product_line text not null, status text not null, sha256 text not null,
    requested_by text not null, body jsonb not null, created_at timestamptz not null default now(),
    updated_at timestamptz not null default now());
create table if not exists rule_evaluation_log (
    id bigserial primary key, product_line text not null, pack_version text not null, inputs_sha256 text not null,
    request jsonb not null, evaluated_at timestamptz not null default now());
create index if not exists rule_evaluation_log_recent on rule_evaluation_log (product_line, evaluated_at);
"""


class PublishConflict(ValueError):
    pass


def load_yaml_packs(root: Path) -> list[Pack]:
    packs: list[Pack] = []
    for path in sorted(root.glob("*/rules/*.yaml")):
        packs.append(Pack.model_validate(yaml.safe_load(path.read_text())))
    return packs


def deidentify(request: EvaluateRequest) -> EvaluateRequest:
    def keep(key: str, value: Any) -> bool:
        if IDENTIFYING.search(key):
            return False
        return isinstance(value, (bool, int, float)) or (isinstance(value, str) and len(value) <= 40)
    return request.model_copy(update={"facts": {k: v for k, v in request.facts.items() if keep(k, v)}})


def _event(record: dict[str, Any]) -> dict[str, Any]:
    pl, version = record["product_line"], record["pack_version"]
    return {
        "event_id": f"evt-{uuid.uuid4().hex[:20]}", "event_type": RULE_PACK_PUBLISHED, "schema_version": 1,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "correlation_id": record.get("changeset_id") or f"rule-pack:{pl}:{version}",
        "tenant_id": os.environ.get("TENANT_ID", "demo-client"), "subject_ref": f"rule_pack:{pl}:{version}",
        "payload": {"product_line": pl, "pack_version": version, "sha256": record["sha256"],
                    "effective_from": record["effective_from"], "effective_to": record["effective_to"],
                    "changeset_id": record.get("changeset_id")},
    }


class Store:
    def __init__(self, packs_dir: Path, database_url: str | None = None):
        self.packs_dir = packs_dir
        self.lock = threading.RLock()
        self.published: dict[tuple[str, str], dict[str, Any]] = {}
        self.changesets: dict[str, dict[str, Any]] = {}
        self.evaluations: deque[tuple[datetime, EvaluateRequest, str]] = deque(maxlen=5000)
        self.emitted: list[dict[str, Any]] = []
        self.dsn = database_url.replace("postgresql+psycopg://", "postgresql://") if database_url else None
        if self.dsn:
            self._load_db()

    def authored(self) -> list[Pack]:
        return load_yaml_packs(self.packs_dir)

    def bootstrap(self) -> None:
        """Publish any authored pack version not yet published (demo convenience)."""
        for pack in self.authored():
            validate_pack(pack)
            key = (pack.product_line, pack.pack_version)
            existing = self.published.get(key)
            if existing is None:
                self.publish(pack, published_by="system-bootstrap")
            elif existing["sha256"] != pack.sha256:
                existing["superseded_by_authored"] = pack.sha256

    def publish(self, pack: Pack, *, published_by: str, changeset: dict[str, Any] | None = None,
                approvals: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        validate_pack(pack)
        key = (pack.product_line, pack.pack_version)
        with self.lock:
            if key in self.published:
                if self.published[key]["sha256"] == pack.sha256:
                    return self.published[key]
                raise PublishConflict(f"{pack.product_line} {pack.pack_version} already published with different content")
            record = signing.sign({
                "product_line": pack.product_line, "pack_version": pack.pack_version, "sha256": pack.sha256,
                "effective_from": pack.effective_from.isoformat(),
                "effective_to": pack.effective_to.isoformat() if pack.effective_to else None,
                "changeset_id": changeset["changeset_id"] if changeset else None,
                "changeset_sha256": changeset["sha256"] if changeset else None,
                "approvals": approvals or [], "published_by": published_by,
                "published_at": datetime.now(timezone.utc).isoformat(),
            })
            entry = {"product_line": pack.product_line, "pack_version": pack.pack_version, "sha256": pack.sha256,
                     "published_by": published_by, "pack": pack, "record": record}
            event = _event(record)
            if self.dsn:
                self._save_published(entry, event)
            self.published[key] = entry
            self.emitted.append(event)
            return entry

    def published_packs(self, product_line: str) -> list[Pack]:
        return [r["pack"] for (pl, _), r in self.published.items() if pl == product_line]

    def active(self, product_line: str, on: date) -> Pack | None:
        candidates = [p for p in self.published_packs(product_line) if p.effective(on)]
        if not candidates:
            return None
        return sorted(candidates, key=lambda p: (p.effective_from, p.pack_version))[-1]

    def current(self, product_line: str) -> Pack | None:
        """The latest published pack, which a new change set is compared against."""
        packs = self.published_packs(product_line)
        return sorted(packs, key=lambda p: (p.effective_from, p.pack_version))[-1] if packs else None

    def get(self, product_line: str, version: str) -> dict[str, Any] | None:
        return self.published.get((product_line, version))

    def list(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in r.items() if k not in ("pack", "record")}
                | {"effective_from": r["pack"].effective_from.isoformat(),
                   "effective_to": r["pack"].effective_to.isoformat() if r["pack"].effective_to else None,
                   "rules": len(r["pack"].rules), "changeset_id": (r.get("record") or {}).get("changeset_id")}
                for r in self.published.values()]

    def pack_file(self, product_line: str) -> str:
        found = sorted((self.packs_dir / product_line / "rules").glob("*.yaml"))
        name = found[0].name if found else "pack.yaml"
        return f"product-lines/{product_line}/rules/{name}"

    # ---- evaluation log (impact-diff corpus) -------------------------------------------------------------
    def record_evaluation(self, request: EvaluateRequest, pack: Pack, inputs_sha256: str) -> None:
        clean = deidentify(request)
        now = datetime.now(timezone.utc)
        self.evaluations.append((now, clean, pack.pack_version))
        if self.dsn:
            try:
                with self._connect() as conn:
                    conn.execute("""insert into rule_evaluation_log (product_line, pack_version, inputs_sha256, request)
                                    values (%s, %s, %s, %s)""",
                                 (request.product_line, pack.pack_version, inputs_sha256, clean.model_dump_json()))
            except Exception as exc:  # the log feeds impact reports; it must never fail an evaluation
                print(json.dumps({"level": "warning", "msg": "evaluation log write failed", "error": type(exc).__name__}))

    def recent_evaluations(self, product_line: str, days: int) -> list[EvaluateRequest]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        if self.dsn:
            try:
                with self._connect() as conn:
                    rows = conn.execute("""select distinct on (inputs_sha256) request from rule_evaluation_log
                                           where product_line = %s and evaluated_at >= %s
                                           order by inputs_sha256, evaluated_at desc limit 2000""",
                                        (product_line, since)).fetchall()
                return [EvaluateRequest.model_validate(r[0]) for r in rows]
            except Exception:
                pass
        seen: dict[str, EvaluateRequest] = {}
        for at, request, _ in self.evaluations:
            if at >= since and request.product_line == product_line:
                seen[request.model_dump_json()] = request
        return list(seen.values())

    # ---- change sets ---------------------------------------------------------------------------------------
    def save_changeset(self, cs: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.changesets[cs["changeset_id"]] = cs
            if self.dsn:
                with self._connect() as conn:
                    conn.execute("""insert into rule_changesets (changeset_id, product_line, status, sha256, requested_by, body)
                                    values (%s, %s, %s, %s, %s, %s)
                                    on conflict (changeset_id) do update set status = excluded.status,
                                        body = excluded.body, updated_at = now()""",
                                 (cs["changeset_id"], cs["product_line"], cs["status"], cs["sha256"],
                                  cs["requested_by"]["subject"], json.dumps(cs, default=str)))
        return cs

    def get_changeset(self, changeset_id: str) -> dict[str, Any] | None:
        return self.changesets.get(changeset_id)

    def list_changesets(self, product_line: str | None = None) -> list[dict[str, Any]]:
        rows = [c for c in self.changesets.values() if product_line in (None, c["product_line"])]
        return sorted(rows, key=lambda c: c["created_at"], reverse=True)

    # ---- database ------------------------------------------------------------------------------------------
    def _connect(self):
        import psycopg
        return psycopg.connect(self.dsn, connect_timeout=5)

    def _load_db(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute(SCHEMA)
                for pl, version, sha, pack, by, record in conn.execute(
                        "select product_line, pack_version, sha256, pack, published_by, record from rule_packs"):
                    self.published[(pl, version)] = {"product_line": pl, "pack_version": version, "sha256": sha,
                                                     "published_by": by, "pack": Pack.model_validate(pack),
                                                     "record": record}
                for (body,) in conn.execute("select body from rule_changesets"):
                    self.changesets[body["changeset_id"]] = body
        except Exception as exc:  # the engine still serves from YAML if the database is down
            print(json.dumps({"level": "warning", "msg": "rule pack database unavailable", "error": type(exc).__name__}))
            self.dsn = None

    def _save_published(self, entry: dict[str, Any], event: dict[str, Any]) -> None:
        record = entry["record"]
        with self._connect() as conn, conn.transaction():
            inserted = conn.execute(
                """insert into rule_packs (product_line, pack_version, sha256, pack, published_by, effective_from,
                                           effective_to, changeset_id, record)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict do nothing""",
                (entry["product_line"], entry["pack_version"], entry["sha256"], entry["pack"].canonical(),
                 entry["published_by"], record["effective_from"], record["effective_to"], record["changeset_id"],
                 json.dumps(record)),
            ).rowcount
            has_outbox = conn.execute("select to_regclass('public.outbox') is not null").fetchone()[0]
            if inserted and has_outbox:
                conn.execute(
                    """insert into outbox (event_id, event_type, subject_ref, correlation_id, envelope)
                       values (%s, %s, %s, %s, %s) on conflict (event_id) do nothing""",
                    (event["event_id"], event["event_type"], event["subject_ref"], event["correlation_id"],
                     json.dumps(event)),
                )


def from_env() -> Store:
    return Store(Path(os.environ.get("RULES_PACKS_DIR", "../../product-lines")), os.environ.get("RULES_DATABASE_URL"))
