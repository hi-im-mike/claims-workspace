from datetime import date
from decimal import Decimal

import pytest

from claims_adapters.legacy import mapping


@pytest.mark.parametrize("raw", ["06/01/2026", "2026-06-01", "20260601", "2026-06-01 09:12:00", "06/01/2026 09:12"])
def test_mixed_date_formats_normalize(raw):
    assert mapping.parse_date(raw) == date(2026, 6, 1)


def test_money_with_thousands_separator():
    assert mapping.parse_money("1,240.00") == Decimal("1240.00")
    assert mapping.parse_money(385.5) == Decimal("385.5")


def test_vendor_codes_do_not_leak():
    claim = mapping.to_claim({
        "CLM_NO": "FL-10428", "LOB_CD": "WC", "CLNT_ID": "client-sunbelt", "CLMNT_NM": "Elena Rivera",
        "ST_CD": "FL", "CNTY_NM": "Hillsborough", "CITY_NM": "Tampa", "LOSS_DT": "06/01/2026",
        "NOTICE_DT": "2026-06-01", "STAT_CD": "ACC", "ADJ_NM": "Jordan Lee", "TEAM_NM": "Southeast", "VER_NO": "6",
    })
    assert claim.product_line == "workers_comp"
    assert claim.status == "accepted"
    assert claim.claim_version == 6
    assert claim.jurisdiction.county == "Hillsborough"
    assert "CLM_NO" not in claim.model_dump_json()


def test_unknown_codes_map_to_unknown_instead_of_crashing():
    claim = mapping.to_claim({"CLM_NO": "X-1", "LOB_CD": "ZZ", "CLNT_ID": "c", "STAT_CD": "??", "VER_NO": "1"})
    assert claim.product_line == "unknown" and claim.status == "unknown"


def test_required_field_missing_is_explicit():
    with pytest.raises(mapping.MappingError, match="CLNT_ID"):
        mapping.to_claim({"CLM_NO": "X-1", "VER_NO": "1"})
