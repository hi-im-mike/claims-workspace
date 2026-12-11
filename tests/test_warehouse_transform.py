from datetime import date, datetime
from decimal import Decimal

from claims_core import events as ev
from warehouse_etl import transform

THROUGH = date(2026, 6, 8)


def _claim(**kw):
    row = {"CLM_NO": "FL-1", "LOB_CD": "WC", "CLNT_ID": "client-a", "CLMNT_NM": "A Person", "ST_CD": "FL",
           "CNTY_NM": "", "CITY_NM": "", "LOSS_DT": "06/01/2026", "NOTICE_DT": "2026-06-01", "STAT_CD": "ACC",
           "ADJ_NM": "Jordan Lee", "TEAM_NM": "Southeast", "VER_NO": "3", "LOSS_DESC": "text", "UPD_TS": ""}
    return row | kw


def _event(event_type, day, **payload):
    return {"event_type": event_type, "occurred_at": datetime(2026, 6, day, 9, 0), "payload": payload}


def _silver(claims, payments=(), files=(), notes=()):
    out = {}
    for table, name, rows in (("claims", "claims", claims), ("payments", "payments", payments),
                              ("files", "documents", files), ("notes", "notes", notes)):
        out[name], rejects = transform.silver_records(table, list(rows), THROUGH)
        assert not rejects
    return out


def test_silver_parses_vendor_formats_and_drops_free_text():
    records, rejects = transform.silver_records("claims", [_claim(NOTICE_DT="06/01/2026", LOSS_DT="20260601")], THROUGH)
    assert not rejects
    claim = records[0]
    assert claim["notice_date"] == date(2026, 6, 1) and claim["loss_date"] == date(2026, 6, 1)
    assert claim["product_line"] == "workers_comp" and claim["status"] == "accepted"
    assert "claimant" not in claim and "description" not in claim

    notes, _ = transform.silver_records("notes", [{"NOTE_ID": "N-1", "CLM_NO": "FL-1", "CRT_TS": "06/02/2026 10:00",
                                                   "USR_ID": "jlee", "NOTE_TXT": "hello", "EXT_REF": ""}], THROUGH)
    assert notes[0]["note_length"] == 5 and "text" not in notes[0]

    payments, _ = transform.silver_records("payments", [{"PMT_ID": "P-1", "CLM_NO": "FL-1", "PAID_DT": "06/05/2026",
                                                         "PMT_AMT": "1,240.00", "PMT_TYP": "IND", "PMT_STAT": "PAID"}], THROUGH)
    assert payments[0]["amount"] == Decimal("1240.00") and payments[0]["paid_on"] == date(2026, 6, 5)


def test_bad_rows_are_rejected_not_fatal():
    records, rejects = transform.silver_records("claims", [_claim(), _claim(CLM_NO="", VER_NO="x")], THROUGH)
    assert len(records) == 1 and len(rejects) == 1 and rejects[0][0] == 1


def test_latest_obligation_wins_per_claim():
    events = [
        _event(ev.OBLIGATION_CALCULATED, 5, claim_id="FL-1", obligation_id="o1", first_payment_due=None, blockers=["x"]),
        _event(ev.OBLIGATION_CALCULATED, 7, claim_id="FL-1", obligation_id="o2", first_payment_due="2026-06-06",
               blockers=[], provisional=True),
    ]
    [o] = transform.latest_obligations(events, THROUGH)
    assert o["obligation_id"] == "o2" and o["first_payment_due"] == date(2026, 6, 6) and o["blockers"] == 0


def test_on_time_is_unknown_until_due():
    assert transform.on_time(None, None, THROUGH) is None
    assert transform.on_time(date(2026, 6, 15), None, THROUGH) is None
    assert transform.on_time(date(2026, 6, 9), None, THROUGH) is None
    assert transform.on_time(THROUGH, None, THROUGH) is False
    assert transform.on_time(date(2026, 6, 5), None, THROUGH) is False
    assert transform.on_time(date(2026, 6, 5), date(2026, 6, 5), THROUGH) is True
    assert transform.on_time(date(2026, 6, 5), date(2026, 6, 6), THROUGH) is False


def test_claim_facts_and_scorecard():
    silver = _silver(
        claims=[_claim(), _claim(CLM_NO="GA-2", TEAM_NM="Gulf", STAT_CD="REV"), _claim(CLM_NO="FL-3", STAT_CD="CLS")],
        payments=[
            {"PMT_ID": "P-1", "CLM_NO": "FL-1", "PAID_DT": "2026-06-03", "PMT_AMT": "50", "PMT_TYP": "MED", "PMT_STAT": "PAID"},
            {"PMT_ID": "P-2", "CLM_NO": "FL-1", "PAID_DT": "2026-06-05", "PMT_AMT": "900", "PMT_TYP": "IND", "PMT_STAT": "PAID"},
            {"PMT_ID": "P-3", "CLM_NO": "GA-2", "PAID_DT": "2026-06-04", "PMT_AMT": "900", "PMT_TYP": "IND", "PMT_STAT": "PEND"},
        ],
        files=[{"FILE_ID": "D-1", "CLM_NO": "FL-1", "DOC_TYP": "CLINIC_NOTE", "FILE_NM": "a.pdf",
                "RCVD_TS": "2026-06-07 08:00:00", "VER_NO": "2"}],
    )
    events = [
        _event(ev.OBLIGATION_CALCULATED, 2, claim_id="FL-1", obligation_id="o1", first_payment_due="2026-06-06", blockers=[]),
        _event(ev.OBLIGATION_CALCULATED, 2, claim_id="GA-2", obligation_id="o2", first_payment_due="2026-06-07", blockers=[]),
        _event(ev.REVIEW_PREPARED, 2, claim_id="FL-1"),
        _event(ev.INTAKE_ITEM_RECEIVED, 3, intake_id="i1"),
    ]
    obligations = transform.latest_obligations(events, THROUGH)
    facts = {f["claim_id"]: f for f in transform.claim_facts(silver, obligations, events, THROUGH)}
    assert facts["FL-1"]["first_comp_payment_on"] == date(2026, 6, 5)
    assert facts["FL-1"]["on_time"] is True and facts["FL-1"]["days_notice_to_first_payment"] == 4
    assert facts["GA-2"]["on_time"] is False and facts["GA-2"]["payments_paid"] == 0
    assert facts["FL-1"]["reviews_prepared"] == 1 and facts["FL-1"]["documents"] == 1

    rows = transform.kpis(list(facts.values()), silver, events, THROUGH)
    get = {(r["metric"], r["dim_value"]): r["value"] for r in rows}
    assert get[("claims_open", "all")] == 2
    assert get[("first_payments_due", "all")] == 2 and get[("first_payments_on_time", "all")] == 1
    assert get[("first_payment_on_time_rate", "Southeast")] == 1.0
    assert get[("first_payment_on_time_rate", "Gulf")] == 0.0
    assert get[("intake_items_received", "all")] == 1
    assert get[("documents_received_7d", "Southeast")] == 1

    card = transform.scorecard(rows, THROUGH)
    assert (card["due"], card["on_time"], card["on_time_rate"], card["claims_open"]) == (2, 1, 0.5, 2)
