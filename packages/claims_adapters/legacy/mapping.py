"""Translation from the simulated vendor's shapes to our domain. Their field names stop here."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from claims_core.models import Audit, Change, Claim, Document, Jurisdiction, Note, Payment

LOB = {
    "WC": "workers_comp", "PROP": "property", "BLDR": "builders_risk", "HWAR": "home_warranty",
    "FLD": "flood", "BAIL": "bail_bonds", "FINS": "financial_services",
}
STATUS = {"ACC": "accepted", "REV": "in_review", "OPN": "open", "CLS": "closed", "DEN": "denied"}
CHANGE = {"CLAIM_ADD": "claim.created", "FILE_ADD": "document.added", "NOTE_ADD": "note.appended"}

_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M", "%Y-%m-%dT%H:%M:%S")
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%Y%m%d")


class MappingError(ValueError):
    pass


def parse_datetime(raw: Any) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    d = next((datetime.strptime(s, f).date() for f in _DATE_FORMATS if _matches(s, f)), None)
    return datetime.combine(d, datetime.min.time()) if d else None


def parse_date(raw: Any) -> date | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS + _DATETIME_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _matches(s: str, fmt: str) -> bool:
    try:
        datetime.strptime(s, fmt)
        return True
    except ValueError:
        return False


def parse_int(raw: Any, field: str) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise MappingError(f"{field} is not an integer") from exc


def parse_money(raw: Any) -> Decimal:
    try:
        return Decimal(str(raw).replace(",", "").replace("$", "").strip() or "0")
    except InvalidOperation as exc:
        raise MappingError("amount is not numeric") from exc


def required(row: dict[str, Any], key: str) -> str:
    value = row.get(key)
    if value is None or str(value).strip() == "":
        raise MappingError(f"required field missing: {key}")
    return str(value).strip()


def to_claim(row: dict[str, Any]) -> Claim:
    return Claim(
        claim_id=required(row, "CLM_NO"),
        product_line=LOB.get(str(row.get("LOB_CD", "")).strip(), "unknown"),
        client_id=required(row, "CLNT_ID"),
        claimant=str(row.get("CLMNT_NM", "")).strip(),
        jurisdiction=Jurisdiction(
            state=(row.get("ST_CD") or None), county=(row.get("CNTY_NM") or None), city=(row.get("CITY_NM") or None)
        ),
        loss_date=parse_date(row.get("LOSS_DT")),
        notice_date=parse_date(row.get("NOTICE_DT")),
        status=STATUS.get(str(row.get("STAT_CD", "")).strip(), "unknown"),
        adjuster=str(row.get("ADJ_NM", "")).strip(),
        team=str(row.get("TEAM_NM", "")).strip(),
        claim_version=parse_int(row.get("VER_NO"), "VER_NO"),
        description=str(row.get("LOSS_DESC", "")).strip(),
    )


def to_document(row: dict[str, Any]) -> Document:
    return Document(
        document_id=required(row, "FILE_ID"),
        claim_id=required(row, "CLM_NO"),
        doc_type=str(row.get("DOC_TYP", "UNKNOWN")).strip().lower(),
        filename=required(row, "FILE_NM"),
        received_at=parse_datetime(row.get("RCVD_TS")),
        claim_version=parse_int(row.get("VER_NO"), "VER_NO"),
    )


def to_note(row: dict[str, Any]) -> Note:
    return Note(
        note_id=required(row, "NOTE_ID"),
        claim_id=required(row, "CLM_NO"),
        created_at=parse_datetime(row.get("CRT_TS")),
        author=str(row.get("USR_ID", "")),
        text=str(row.get("NOTE_TXT", "")),
        operation_id=(row.get("EXT_REF") or None),
    )


def to_payment(row: dict[str, Any]) -> Payment:
    return Payment(
        payment_id=required(row, "PMT_ID"),
        claim_id=required(row, "CLM_NO"),
        paid_on=parse_date(row.get("PAID_DT")),
        amount=parse_money(row.get("PMT_AMT")),
        payment_type=str(row.get("PMT_TYP", "")).lower(),
        status=str(row.get("PMT_STAT", "")).lower(),
    )


def to_audit(row: dict[str, Any]) -> Audit:
    return Audit(
        audit_id=required(row, "AUD_ID"),
        claim_id=row.get("CLM_NO") or None,
        at=parse_datetime(row.get("AUD_TS")),
        actor=str(row.get("USR_ID", "")),
        action=str(row.get("ACTN", "")).lower(),
        detail=str(row.get("DTL", "")),
    )


def to_change(row: dict[str, Any]) -> Change:
    return Change(
        cursor=required(row, "SEQ"),
        kind=CHANGE.get(str(row.get("CHG_TYP")), "claim.updated"),
        claim_id=required(row, "CLM_NO"),
        claim_version=parse_int(row.get("VER_NO"), "VER_NO"),
        document_id=row.get("FILE_ID") or None,
    )
