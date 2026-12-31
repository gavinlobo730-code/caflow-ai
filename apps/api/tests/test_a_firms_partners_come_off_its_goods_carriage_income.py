"""The proviso to section 44AE(3), and section 58(5) of the 2025 Act (POST-A-863).

A firm's salary and interest to its partners come off its goods-carriage income within section 40(b)'s conditions and limits. The answer
used to say so and take nothing off, so a firm that entered this scheme was shown more income than the section charges.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.income_tax.partner_payments import PartnerPayment, deductible, remuneration_limit_paise
from domain.income_tax.presumptive import GoodsCarriage, compute_44ae

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
LAKH = 1_00_000_00


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def test_the_texts_say_what_the_module_holds():
    old, amending, new = _flat("ita-1961-pages-0101-0200.txt"), _flat("finance-no-2-act-2024.txt"), _flat("income-tax-act-2025.txt")
    proviso = ("where the assessee is a firm, the salary and interest paid to its partners shall be deducted from the income computed "
               "under sub-section (1) subject to the conditions and limits specified in")
    assert proviso + " clause (b) of section 40" in old and proviso + " section 35(e)" in new
    assert "at the rate of twelve per cent simple interest per annum" in old and "exceeding 12% simple interest per annum" in new
    assert "on the first ₹600000 of the book profit or in case of a loss, ₹300000 or at the rate of 90% of the book profit" in new
    section_14 = amending.split("14. In section 40 of the Income-tax Act, in clause (b), in sub-clause (v)", 1)[1][:600]
    for figure in ("1st day of April, 2025", "Rs. 3,00,000", "Rs. 6,00,000", "Rs. 1,50,000"):
        assert figure in section_14


@pytest.mark.parametrize("book_profit,fy,limit", [
    (10 * LAKH, "2025-26", 5_40_000_00 + 2_40_000_00),     # 90% of the first 6 lakh, 60% of the other 4
    (2 * LAKH, "2025-26", 3 * LAKH),                       # 90% is 1.8 lakh: the least is 3 lakh
    (-1 * LAKH, "2026-27", 3 * LAKH),                      # a loss
    (0, "2025-26", 3 * LAKH),
    (6 * LAKH, "2024-25", 5_40_000_00),                    # the first year of the new figures: AY 2025-26
    (6 * LAKH, "2023-24", 2_70_000_00 + 1_80_000_00),      # the year before: 90% of 3 lakh, 60% of 3 lakh
    (1 * LAKH, "2023-24", 1_50_000_00)])
def test_the_limit_on_remuneration(book_profit, fy, limit):
    assert remuneration_limit_paise(book_profit, fy) == limit


def test_interest_above_twelve_per_cent_is_cut_to_it_and_an_unstated_rate_takes_nothing_off():
    d = deductible([PartnerPayment(interest_paise=1_50_000_00, interest_rate_bps=1500), PartnerPayment(interest_paise=60_000_00, interest_rate_bps=900),
                    PartnerPayment(interest_paise=10_000_00)], book_profit_paise=None, fy="2025-26")
    assert (d.interest_paise, d.remuneration_paise) == (1_20_000_00 + 60_000_00, 0)
    assert any("Partner 3: the rate of interest was not entered" in n for n in d.notes)


def test_salary_comes_off_for_working_partners_only_and_never_without_a_book_profit():
    partners = [PartnerPayment(remuneration_paise=4 * LAKH), PartnerPayment(remuneration_paise=2 * LAKH, is_working_partner=False)]
    d = deductible(partners, book_profit_paise=10 * LAKH, fy="2025-26")
    assert d.remuneration_paise == 4 * LAKH and any("not a working partner" in n for n in d.notes)
    assert any("partnership deed" in n for n in d.notes)
    blank = deductible(partners, book_profit_paise=None, fy="2025-26")
    assert blank.remuneration_paise == 0 and any("none was entered" in n for n in blank.notes)


TWO_TRUCKS = [GoodsCarriage(16_000, 12), GoodsCarriage(16_000, 12)]      # Rs 16,000 a month each: Rs 3,84,000


@pytest.mark.parametrize("fy,cited", [("2025-26", "section 40(b)"), ("2026-27", "section 35(e) of the Income-tax Act 2025")])
def test_the_firms_income_is_the_schemes_figure_less_its_partners(fy, cited):
    r = compute_44ae(vehicles=TWO_TRUCKS, fy=fy, book_profit_paise=4 * LAKH,
                     partners=[PartnerPayment(remuneration_paise=2 * LAKH, interest_paise=30_000_00, interest_rate_bps=1200)])
    assert r.declared_income_paise == 3_84_000_00 and r.partners_deduction_paise == 2_30_000_00
    assert r.business_income_paise == 1_54_000_00
    assert any(cited in x for x in r.reasons) and not any("nothing is taken off" in x for x in r.reasons)


def test_with_no_partner_entered_the_figure_is_as_before_and_the_answer_says_so():
    r = compute_44ae(vehicles=TWO_TRUCKS, fy="2025-26")
    assert r.business_income_paise == r.declared_income_paise == 3_84_000_00
    assert any("None was entered, so nothing is taken off" in x for x in r.reasons)


def test_more_than_the_income_is_shown_as_nil_and_said_and_a_refused_scheme_deducts_nothing():
    partner = [PartnerPayment(remuneration_paise=5 * LAKH)]
    r = compute_44ae(vehicles=TWO_TRUCKS, fy="2025-26", partners=partner, book_profit_paise=10 * LAKH)
    assert r.business_income_paise == 0 and any("whether the rest is a loss" in x for x in r.reasons)
    refused = compute_44ae(vehicles=[GoodsCarriage(16_000, 12)] * 11, fy="2025-26", partners=partner, book_profit_paise=10 * LAKH)
    assert not refused.eligible and refused.partners_deduction_paise == 0


def test_the_route_takes_the_partners_and_gives_both_figures():
    from routers import income_tax as router
    from models import income_tax_requests
    out = router.compute_presumptive_44ae(income_tax_requests.Compute44AERequest(
        fy="2025-26", vehicles=[{"gross_vehicle_weight_kg": 16_000, "months_owned": 12}], book_profit_paise=-1,
        partners=[{"remuneration_paise": 50_000_00}]), current_user={"firm_id": "f"})["data"]
    assert (out["declared_income_paise"], out["partners_deduction_paise"], out["business_income_paise"]) == (1_92_000_00, 50_000_00, 1_42_000_00)
