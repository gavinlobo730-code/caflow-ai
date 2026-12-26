"""The TDS interest rates and the late-statement fee are held to the stored text of both Acts.

Read on 18-12-2026 (IST), POST-A-732 step 4 (code.md Part 4 row 7):

- 1961 Act s.201(1A): "(i) at one per cent for every month or part of a month ... (ii) at one and one-half per cent for
  every month or part of a month", stored at docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt;
- 2025 Act s.398(3)(a): "(i) at 1% for every month or part of a month ... (ii) at 1.5% for every month or part of a
  month", stored at docs/compliance/sources/income-tax/income-tax-act-2025.txt;
- 1961 Act s.234E(1) and (2): "a sum of two hundred rupees for every day during which the failure continues" and "shall
  not exceed the amount of tax deductible or collectible", stored at ita-1961-pages-0801-0900.txt;
- 2025 Act s.427(1) and (2)(a): "a sum of Rs 200 for every day" and "not exceed the amount of tax deductible or
  collectible".

How a month is counted is NOT in either text and stays two readings shown side by side (POST-A-726 (3)); this test holds
only the figures the words give.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

from domain.tds import interest

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_1961_act_gives_one_and_one_and_a_half_per_cent_a_month():
    text = _flat("ita-1961-pages-0701-0800.txt")
    assert ("(i) at one per cent for every month or part of a month on the amount of such tax from the date on which such "
            "tax was deductible to the date on which such tax is deducted") in text
    assert ("(ii) at one and one-half per cent for every month or part of a month on the amount of such tax from the date "
            "on which such tax was deducted to the date on which such tax is actually paid") in text


def test_the_2025_act_gives_the_same_two_rates():
    text = _flat("income-tax-act-2025.txt")
    assert "398. (1) If a person" in text
    assert "(i) at 1% for every month or part of a month on the amount of such tax from the date on which such tax was deductible" in text
    assert "(ii) at 1.5% for every month or part of a month on the amount of such tax from the date on which such tax was deducted" in text


def test_the_module_charges_the_rates_the_words_give():
    assert interest.RATE_201_1A_I_BPS == 100, "one per cent a month, s.201(1A)(i) and s.398(3)(a)(i)"
    assert interest.RATE_201_1A_II_BPS == 150, "one and one-half per cent a month, s.201(1A)(ii) and s.398(3)(a)(ii)"


def test_the_late_statement_fee_is_two_hundred_rupees_a_day_in_both_acts():
    old = _flat("ita-1961-pages-0801-0900.txt")
    assert "a sum of two hundred rupees for every day during which the failure continues" in old
    assert "(2) The amount of fee referred to in sub-section (1) shall not exceed the amount of tax deductible or collectible" in old
    new = _flat("income-tax-act-2025.txt")
    assert "a sum of ₹200 for every day during which the failure continues" in new
    assert "(a) not exceed the amount of tax deductible or collectible" in new
    assert interest.FEE_234E_PER_DAY_PAISE == 200_00


def test_the_fee_is_cut_down_to_the_tax_as_sub_section_2_says():
    fee = interest.fee_234e(financial_year="2026-27", due_date=date(2026, 7, 31), filed_on=date(2026, 8, 30), tax_deductible_paise=1_000_00)
    assert fee.days_late == 30 and fee.uncapped_paise == 30 * 200_00
    assert fee.fee_paise == 1_000_00 and fee.as_dict()["capped"]


def test_payable_before_delivery_is_cited_to_sub_section_3_not_4():
    """s.234E(3) says the fee is paid before the statement is delivered; (4) only says the section reaches statements due
    on or after 1 July 2012. The answer cited (4) until 18-12-2026."""
    old = _flat("ita-1961-pages-0801-0900.txt")
    assert ("(3) The amount of fee referred to in sub-section (1) shall be paid before delivering or causing to be delivered "
            "a statement") in old
    assert "(4) The provisions of this section shall apply to a statement" in old
    # The fourth quarter of FY 2025-26 falls due after the 2025 Act began and is still s.234E's (POST-A-855).
    fee = interest.fee_234e(financial_year="2025-26", due_date=date(2026, 5, 31), filed_on=date(2026, 8, 2), tax_deductible_paise=50_000_00)
    assert "§234E(3)" in fee.reason and "§234E(4)" not in fee.reason and "427" not in fee.reason
    new = interest.fee_234e(financial_year="2026-27", due_date=date(2026, 7, 31), filed_on=date(2026, 8, 2), tax_deductible_paise=50_000_00)
    assert "s.427(2)(b)" in new.reason and "234E" not in new.reason
