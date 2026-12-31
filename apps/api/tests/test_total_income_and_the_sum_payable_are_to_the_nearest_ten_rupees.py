"""Total income, and what is left to pay or refund, to the nearest ten rupees (POST-A-928).

WHAT WAS WRONG
    Neither was rounded. Section 288A of the 1961 Act rounds the total income and says the rounded figure "shall be deemed to be the total
    income"; section 288B rounds "any amount payable, and the amount of refund due"; section 516 of the 2025 Act says both. So a computation
    could differ from the portal's by a few rupees, and an income Rs 4 above the rebate's limit lost the whole rebate.

WHAT THIS HOLDS
    * the rounding is the sections' own words: paise ignored, a last figure of five or more up;
    * the rounded total is what the rebate, the slabs and a firm's or a company's rate are applied to; a gain keeps its own figure;
    * one figure is rounded at the end, and the tax, the surcharge and the cess are not;
    * tax deducted from a salary is not rounded (Circular 24/2022, paragraph 4.6.8(e));
    * the challan with the return is for tax, interest and fee together, rounded once, and paying it leaves nothing owing;
    * the printed sheet shows each rounding as a line, and a computation saved before this still prints.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from domain.income_tax import rounding, self_assessment as sa
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.payroll import declarations
from domain.reporting import computation_sheet as sheet
from models.income_tax_requests import ComputeITRRequest
from routers.income_tax import compute_itr

RS = 100
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _compute(**kw):
    return ITREngine().compute(ITRComputeRequest(**{"fy": "2025-26", "use_new_regime": True, **kw}))


def _saved(**req):
    answer = compute_itr(ComputeITRRequest(**{"entity_type": "Individual", "fy": "2025-26", **req}),
                         current_user={"firm_id": "f", "id": "u1", "role": "Partner"})["data"]
    return {"financial_year": answer["fy"], "version": 1, "status": "draft", "created_at": "2026-12-27T06:00:00+00:00", "computation_json": answer}


def test_the_sections_say_what_the_module_says_they_say():
    old = " ".join((SOURCES / "ita-1961-pages-1001-1100.txt").read_text(encoding="utf-8").split())
    new = " ".join((SOURCES / "income-tax-act-2025.txt").read_text(encoding="utf-8").split())
    circular = " ".join((SOURCES / "cbdt-circular-24-2022-salary-tds.txt").read_text(encoding="utf-8").split())
    assert "the amount so rounded off shall be deemed to be the total income of the assessee for the purposes of this Act" in old
    assert "288B. Any amount payable, and the amount of refund due, under the provisions of this Act shall be rounded off to the nearest multiple of ten rupees" in old
    assert "516. The amount of total income computed or any amount payable or" in new
    assert "without rounding- off of TDS also" in circular


@pytest.mark.parametrize("paise,rounded", [
    (15_288 * RS, 15_290 * RS), (15_284_99, 15_280 * RS), (15_285 * RS, 15_290 * RS),
    (4_99, 0), (5 * RS, 10 * RS), (0, 0), (10 * RS, 10 * RS), (-15_288 * RS, -15_290 * RS), (-4_99, 0), (-15_284_99, -15_280 * RS)])
def test_the_rounding_is_the_sections_own(paise, rounded):
    assert rounding.nearest_ten_rupees(paise) == rounded


def test_an_income_a_few_rupees_over_the_rebates_limit_keeps_the_rebate():
    """Rs 12,00,004 is a total income of Rs 12,00,000, which the section 87A rebate reaches; Rs 12,00,005 is Rs 12,00,010 and pays Rs 10 with cess."""
    within, over = _compute(other_income_paise=12_00_004 * RS), _compute(other_income_paise=12_00_005 * RS)
    assert (within.taxable_income_paise, within.total_income_rounding_paise, within.total_tax_paise) == (12_00_000 * RS, -4 * RS, 0)
    assert (over.taxable_income_paise, over.total_tax_paise) == (12_00_010 * RS, 10_40)


def test_the_gain_keeps_its_own_figure_and_the_slabs_take_the_rounding():
    r = _compute(other_income_paise=20_00_003 * RS, capital_gains_stcg_paise=1_00_004 * RS)
    assert r.taxable_income_paise == 21_00_010 * RS and r.total_income_rounding_paise == 3 * RS
    assert next(ln for ln in r.capital_gains_lines if ln["charged_paise"])["charged_paise"] == 1_00_004 * RS
    alone = _compute(other_income_paise=20_00_006 * RS, capital_gains_stcg_paise=1_00_004 * RS)
    assert r.tax_before_cess_paise == alone.tax_before_cess_paise


@pytest.mark.parametrize("kind", ["firm", "domestic_company"])
def test_a_firm_and_a_company_are_charged_on_the_rounded_total(kind):
    r = _compute(assessee_kind=kind, business_income_paise=10_00_006_50, tds_deducted_paise=1_00_000 * RS)
    assert r.taxable_income_paise == 10_00_010 * RS and r.tax_before_cess_paise == 10_00_010 * RS * 30 // 100
    exact = r.total_tax_paise - r.tds_and_advance_paise
    assert exact % 1_000 and r.net_payable_paise == rounding.nearest_ten_rupees(exact) == exact + r.net_payable_rounding_paise


def test_only_the_last_figure_is_rounded_and_a_refund_is_rounded_by_its_size():
    r = _compute(other_income_paise=14_00_000 * RS, tds_deducted_paise=1_00_003_00)
    assert r.total_tax_paise == r.tax_before_cess_paise + r.surcharge_paise + r.cess_paise == 93_600 * RS
    assert r.net_payable_paise == -6_400 * RS and r.net_payable_rounding_paise == 3 * RS


def test_tax_withheld_from_a_salary_is_not_rounded_but_the_income_is():
    withheld = declarations.annual_tax_paise(decl=None, projected_annual_salary_paise=18_07_013 * RS, fy="2025-26", verified_only=False)
    on_the_rounded_income = _compute(gross_salary_paise=18_07_010 * RS).total_tax_paise
    assert withheld == on_the_rounded_income and withheld % 1_000


# ── the challan that goes with the return ───────────────────────────────────────────────────────────────────────────────────────────

def _challan(total):
    return {"total_paise": total, "challan_serial_no": "1", "minor_head": "300"}


@pytest.mark.parametrize("tax,interest,fee,payable", [
    (15_288 * RS, 0, 0, 15_290 * RS), (15_288 * RS, 456 * RS, 0, 15_740 * RS), (0, 1_003 * RS, 0, 1_000 * RS), (0, 0, 1_000 * RS, 1_000 * RS),
    (2 * RS, 1 * RS, 1 * RS, 0)])
def test_the_three_together_are_rounded_once_and_paying_that_settles_them(tax, interest, fee, payable):
    p = sa.position(financial_year="2025-26", challans=[_challan(payable)], tax_due_paise=tax, interest_due_paise=interest, fee_due_paise=fee)
    assert p.amount_payable_paise == payable == p.to_dict()["amount_payable_paise"]
    assert p.appropriation.is_fully_paid and sa.SECTION_140A_3_DEFAULT not in p.gaps


def test_a_short_challan_still_leaves_the_tax_short():
    p = sa.position(financial_year="2025-26", challans=[_challan(15_280 * RS)], tax_due_paise=15_288 * RS)
    assert p.appropriation.tax_outstanding_paise == 10 * RS and sa.SECTION_140A_3_DEFAULT in p.gaps


def test_nothing_is_said_to_be_payable_while_no_tax_is_stated():
    assert sa.position(financial_year="2025-26", challans=[_challan(10_000)]).amount_payable_paise is None


# ── what a person is shown ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _lines(doc):
    return {row.cells[0]: row.cells[1] for table in doc.tables for row in table.rows}


@pytest.mark.parametrize("fy,income_law,payable_law", [("2025-26", "§288A", "§288B"), ("2026-27", "Income-tax Act 2025 §516", "Income-tax Act 2025 §516")])
def test_the_answer_and_the_sheet_name_the_rounding_and_its_own_years_section(fy, income_law, payable_law):
    saved = _saved(fy=fy, other_income_paise=20_00_006 * RS, tds_deducted_paise=1_000 * RS)
    c = saved["computation_json"]
    assert c["income"]["rounding_note"] == f"₹20,00,006.00 rounded to the nearest ₹10 ({income_law})."
    assert c["payable"]["rounding_note"].endswith(f"rounded to the nearest ₹10 ({payable_law}).")
    got = _lines(sheet.document(saved))
    assert got[f"Rounded to the nearest ten rupees ({income_law})"] in (c["income"]["rounding_paise"], c["payable"]["rounding_paise"])
    assert got["Total income"] == 20_00_010 * RS


def test_a_figure_that_was_already_a_multiple_of_ten_has_no_line_and_no_sentence():
    saved = _saved(other_income_paise=12_00_000 * RS)
    assert not saved["computation_json"]["income"]["rounding_note"] and not saved["computation_json"]["payable"]["rounding_note"]
    assert not [words for words in _lines(sheet.document(saved)) if words.startswith("Rounded")]


def test_a_computation_saved_before_the_rounding_still_prints():
    old = copy.deepcopy(_saved(other_income_paise=20_00_006 * RS))
    c = old["computation_json"]
    c["income"]["taxable_income_paise"] -= c["income"].pop("rounding_paise")
    c["payable"]["net_payable_paise"] -= c["payable"].pop("rounding_paise")
    assert _lines(sheet.document(old))["Total income"] == 20_00_006 * RS
