"""Change-set builders for gate tests: one good draft and deliberately broken variants of it."""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

PACKS = Path(os.environ["RULES_PACKS_DIR"])
PROPERTY_PACK = "product-lines/property/rules/inspection.yaml"
FIXTURE_FILE = "services/rules/contract/fixtures/property_fl_inspection_2026_07.json"


def authored(product_line: str) -> dict:
    path = next((PACKS / product_line / "rules").glob("*.yaml"))
    return yaml.safe_load(path.read_text())


def rule(pack: dict, rule_id: str) -> dict:
    return next(r for r in pack["rules"] if r["id"] == rule_id)


def fl_fixture(name: str = "property_fl_orange_10_day_window", due: str = "2026-07-12", as_of: str = "2026-07-02") -> dict:
    return {"name": name, "request": {
        "product_line": "property", "workflow": "inspection", "as_of": as_of,
        "jurisdiction": {"state": "FL", "county": "Orange", "city": "Orlando"},
        "facts": {"notice_date": "2026-07-02", "loss_cause": "wind"}},
        "expected": {"result": {"rule_id": "PROP-INSPECT-FL", "rule_version": "v2", "inspection_due": due},
                     "rule_versions_include": ["PROP-INSPECT-FL@v2"]}}


def property_change(mutate=None, fixtures: list | None = None, extra_files: dict | None = None) -> dict:
    """FL property inspection window 14 -> 10 days from 2026-07-01 (illustrative bulletin)."""
    pack = authored("property")
    pack.update(pack_version="2026.07.0", effective_from="2026-07-01")
    fl = rule(pack, "PROP-INSPECT-FL")
    fl["version"] = "v2"
    fl["then"]["calc"]["args"]["days"] = 10
    fl["citation"] = {"label": "Illustrative OIR bulletin 2026-07 (fictional)",
                      "url": "https://rules-sources.example/fl/oir-2026-07-inspection"}
    if mutate:
        mutate(pack)
    files = {PROPERTY_PACK: yaml.safe_dump(pack, sort_keys=False),
             FIXTURE_FILE: json.dumps(fixtures if fixtures is not None else [fl_fixture()], indent=2)}
    files.update(extra_files or {})
    return {"product_line": "property", "files": files}
