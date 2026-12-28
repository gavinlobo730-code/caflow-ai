"""An individual or a HUF pays the tax on a non-resident's land or building with Form 141 from 1 October 2026 (POST-A-951).

The non-residents' statement and the monthly challan both carried such a payment with nothing said. The rule is read from the stored amendment; what was
bought is not recorded, so the payments it could be are named and none is taken out.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.tds import deposit_due as dd, property_from_non_resident as prop
from domain.tds.statement_file import formats, non_resident

RULES = (Path(__file__).parents[3] / "docs/compliance/sources/income-tax/rules-2026-amendments/amendment-05-notification-121-2026.txt").read_text(encoding="utf-8")


def _payee(**over) -> dict:
    return {"deductee_name": "Ravi Menon", "deductee_pan": "ABCPM1234D", "payment_date": "2026-11-10", "tds_deducted_paise": 12_50_000_00, "income_nature": "ltcg_112", **over}


def _row(**over) -> dict:
    return {"id": "r1", "section": "195", "deductee_name": "Ravi Menon", "deductee_pan": "ABCPM1234D", "return_type": "27Q", "transaction_date": "2026-11-10",
            "payment_amount_paise": 1_00_00_000_00, "tds_paise": 12_50_000_00, "nature_of_payment": "ltcg_112", **over}


def _sheet(entity_type, *rows):
    return dd.build(rows, month="2026-11", due_date=date(2026, 12, 7), as_at=date(2026, 12, 1), entity_type=entity_type)


def test_the_rule_is_the_stored_amendments():
    text = " ".join(RULES.split())
    assert "They shall come into force on the 1st day of October, 2026" in text and prop.IN_FORCE_FROM == date(2026, 10, 1)
    assert "section 393(2)[Table: Sl. No. 17]) and where such consideration is paid or credited by a resident individual or Hindu undivided family" in text
    assert "section 393(2) [Table Sl. No. 17], where a resident individual or Hindu undivided family is required to deduct tax at source" in text
    for said in (prop.ON_THE_WORKSHEET, prop.on_the_statement("X")):
        assert "218(3)(e)" in said and "219(5)(e)" in said and "thirty days" in said and "What was bought is not recorded" in said


@pytest.mark.parametrize("entity,named", [("Individual", True), ("HUF", True), ("Proprietorship", True), ("Private Limited", False), ("LLP", False), (None, False)])
def test_the_worksheet_names_it_for_an_individual_or_huf_and_keeps_the_figure(entity, named):
    sheet = _sheet(entity, _row())
    gap = [g for g in sheet.statutory_gaps if g["kind"] == dd.GAP_MAY_BE_FORM_141]
    assert bool(gap) is named and (not named or gap[0]["deductees"] == ["Ravi Menon"])
    assert sheet.sections[0].tax_paise == 12_50_000_00, "named, and still counted: nobody has said it was a property"


@pytest.mark.parametrize("over", [{"transaction_date": "2026-09-30"}, {"nature_of_payment": "royalty"}, {"nature_of_payment": "ltcg_112a"}, {"tds_paise": 0},
                                  {"return_type": "26Q", "section": "194C"}])
def test_a_payment_it_cannot_be_is_not_named(over):
    assert not [g for g in _sheet("Individual", _row(**over)).statutory_gaps if g["kind"] == dd.GAP_MAY_BE_FORM_141]


def test_the_statement_file_says_it_beside_the_file():
    kept = [_payee(), _payee(deductee_name="A Consultant", income_nature="fees_for_technical_services"), _payee(deductee_name="Early Seller", payment_date="2026-09-30")]
    said = non_resident.notes(formats.ACT_2025, kept, [], "Individual")
    mine = [n for n in said if "Form 141" in n]
    assert len(mine) == 1 and mine[0].endswith("this payment does not belong in this file: Ravi Menon.")
    assert not [n for n in non_resident.notes(formats.ACT_2025, kept, [], "Private Limited") if "Form 141" in n]
