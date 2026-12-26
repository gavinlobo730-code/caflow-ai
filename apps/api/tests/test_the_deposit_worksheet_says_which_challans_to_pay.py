"""A month's TDS is paid on as many challans as the portal needs, and the worksheet gives them (POST-A-904).

The e-filing portal's FAQs on Form ITNS 281N (stored) say one challan never carries both a company and another payee (question 10) nor
both a resident and a non-resident (question 7), and carries up to twenty section codes (question 5). The worksheet gave one line per
section, so a CA who typed a section's figure into one challan mixed the two.
"""
from __future__ import annotations

import pathlib
from datetime import date

from domain.tds import deposit_due as dd

_FAQS = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" / "challans"
         / "efiling-itns-281n-faqs.txt")
COMPANY_PAN, PERSON_PAN = "AAACB1234C", "AAAPB1234C"


def _row(rid, section, tds, pan=PERSON_PAN, form="26Q", day="2026-11-10"):
    return {"id": rid, "section": section, "transaction_date": day, "tds_paise": tds, "surcharge_paise": 0, "cess_paise": 0,
            "payment_amount_paise": tds * 10, "status": "deducted", "deductee_name": rid, "deductee_pan": pan, "return_type": form}


def _sheet(rows, as_at=date(2026, 12, 1), challans=()):
    mapping = dd.mapping_from_register(rows, list(challans), fy="2026-27")
    return dd.build(rows, month="2026-11", due_date=date(2026, 12, 7), as_at=as_at, deposits=mapping)


def test_the_faqs_say_what_may_not_share_a_challan():
    said = " ".join(_FAQS.read_text(encoding="utf-8").split())
    assert "Separate challans must be used for Resident and Non Resident deductees." in said
    assert "Separate challans must be used for ‘Company’ deductees and ‘Other than Company’ deductees." in said
    assert "Corporation Tax (0020)" in said and "Income Tax (Other than Companies) (0021)" in said
    assert "with a maximum limit of 20 section codes per challan" in said and dd.SECTIONS_PER_CHALLAN == 20


def test_a_section_paid_to_a_company_and_to_a_person_is_two_challans():
    got = _sheet([_row("Beta Ltd", "194C", 200_00, COMPANY_PAN), _row("Asha", "194C", 100_00), _row("Ravi", "194J", 50_00)]).as_dict()
    groups = [(g["label"], g["major_head"], g["payable_paise"], [s["section"] for s in g["sections"]]) for g in got["challan_groups"]]
    assert groups == [("Residents: companies", "0020", 200_00, ["194C"]),
                      ("Residents: other than companies", "0021", 150_00, ["194C", "194J"])]
    assert got["not_placed_on_a_challan"] is None and "up to 20 section codes" in got["challan_note"]


def test_a_non_resident_is_on_a_challan_of_its_own():
    got = _sheet([_row("Overseas Inc", "195", 300_00, COMPANY_PAN, form="27Q"), _row("Beta Ltd", "194J", 10_00, COMPANY_PAN)]).as_dict()
    assert [(g["residence"], g["payable_paise"]) for g in got["challan_groups"]] == [("resident", 10_00), ("non_resident", 300_00)]
    assert dd.residence_of({"section": "195", "return_type": None}) == dd.NON_RESIDENT, "section 195 reaches nobody resident"
    assert dd.residence_of({"section": "194T", "return_type": "26Q"}) == dd.RESIDENT


def test_a_payee_with_no_pan_is_named_and_put_on_neither():
    got = _sheet([_row("Cash Contractor", "194C", 70_00, None), _row("Asha", "194C", 100_00)]).as_dict()
    assert [g["payable_paise"] for g in got["challan_groups"]] == [100_00]
    left = got["not_placed_on_a_challan"]
    assert left["payable_paise"] == 70_00 and left["payees"] == ["Cash Contractor"] and "No PAN is recorded" in left["message"]


def test_the_groups_add_up_to_what_the_worksheet_says_is_payable_interest_included():
    rows = [_row("Beta Ltd", "194C", 200_00, COMPANY_PAN), _row("Asha", "194J", 101_01), _row("X", "194H", 33_00, "APPLIEDFOR")]
    got = _sheet(rows, as_at=date(2027, 1, 20)).as_dict()
    assert got["totals"]["interest_paise"] > 0
    placed = sum(g["payable_paise"] for g in got["challan_groups"]) + got["not_placed_on_a_challan"]["payable_paise"]
    assert placed == got["totals"]["payable_paise"]


def test_a_month_that_is_paid_asks_for_no_challan():
    rows = [_row("Beta Ltd", "194C", 200_00, COMPANY_PAN)]
    challan = {"id": "c", "challan_no": "1", "section": "194C", "payment_date": "2026-12-05", "tds_paise": 200_00, "surcharge_paise": 0,
               "interest_paise": 0, "penalty_paise": 0, "total_paise": 200_00}
    got = _sheet(rows, as_at=date(2026, 12, 20), challans=[challan]).as_dict()
    assert got["challan_groups"] == [] and got["challan_note"] is None and got["not_placed_on_a_challan"] is None
