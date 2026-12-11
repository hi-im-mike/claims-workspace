"""Pack storage. Authored packs come from YAML; published packs are immutable and content-addressed.

Without RULES_DATABASE_URL, published packs live in memory (bootstrapped from the YAML on startup).
With it, they are persisted to `rule_packs` so every evaluation can be replayed against the exact pack.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from .engine import validate_pack
from .model import Pack


class PublishConflict(ValueError):
    pass


def load_yaml_packs(root: Path) -> list[Pack]:
    packs: list[Pack] = []
    for path in sorted(root.glob("*/rules/*.yaml")):
        packs.append(Pack.model_validate(yaml.safe_load(path.read_text())))
    return packs


class Store:
    def __init__(self, packs_dir: Path, database_url: str | None = None):
        self.packs_dir = packs_dir
        self.lock = threading.Lock()
        self.published: dict[tuple[str, str], dict[str, Any]] = {}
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

    def publish(self, pack: Pack, *, published_by: str) -> dict[str, Any]:
        validate_pack(pack)
        key = (pack.product_line, pack.pack_version)
        with self.lock:
            if key in self.published:
                if self.published[key]["sha256"] == pack.sha256:
                    return self.published[key]
                raise PublishConflict(f"{pack.product_line} {pack.pack_version} already published with different content")
            record = {"product_line": pack.product_line, "pack_version": pack.pack_version, "sha256": pack.sha256,
                      "published_by": published_by, "pack": pack}
            self.published[key] = record
            if self.dsn:
                self._save_db(record)
            return record

    def active(self, product_line: str, on: date) -> Pack | None:
        candidates = [r["pack"] for (pl, _), r in self.published.items() if pl == product_line and r["pack"].effective(on)]
        if not candidates:
            return None
        return sorted(candidates, key=lambda p: (p.effective_from, p.pack_version))[-1]

    def get(self, product_line: str, version: str) -> dict[str, Any] | None:
        return self.published.get((product_line, version))

    def list(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in r.items() if k != "pack"} | {"effective_from": r["pack"].effective_from.isoformat(),
                                                             "rules": len(r["pack"].rules)}
                for r in self.published.values()]

    def _connect(self):
        import psycopg
        return psycopg.connect(self.dsn, connect_timeout=5)

    def _load_db(self) -> None:
        try:
            with self._connect() as conn:
                conn.execute("""create table if not exists rule_packs (
                    product_line text not null, pack_version text not null, sha256 text not null,
                    pack jsonb not null, published_by text not null, published_at timestamptz not null default now(),
                    primary key (product_line, pack_version))""")
                for pl, version, sha, pack, by in conn.execute(
                        "select product_line, pack_version, sha256, pack, published_by from rule_packs"):
                    self.published[(pl, version)] = {"product_line": pl, "pack_version": version, "sha256": sha,
                                                     "published_by": by, "pack": Pack.model_validate(pack)}
        except Exception as exc:  # the engine still serves from YAML if the database is down
            print(json.dumps({"level": "warning", "msg": "rule pack database unavailable", "error": type(exc).__name__}))
            self.dsn = None

    def _save_db(self, record: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """insert into rule_packs (product_line, pack_version, sha256, pack, published_by)
                   values (%s, %s, %s, %s, %s) on conflict do nothing""",
                (record["product_line"], record["pack_version"], record["sha256"],
                 record["pack"].canonical(), record["published_by"]),
            )


def from_env() -> Store:
    return Store(Path(os.environ.get("RULES_PACKS_DIR", "../../product-lines")), os.environ.get("RULES_DATABASE_URL"))
