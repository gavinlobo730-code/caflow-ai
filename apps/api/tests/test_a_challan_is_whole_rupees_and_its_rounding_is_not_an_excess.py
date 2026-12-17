"""A TDS challan is whole rupees, and the paise it rounds up by are not an excess (POST-A-726 (6)).

The Department's statement format, published by Protean (Form 26Q v7.8 field 27; Form 140 field F): of the challan amount, "No
fractional portion is allowed in this field (value should be integer) ... '1000.50' will not be allowed"; it "should be greater than
or equal to" the deductee tax it covers, which is "Decimal with precision value 2". So a challan rounds the exact paise sum up, and
the less-than-a-rupee left over is the format's rounding, reported under its own code so every paisa is still accounted for.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from domain.tds import challan_mapping


def _request(amount_paise: int):
    from routers.tds_workspace import CreateChallanRequest
    return CreateChallanRequest(client_id="c1", bsr_code="0510001", challan_date="2025-08-07", amount_paise=amount_paise,
                                challan_no="00001", section="194C", financial_year="2025-26", quarter="Q2")


def test_a_challan_with_paise_is_refused_in_words():
    assert _request(6_028_00).amount_paise == 6_028_00
    with pytest.raises(ValidationError, match="whole rupees"):
        _request(6_027_66)


def _deduction(i: int, paise: int) -> dict:
    return {"id": f"d{i}", "section": "194C", "on_date": "2025-07-1%d" % i, "doc_no": f"B{i}", "tds_paise": paise}


def _challan(i: int, paise: int) -> dict:
    return {"id": f"c{i}", "section": "194C", "payment_date": "2025-08-07", "challan_no": f"{i:05d}", "tds_paise": paise}


def test_a_challan_rounded_up_by_paise_is_rounding_and_not_an_excess():
    """Rs 6,027.66 deducted, Rs 6,028 deposited: 34 paise over, which is the format's rounding."""
    m = challan_mapping.assign([_deduction(1, 6_027_66)], [_challan(1, 6_028_00)])
    assert m.for_deduction("d1").deposited_paise == 6_027_66
    codes = [(g["code"], g["surplus_paise"]) for g in m.gaps]
    assert codes == [(challan_mapping.GAP_CHALLAN_ROUNDED_UP, 34)]


def test_a_rupee_or_more_over_per_challan_is_still_an_excess():
    m = challan_mapping.assign([_deduction(1, 6_027_66)], [_challan(1, 6_029_00)])
    assert [g["code"] for g in m.gaps] == [challan_mapping.GAP_CHALLAN_EXCEEDS_DEDUCTIONS]
    two = challan_mapping.assign([_deduction(1, 1_000_40), _deduction(2, 1_000_40)],
                                 [_challan(1, 1_001_00), _challan(2, 1_001_00)])
    assert [g["code"] for g in two.gaps] == [challan_mapping.GAP_CHALLAN_ROUNDED_UP], "each challan may round its own paise"
