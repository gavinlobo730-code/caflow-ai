"""An employee reports the tax others have already deducted or collected, and payroll gives credit for it (POST-A-929).

THE LAW (docs/compliance/sources/income-tax/, read 27-12-2026)
  * Section 192(2B) of the Income-tax Act 1961, substituted by s.50 of the Finance (No. 2) Act 2024 from 1 October 2024: the employee may send
    the employer "any tax deducted or collected under any other provision of Part B or Part BB", and the employer "shall take into account the
    particulars". Its proviso lets that tax, and a house property loss, reduce the deduction; nothing else may.
  * Section 392(4)(a)(v) and (b)(ii) of the Income-tax Act 2025 say the same from tax year 2026-27.
  * The forms: No. 12BAA (rule 26B) and No. 122 (rule 204 of the 2026 Rules).

WHAT WAS WRONG: the declaration took the other income and no such tax, so a bank's interest was taxed through the salary and the tax the bank
had already taken from it was not given.
"""
from __future__ import annotations

import pytest

from services.payroll import slip_engine, slip_inputs
from domain.payroll import annexure2
from domain.payroll import declarations as D

R = 100


def _decl(fy="2026-27", **k):
    return D.Declaration(employee_id="e1", fy=fy, status=D.STATUS_SUBMITTED, **k)


def _tax(decl, salary=20_00_000 * R, month=None):
    return D.withholding_tax_paise(decl=decl, projected_annual_salary_paise=salary, fy=decl.fy, verified_only=False, month=month)


def test_a_banks_tds_on_interest_is_credited_against_the_tax_on_it():
    without = _tax(_decl())
    income = _tax(_decl(other_income_declared_paise=1_00_000 * R))
    both = _tax(_decl(other_income_declared_paise=1_00_000 * R, other_tds_declared_paise=10_000 * R))
    assert income > without, "other income is still taxed through the salary"
    assert both == income - 10_000 * R


def test_tax_collected_comes_off_with_no_income_beside_it():
    """TCS on a car or a foreign remittance is taken from what somebody pays, not from income."""
    assert _tax(_decl(other_tcs_declared_paise=12_500 * R)) == _tax(_decl()) - 12_500 * R


def test_the_credit_may_go_below_the_tax_on_salary_alone_and_never_below_nothing():
    """The proviso names the two things that may reduce the salary's own tax, and this is one of them. Section 192 authorises deducting."""
    alone = _tax(_decl())
    assert _tax(_decl(other_income_declared_paise=10_000 * R, other_tcs_declared_paise=50_000 * R)) < alone
    assert _tax(_decl(other_tcs_declared_paise=alone + 1)) == 0


@pytest.mark.parametrize("fy, month, credited", [
    ("2024-25", 9, False), ("2024-25", 4, False),
    ("2024-25", 10, True), ("2024-25", 12, True), ("2024-25", 1, True), ("2024-25", 3, True), ("2024-25", None, True),
    ("2025-26", 4, True), ("2026-27", 9, True), ("2023-24", 1, False),
])
def test_the_credit_begins_on_1_october_2024(fy, month, credited):
    assert D.other_tax_credit_paise(_decl(fy, other_tds_declared_paise=5_000 * R), month) == (5_000 * R if credited else 0)
    assert D.other_tax_credit_paise(None, month) == 0


def test_a_year_before_the_law_is_refused_in_words_and_a_later_one_is_not():
    [said] = D.validate(_decl("2023-24", other_tds_declared_paise=1))
    assert "from 1 October 2024" in said and "§192(2B)" in said
    assert D.validate(_decl("2024-25", other_tds_declared_paise=1)) == []
    assert "negative" in D.validate(_decl(other_tcs_declared_paise=-1))[0]


def test_the_ca_is_told_what_is_credited_and_on_whose_word():
    [first, second] = D._other_tax_notices(_decl(other_tds_declared_paise=10_000 * R, other_tcs_declared_paise=2_000 * R))
    assert "₹12,000" in first and "Form 122, rule 204" in first and "S.392(4) of the Income-tax Act 2025" in first
    assert "no other income is" in second and "₹10,000" in second
    [old] = D._other_tax_notices(_decl("2025-26", other_tds_declared_paise=1_000 * R, other_income_declared_paise=10_000 * R))
    assert "Form 12BAA, Rule 26B" in old and "§192(2B)" in old and "October 2024" not in old
    [first_year] = D._other_tax_notices(_decl("2024-25", other_tcs_declared_paise=1_000 * R))
    assert "from the month of October 2024" in first_year
    assert D._other_tax_notices(_decl()) == []


def test_the_months_tds_spreads_the_credit_over_the_months_left():
    """§192(3): a statement given in the ninth month is settled over the months that remain."""
    common = dict(annual_gross_paise=20_00_000 * R, basic_plus_da_paise=10_00_000 * R, salary_for_80ccd2_paise=10_00_000 * R,
                  hra_received_paise=0, professional_tax_paise=0, fy="2026-27", month=12, months_already_paid=8,
                  tds_already_deducted_paise=1_20_000 * R)
    before = slip_engine._monthly_tds(declaration=_decl(), **common)
    after = slip_engine._monthly_tds(declaration=_decl(other_tcs_declared_paise=8_000 * R), **common)
    assert before - after == 2_000 * R


def test_a_run_for_september_2024_gives_no_credit_and_one_for_october_does():
    common = dict(annual_gross_paise=20_00_000 * R, basic_plus_da_paise=10_00_000 * R, salary_for_80ccd2_paise=10_00_000 * R,
                  hra_received_paise=0, professional_tax_paise=0, fy="2024-25")
    with_tax, without = _decl("2024-25", other_tcs_declared_paise=12_000 * R), _decl("2024-25")
    assert slip_engine._monthly_tds(declaration=with_tax, month=9, **common) == slip_engine._monthly_tds(declaration=without, month=9, **common)
    assert slip_engine._monthly_tds(declaration=with_tax, month=10, **common) == slip_engine._monthly_tds(declaration=without, month=10, **common) - 1_000 * R


def test_a_stored_declaration_carries_the_two_amounts_and_an_older_row_carries_nil():
    row = {"employee_id": "e1", "fy": "2026-27", "status": "submitted", "other_tds_declared_paise": 700, "other_tcs_declared_paise": 300}
    assert slip_inputs._declaration_from_rows(row, []).other_tax_paise == 1000
    assert slip_inputs._declaration_from_rows({"employee_id": "e1", "fy": "2026-27"}, []).other_tax_paise == 0


def _annexure(decl, fy="2025-26"):
    slip = {"employee_id": "e1", "basic_paise": 1_00_000 * R, "tds_paise": 5_000 * R}
    return annexure2.build_annexure_ii(
        slips=[slip] * 12, employees_by_id={"e1": {"name": "Asha", "pan": "ABCPE1234F"}}, financial_year=fy, standard_deduction_paise=75_000 * R,
        old_regime_standard_deduction_paise=50_000 * R, declarations_by_employee={"e1": decl} if decl else {})


def test_the_years_salary_detail_carries_what_was_reported():
    """Column 388A of the fourth quarter's salary detail (Protean's format, field 81), and the other income the tax was worked on."""
    ann = _annexure(_decl("2025-26", other_income_declared_paise=50_000 * R, other_tds_declared_paise=5_000 * R, other_tcs_declared_paise=1_000 * R))
    [row] = ann.rows
    assert (row.reported_other_income_paise, row.reported_other_tax_paise) == (50_000 * R, 6_000 * R)
    assert ann.totals()["reported_other_tax_paise"] == 6_000 * R
    assert row.total_tds_paise == 12 * 5_000 * R, "the tax this employer deducted is still its own"
    text = annexure2.to_csv(ann, financial_year="2025-26").decode("utf-8-sig")
    assert "Other TDS and TCS reported u/s 192(2B)" in text and "6000.00" in text
    assert "u/s 392(4)" in annexure2.to_csv(ann, financial_year="2026-27").decode("utf-8-sig")
    [nothing] = _annexure(None).rows
    assert (nothing.reported_other_income_paise, nothing.reported_other_tax_paise) == (0, 0)


def test_a_reported_house_property_loss_is_named_as_not_carried():
    old = _annexure(_decl("2025-26", regime=D.REGIME_OLD, house_property_loss_declared_paise=1_50_000 * R))
    assert any("house property loss of ₹1,50,000" in g for g in old.gaps)
    new = _annexure(_decl("2025-26", house_property_loss_declared_paise=1_50_000 * R))
    assert not any("house property loss" in g for g in new.gaps), "the new regime does not set it off, so the statement carries none"
