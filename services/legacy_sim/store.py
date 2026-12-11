"""CSV table store with atomic writes. Every write also appends an audit row."""
from __future__ import annotations

import csv
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path

from .documents import render_all

TABLES = {
    "claims": ["CLM_NO", "LOB_CD", "CLNT_ID", "CLMNT_NM", "ST_CD", "CNTY_NM", "CITY_NM", "LOSS_DT",
               "NOTICE_DT", "STAT_CD", "ADJ_NM", "TEAM_NM", "VER_NO", "LOSS_DESC", "UPD_TS"],
    "files": ["FILE_ID", "CLM_NO", "DOC_TYP", "FILE_NM", "RCVD_TS", "VER_NO"],
    "notes": ["NOTE_ID", "CLM_NO", "CRT_TS", "USR_ID", "NOTE_TXT", "EXT_REF"],
    "payments": ["PMT_ID", "CLM_NO", "PAID_DT", "PMT_AMT", "PMT_TYP", "PMT_STAT"],
    "audits": ["AUD_ID", "CLM_NO", "AUD_TS", "USR_ID", "ACTN", "DTL"],
    "changes": ["SEQ", "CHG_TYP", "CLM_NO", "VER_NO", "FILE_ID", "CHG_TS"],
}


class Store:
    def __init__(self, data_dir: Path, seed_dir: Path):
        self.data_dir = data_dir
        self.seed_dir = seed_dir
        self.files_dir = data_dir / "files"
        self.templates_dir = data_dir / "templates"
        self.lock = threading.RLock()
        if not (data_dir / "claims.csv").exists():
            self.reset()
        render_all(self.templates_dir)

    def reset(self) -> None:
        with self.lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            for table in TABLES:
                shutil.copyfile(self.seed_dir / f"{table}.csv", self.data_dir / f"{table}.csv")
            if self.files_dir.exists():
                shutil.rmtree(self.files_dir)
            self.files_dir.mkdir(parents=True)
            render_all(self.templates_dir)
            for row in self.read("files"):
                shutil.copyfile(self.templates_dir / row["FILE_NM"], self.files_dir / row["FILE_NM"])

    def read(self, table: str) -> list[dict[str, str]]:
        with self.lock, open(self.data_dir / f"{table}.csv", newline="") as fh:
            return list(csv.DictReader(fh))

    def write(self, table: str, rows: list[dict[str, str]]) -> None:
        with self.lock:
            path = self.data_dir / f"{table}.csv"
            tmp = path.with_suffix(".csv.tmp")
            with open(tmp, "w", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=TABLES[table])
                writer.writeheader()
                writer.writerows(rows)
            os.replace(tmp, path)

    def append(self, table: str, row: dict[str, str]) -> None:
        with self.lock:
            rows = self.read(table)
            rows.append({k: row.get(k, "") for k in TABLES[table]})
            self.write(table, rows)

    def next_id(self, table: str, key: str, prefix: str) -> str:
        nums = [int(r[key].split("-")[-1]) for r in self.read(table) if r[key].startswith(prefix)]
        return f"{prefix}{(max(nums) if nums else 0) + 1:06d}"

    def next_seq(self) -> int:
        return max((int(r["SEQ"]) for r in self.read("changes")), default=0) + 1

    def audit(self, claim_id: str, user: str, action: str, detail: str, at: datetime) -> None:
        self.append("audits", {
            "AUD_ID": self.next_id("audits", "AUD_ID", "A-"), "CLM_NO": claim_id,
            "AUD_TS": at.strftime("%Y-%m-%d %H:%M:%S"), "USR_ID": user, "ACTN": action, "DTL": detail,
        })

    def change(self, kind: str, claim_id: str, version: int, file_id: str, at: datetime) -> None:
        self.append("changes", {
            "SEQ": str(self.next_seq()), "CHG_TYP": kind, "CLM_NO": claim_id, "VER_NO": str(version),
            "FILE_ID": file_id, "CHG_TS": at.strftime("%Y-%m-%d %H:%M:%S"),
        })

    def bump_version(self, claim_id: str, at: datetime) -> int:
        with self.lock:
            rows = self.read("claims")
            for row in rows:
                if row["CLM_NO"] == claim_id:
                    row["VER_NO"] = str(int(row["VER_NO"]) + 1)
                    row["UPD_TS"] = at.strftime("%Y-%m-%d %H:%M:%S")
                    self.write("claims", rows)
                    return int(row["VER_NO"])
        raise KeyError(claim_id)

    def add_document(self, claim_id: str, doc_type: str, template: str, at: datetime, user: str) -> dict[str, str]:
        with self.lock:
            version = self.bump_version(claim_id, at)
            suffix = claim_id.split("-")[-1]
            existing = [r for r in self.read("files") if r["CLM_NO"] == claim_id]
            file_id = f"DOC-{suffix}-{len(existing) + 1:03d}"
            shutil.copyfile(self.templates_dir / template, self.files_dir / template)
            row = {"FILE_ID": file_id, "CLM_NO": claim_id, "DOC_TYP": doc_type, "FILE_NM": template,
                   "RCVD_TS": at.strftime("%Y-%m-%d %H:%M:%S"), "VER_NO": str(version)}
            self.append("files", row)
            self.change("FILE_ADD", claim_id, version, file_id, at)
            self.audit(claim_id, user, "FILE_ADD", f"{doc_type} {file_id}", at)
            return row
