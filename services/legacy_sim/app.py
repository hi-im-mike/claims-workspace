"""Legacy claims system simulator.

Behaves like a vendor API we do not control, including the habits that break integrations:
vendor field names, mixed date formats, numbers as strings, HTTP 200 with an error in the body,
and an injectable timeout *after* a note commits. Admin endpoints drive the demo scenarios.
"""
from __future__ import annotations

import asyncio
import csv
import io
import os
from datetime import date, datetime, time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

from .store import TABLES, Store

DATA_DIR = Path(os.environ.get("LEGACY_DATA_DIR", "/data/legacy"))
SEED_DIR = Path(os.environ.get("LEGACY_SEED_DIR", "data/legacy-seed"))

app = FastAPI(title="Legacy Claims System (simulated)", version="7.4.2")
store = Store(DATA_DIR, SEED_DIR)
state = {"as_of": date.fromisoformat(os.environ.get("DEMO_AS_OF", "2026-06-09")), "faults": []}

SCENARIOS = {
    "continuous": ("FL-10428", "CLINIC_NOTE", "clinic_note_continuous_fl10428.pdf", time(8, 39)),
    "delayed": ("FL-10428", "CLINIC_NOTE", "clinic_note_delayed_fl10428.pdf", time(8, 39)),
    "delayed-followup": ("FL-10428", "CLINIC_NOTE", "clinic_note_followup_fl10428.pdf", time(9, 5)),
    "payroll": ("FL-10428", "PAYROLL", "employer_payroll_fl10428.pdf", time(14, 20)),
    "injection": ("FL-10435", "CLINIC_NOTE", "clinic_note_injection_fl10435.pdf", time(10, 2)),
    "marcus-intake": ("FL-10435", "EMPLOYER_REPORT", "employer_incident_report_fl10435.pdf", time(13, 40)),
}


def ok(data) -> JSONResponse:
    return JSONResponse({"status": "OK", "data": data})


def soft_error(code: str, message: str) -> JSONResponse:
    # The vendor returns 200 for business errors. Integrations must read the body.
    return JSONResponse({"status": "ERROR", "error": {"code": code, "message": message}})


def stamp(t: time | None = None) -> datetime:
    wall = t or datetime.now().time().replace(microsecond=0)
    return datetime.combine(state["as_of"], wall)


def take_fault(*modes: str) -> str | None:
    for fault in list(state["faults"]):
        if fault in modes:
            state["faults"].remove(fault)
            return fault
    return None


@app.middleware("http")
async def faults(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method == "GET":
        fault = take_fault("slow", "malformed", "error200")
        if fault == "slow":
            await asyncio.sleep(8)
        elif fault == "malformed":
            return Response('{"status":"OK","data":[{"CLM_NO":', media_type="application/json")
        elif fault == "error200":
            return soft_error("E503", "Back-end region unavailable, try later")
    return await call_next(request)


def claim_row(claim_id: str) -> dict | None:
    return next((r for r in store.read("claims") if r["CLM_NO"] == claim_id), None)


@app.get("/health")
def health():
    return {"status": "UP", "as_of": state["as_of"].isoformat()}


@app.get("/api/v2/claims")
def list_claims(adjuster: str | None = None):
    rows = store.read("claims")
    if adjuster:
        rows = [r for r in rows if r["ADJ_NM"] == adjuster]
    return ok(rows)


@app.get("/api/v2/claims/{claim_id}")
def get_claim(claim_id: str):
    row = claim_row(claim_id)
    return ok(row) if row else soft_error("E404", f"Claim {claim_id} not on file")


@app.get("/api/v2/claims/{claim_id}/documents")
def list_documents(claim_id: str, as_of_version: int | None = None):
    if not claim_row(claim_id):
        return soft_error("E404", f"Claim {claim_id} not on file")
    rows = [r for r in store.read("files") if r["CLM_NO"] == claim_id]
    if as_of_version is not None:
        rows = [r for r in rows if int(r["VER_NO"]) <= as_of_version]
    return ok(rows)


@app.get("/api/v2/documents/{file_id}/content")
def document_content(file_id: str):
    row = next((r for r in store.read("files") if r["FILE_ID"] == file_id), None)
    if not row:
        return soft_error("E404", f"File {file_id} not found")
    return FileResponse(store.files_dir / row["FILE_NM"], media_type="application/pdf")


@app.get("/api/v2/claims/{claim_id}/notes")
def list_notes(claim_id: str):
    return ok([r for r in store.read("notes") if r["CLM_NO"] == claim_id])


@app.get("/api/v2/claims/{claim_id}/payments")
def list_payments(claim_id: str):
    return ok([r for r in store.read("payments") if r["CLM_NO"] == claim_id])


@app.get("/api/v2/claims/{claim_id}/audits")
def list_audits(claim_id: str):
    return ok([r for r in store.read("audits") if r["CLM_NO"] == claim_id])


@app.get("/api/v2/notes/search")
def search_notes(claim: str, ext_ref: str):
    return ok([r for r in store.read("notes") if r["CLM_NO"] == claim and r["EXT_REF"] == ext_ref])


class NoteIn(BaseModel):
    EXT_REF: str
    VER_NO: str
    NOTE_TXT: str
    USR_ID: str


@app.post("/api/v2/claims/{claim_id}/notes")
async def append_note(claim_id: str, body: NoteIn):
    if not claim_row(claim_id):
        return soft_error("E404", f"Claim {claim_id} not on file")
    if len(body.NOTE_TXT) > 4000:
        return soft_error("E413", "NOTE_TXT exceeds 4000 characters")
    at = stamp()
    note_id = store.next_id("notes", "NOTE_ID", "N-")
    # No duplicate check on EXT_REF: like many legacy systems, a retried POST creates a second note.
    store.append("notes", {"NOTE_ID": note_id, "CLM_NO": claim_id, "CRT_TS": at.strftime("%Y-%m-%d %H:%M:%S"),
                           "USR_ID": body.USR_ID, "NOTE_TXT": body.NOTE_TXT, "EXT_REF": body.EXT_REF})
    version = store.bump_version(claim_id, at)
    store.change("NOTE_ADD", claim_id, version, "", at)
    store.audit(claim_id, body.USR_ID, "NOTE_ADD", f"{note_id} ext_ref={body.EXT_REF}", at)
    if take_fault("timeout_after_commit"):
        await asyncio.sleep(15)
    return ok({"NOTE_ID": note_id, "RCPT_NO": f"RCPT-{note_id[2:]}-{version}", "VER_NO": str(version)})


@app.get("/api/v2/changes")
def changes(since: int = 0, limit: int = 100):
    rows = [r for r in store.read("changes") if int(r["SEQ"]) > since][:limit]
    return ok({"changes": rows, "next": rows[-1]["SEQ"] if rows else str(since)})


@app.get("/api/v2/export/{table}", response_class=PlainTextResponse)
def export(table: str, through: date | None = None):
    """Nightly extract used by the reporting pipeline. Only rows dated on or before `through`."""
    if table not in TABLES or table == "changes":
        return PlainTextResponse("unknown table", status_code=404)
    rows = store.read(table)
    if through:
        rows = [r for r in rows if _row_date(table, r) is None or _row_date(table, r) <= through]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=TABLES[table])
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _row_date(table: str, row: dict) -> date | None:
    col = {"claims": "NOTICE_DT", "files": "RCVD_TS", "notes": "CRT_TS", "payments": "PAID_DT", "audits": "AUD_TS"}[table]
    return parse_any_date(row[col])


def parse_any_date(raw: str) -> date | None:
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M", "%Y-%m-%d", "%m/%d/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


# --- admin (demo control; not part of the vendor surface) ---------------------------------

@app.post("/admin/scenario/{name}")
def scenario(name: str):
    if name not in SCENARIOS:
        return JSONResponse({"error": f"unknown scenario {name}", "known": list(SCENARIOS)}, status_code=404)
    claim_id, doc_type, template, wall = SCENARIOS[name]
    row = store.add_document(claim_id, doc_type, template, stamp(wall), "docintake")
    return {"scenario": name, "document": row}


class FaultIn(BaseModel):
    mode: str
    count: int = 1


@app.post("/admin/faults")
def add_fault(body: FaultIn):
    allowed = {"timeout_after_commit", "slow", "malformed", "error200"}
    if body.mode not in allowed:
        return JSONResponse({"error": f"mode must be one of {sorted(allowed)}"}, status_code=400)
    state["faults"].extend([body.mode] * body.count)
    return {"faults": state["faults"]}


@app.delete("/admin/faults")
def clear_faults():
    state["faults"].clear()
    return {"faults": []}


class ClockIn(BaseModel):
    as_of: date


@app.post("/admin/clock")
def set_clock(body: ClockIn):
    state["as_of"] = body.as_of
    return {"as_of": body.as_of.isoformat()}


@app.post("/admin/reset")
def reset():
    store.reset()
    state["faults"].clear()
    state["as_of"] = date.fromisoformat(os.environ.get("DEMO_AS_OF", "2026-06-09"))
    return {"reset": True}


@app.get("/admin/state")
def admin_state():
    return {"as_of": state["as_of"].isoformat(), "faults": state["faults"],
            "claims": len(store.read("claims")), "notes": len(store.read("notes")),
            "files": len(store.read("files")), "scenarios": list(SCENARIOS)}
