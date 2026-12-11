"""Pure transforms: bronze rows -> silver records -> gold claim facts and KPIs.

Silver reuses the legacy adapter's vendor mapping so the warehouse and the workbench agree on what
a legacy row means. Free text (notes, loss descriptions, claimant names) stops at bronze.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable

from claims_adapters.legacy import mapping
from claims_core import events as ev

LEGACY_TABLES = ("claims", "files", "notes", "payments", "audits")
CLOSED_STATUSES = {"closed", "denied"}
NON_COMP_PAYMENT_TYPES = {"med"}
RECENT_DAYS = 7


def silver_records(table: str, rows: list[dict[str, Any]], through: date) -> tuple[list[dict], list[tuple[int, str]]]:
    records: list[dict] = []
    rejects: list[tuple[int, str]] = []
    for i, row in enumerate(rows):
        try:
            records.append(_silver_one(table, row) | {"source_through": through})
        except (mapping.MappingError, ValueError) as exc:
            rejects.append((i, str(exc)))
    return records, rejects


def _silver_one(table: str, row: dict[str, Any]) -> dict[str, Any]:
    if table == "claims":
        c = mapping.to_claim(row)
        return {"claim_id": c.claim_id, "product_line": c.product_line, "client_id": c.client_id,
                "state": c.jurisdiction.state, "county": c.jurisdiction.county, "city": c.jurisdiction.city,
                "loss_date": c.loss_date, "notice_date": c.notice_date, "status": c.status,
                "adjuster": c.adjuster, "team": c.team, "claim_version": c.claim_version,
                "updated_at": mapping.parse_datetime(row.get("UPD_TS"))}
    if table == "files":
        d = mapping.to_document(row)
        return {"document_id": d.document_id, "claim_id": d.claim_id, "doc_type": d.doc_type,
                "received_at": d.received_at, "claim_version": d.claim_version}
    if table == "notes":
        n = mapping.to_note(row)
        return {"note_id": n.note_id, "claim_id": n.claim_id, "created_at": n.created_at, "author": n.author,
                "operation_id": n.operation_id, "note_length": len(n.text)}
    if table == "payments":
        p = mapping.to_payment(row)
        return {"payment_id": p.payment_id, "claim_id": p.claim_id, "paid_on": p.paid_on, "amount": p.amount,
                "payment_type": p.payment_type, "status": p.status}
    if table == "audits":
        a = mapping.to_audit(row)
        return {"audit_id": a.audit_id, "claim_id": a.claim_id, "at": a.at, "actor": a.actor, "action": a.action}
    raise ValueError(f"unknown table {table}")


def latest_obligations(events: Iterable[dict], through: date) -> list[dict]:
    """The last `obligation.calculated` per claim, as the workbench knew it at the end of `through`."""
    latest: dict[str, dict] = {}
    for e in sorted(events, key=lambda e: e["occurred_at"]):
        if e["event_type"] != ev.OBLIGATION_CALCULATED:
            continue
        p = e["payload"]
        due = p.get("first_payment_due")
        latest[p["claim_id"]] = {
            "claim_id": p["claim_id"], "obligation_id": p.get("obligation_id"), "rule_id": p.get("rule_id"),
            "rule_version": p.get("rule_version"), "branch": p.get("branch"),
            "first_payment_due": date.fromisoformat(due) if due else None,
            "blockers": len(p.get("blockers") or []), "provisional": p.get("provisional"),
            "calculated_at": e["occurred_at"], "source_through": through,
        }
    return list(latest.values())


def claim_facts(silver: dict[str, list[dict]], obligations: list[dict], events: list[dict], through: date) -> list[dict]:
    docs = Counter(d["claim_id"] for d in silver["documents"])
    notes = Counter(n["claim_id"] for n in silver["notes"])
    paid = defaultdict(list)
    for p in silver["payments"]:
        if p["status"] == "paid":
            paid[p["claim_id"]].append(p)
    obligation = {o["claim_id"]: o for o in obligations}
    prepared = Counter(e["payload"].get("claim_id") for e in events if e["event_type"] == ev.REVIEW_PREPARED)
    approved = Counter(e["payload"].get("claim_id") for e in events if e["event_type"] == ev.REVIEW_APPROVED)

    out = []
    for c in silver["claims"]:
        cid = c["claim_id"]
        comp_dates = sorted(p["paid_on"] for p in paid[cid]
                            if p["paid_on"] and p["payment_type"] not in NON_COMP_PAYMENT_TYPES)
        first_comp = comp_dates[0] if comp_dates else None
        o = obligation.get(cid, {})
        due = o.get("first_payment_due")
        out.append({
            "claim_id": cid, "product_line": c["product_line"], "client_id": c["client_id"], "state": c["state"],
            "team": c["team"], "adjuster": c["adjuster"], "status": c["status"], "notice_date": c["notice_date"],
            "age_days": (through - c["notice_date"]).days if c["notice_date"] else None,
            "documents": docs[cid], "notes": notes[cid], "payments_paid": len(paid[cid]),
            "paid_amount": sum((p["amount"] for p in paid[cid]), Decimal("0")),
            "first_comp_payment_on": first_comp,
            "days_notice_to_first_payment": (first_comp - c["notice_date"]).days if first_comp and c["notice_date"] else None,
            "first_payment_due": due, "on_time": on_time(due, first_comp, through),
            "blockers": o.get("blockers", 0), "provisional": o.get("provisional"),
            "reviews_prepared": prepared[cid], "reviews_approved": approved[cid], "source_through": through,
        })
    return out


def on_time(due: date | None, first_payment: date | None, through: date) -> bool | None:
    """None until the deadline has passed or a payment exists. A load covers all of `through`, so an unpaid
    obligation due on `through` is already late."""
    if due is None:
        return None
    if first_payment is not None:
        return first_payment <= due
    return False if due <= through else None


def kpis(facts: list[dict], silver: dict[str, list[dict]], events: list[dict], through: date) -> list[dict]:
    """Daily KPIs for `period_end = through`, overall and per team."""
    recent = through - timedelta(days=RECENT_DAYS - 1)
    team_of = {f["claim_id"]: f["team"] or "unassigned" for f in facts}
    rows: list[dict] = []

    def add(metric: str, groups: dict[str, float | int | None]) -> None:
        for dim_value, value in groups.items():
            if value is not None:
                dimension = "all" if dim_value == "all" else "team"
                rows.append({"period_end": through, "metric": metric, "dimension": dimension,
                             "dim_value": dim_value, "value": value})

    def by_team(items: Iterable[Any], claim_of=lambda x: x["claim_id"]) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for item in items:
            counts["all"] += 1
            counts[team_of.get(claim_of(item), "unknown")] += 1
        return counts

    teams = {"all", *team_of.values()}
    zero = dict.fromkeys(teams, 0)
    open_claims = [f for f in facts if f["status"] not in CLOSED_STATUSES]
    due = [f for f in facts if f["first_payment_due"] and f["first_payment_due"] <= through]
    on_time_rows = [f for f in due if f["on_time"]]
    add("claims_open", zero | by_team(open_claims))
    add("claims_reported_7d", zero | by_team(f for f in facts if f["notice_date"] and f["notice_date"] >= recent))
    add("first_payments_due", zero | by_team(due))
    add("first_payments_on_time", zero | by_team(on_time_rows))
    due_by, ok_by = by_team(due), by_team(on_time_rows)
    add("first_payment_on_time_rate", {t: round(ok_by[t] / due_by[t], 4) if due_by[t] else None for t in teams})
    lags: dict[str, list[int]] = defaultdict(list)
    for f in facts:
        if f["days_notice_to_first_payment"] is not None:
            lags["all"].append(f["days_notice_to_first_payment"])
            lags[team_of[f["claim_id"]]].append(f["days_notice_to_first_payment"])
    add("avg_days_notice_to_first_payment", {t: round(sum(v) / len(v), 2) for t, v in lags.items()})
    add("first_payment_obligations_provisional", zero | by_team(f for f in facts if f["provisional"]))
    add("documents_received_7d", zero | by_team(
        d for d in silver["documents"] if d["received_at"] and d["received_at"].date() >= recent))
    add("notes_logged_7d", zero | by_team(
        n for n in silver["notes"] if n["created_at"] and n["created_at"].date() >= recent))

    def event_counts(event_type: str) -> dict[str, int]:
        return zero | by_team((e for e in events if e["event_type"] == event_type),
                              claim_of=lambda e: e["payload"].get("claim_id"))

    add("reviews_prepared", event_counts(ev.REVIEW_PREPARED))
    add("reviews_approved", event_counts(ev.REVIEW_APPROVED))
    add("legacy_notes_appended", event_counts(ev.LEGACY_NOTE_APPENDED))
    add("legacy_notes_unconfirmed", event_counts(ev.LEGACY_NOTE_UNCONFIRMED))
    add("intake_items_received", {"all": sum(1 for e in events if e["event_type"] == ev.INTAKE_ITEM_RECEIVED)})
    return rows


def scorecard(kpi_rows: list[dict], through: date) -> dict[str, Any]:
    overall = {r["metric"]: r["value"] for r in kpi_rows if r["dimension"] == "all"}
    due, ok = int(overall.get("first_payments_due", 0)), int(overall.get("first_payments_on_time", 0))
    return {"period_end": through, "due": due, "on_time": ok, "on_time_rate": round(ok / due, 4) if due else None,
            "claims_open": int(overall.get("claims_open", 0)),
            "kpis": {k: float(v) for k, v in overall.items()}}


def event_row(outbox_id: int, envelope: dict[str, Any]) -> dict[str, Any]:
    return {"event_id": envelope["event_id"], "outbox_id": outbox_id, "event_type": envelope["event_type"],
            "subject_ref": envelope["subject_ref"], "occurred_at": datetime.fromisoformat(str(envelope["occurred_at"])),
            "envelope": envelope}
