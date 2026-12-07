"""A s. 200 or s. 201 company that is a business trust's special purpose vehicle is surcharged at 25% from FY 2026-27 (POST-A-654).

The Taxation and Other Laws (Amendment) Act, 2026 (21 of 2026), s. 6, substitutes serial 9 of the Tables in s. 3(4)(b) and
s. 3(12)(b) of the Finance Act 2026: 10% for every domestic company other than a special purpose vehicle referred to in Schedule V
(Note 2), and a new serial 9A of 25% for one that is. Schedule V Note 2 of the Income-tax Act 2025 defines it as an Indian company
in which a business trust holds controlling interest. Both texts are stored under docs/compliance/sources/income-tax/. These hold
the figure, the year it starts, the sentence where nobody said which the company is, and that the words are in the stored texts.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from domain.income_tax.entity_rates import compute_entity_tax
from domain.income_tax.itr_engine import ITRComputeRequest

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
INCOME = 1_00_00_000_00  # Rs 1 crore


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("regime, rate", [("115BAA", 22), ("115BAB", 15)])
def test_a_special_purpose_vehicle_is_surcharged_at_25_percent_from_fy_2026_27(regime, rate):
    r = compute_entity_tax(total_income_paise=INCOME, entity="domestic_company", fy="2026-27", company_regime=regime,
                           special_purpose_vehicle=True)
    assert r.tax_before_surcharge_paise == INCOME * rate // 100
    assert r.surcharge_paise == r.tax_before_surcharge_paise * 25 // 100
    assert any("Sl. No. 9A" in w for w in r.workings)


@pytest.mark.parametrize("spv, words", [(False, None), (None, "Whether this one is was not recorded")])
def test_any_other_s_200_company_is_surcharged_at_10_percent_and_an_unsaid_one_is_named(spv, words):
    r = compute_entity_tax(total_income_paise=INCOME, entity="domestic_company", fy="2026-27", company_regime="115BAA",
                           special_purpose_vehicle=spv)
    assert r.surcharge_paise == r.tax_before_surcharge_paise * 10 // 100
    said = [w for w in r.workings if "special purpose vehicle" in w]
    assert (said and words in said[0]) if words else not said


def test_fy_2025_26_has_no_such_row_and_says_nothing_of_it():
    r = compute_entity_tax(total_income_paise=INCOME, entity="domestic_company", fy="2025-26", company_regime="115BAA",
                           special_purpose_vehicle=True)
    assert r.surcharge_paise == r.tax_before_surcharge_paise * 10 // 100
    assert not [w for w in r.workings if "special purpose vehicle" in w]


def test_a_normal_regime_company_is_untouched():
    plain = compute_entity_tax(total_income_paise=INCOME * 5, entity="domestic_company", fy="2026-27")
    marked = compute_entity_tax(total_income_paise=INCOME * 5, entity="domestic_company", fy="2026-27",
                                special_purpose_vehicle=True)
    assert plain == marked


def test_the_compute_request_carries_the_answer():
    assert ITRComputeRequest(fy="2026-27", assessee_kind="domestic_company", company_regime="115BAA",
                             special_purpose_vehicle=True).special_purpose_vehicle is True


def test_the_words_the_rows_rest_on_are_in_the_stored_texts():
    amendment = _flat("taxation-and-other-laws-amendment-act-2026-act-21.txt")
    assert "for serial number 9 and the entries relating thereto, the following shall be substituted" in amendment
    # The table is set in columns, so a row reads "9. 200 or 201. Every domestic 10%. company other than ..." when flattened.
    assert re.search(r"9\. 200 or 201\. Every domestic 10%\. company other than a special purpose vehicle referred to in "
                     r"Schedule V \[Note 2\]", amendment)
    assert re.search(r"9A\. 200 or 201\. Every domestic 25%\.”[;.]? company, being a special purpose vehicle referred to in "
                     r"Schedule V \[Note 2\]", amendment)
    act = _flat("income-tax-act-2025.txt")
    assert ("the expression “special purpose vehicle” means an Indian company in which the business trust holds controlling "
            "interest") in act
