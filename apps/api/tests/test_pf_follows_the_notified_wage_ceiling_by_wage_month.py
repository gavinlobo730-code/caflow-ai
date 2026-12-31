"""Provident fund, pension and insurance wages follow the wage ceiling the Government notifies, by WAGE MONTH (POST-A-516).

WHAT WAS WRONG
    The three ceilings the product held (EPF wages, the employer's EPS wages, EDLI wages) were three copies of Rs 15,000 inside one
    financial-year entry, because the three old schemes each said so in their own text. The 2026 schemes (G.S.R. 525(E), 526(E) and
    527(E) of 29-06-2026) say no figure: each ties its contribution to the wage ceiling the Central Government notifies under section
    2(89) of the Code on Social Security, 2020. S.O. 5109(E) of 17-09-2026 (the e-Gazette's own copy, read on 19-11-2026) notified
    Rs 25,000 a month "with effect from the date of publication", so from 17-09-2026 every payroll run, ECR and ledger accrual that
    capped at Rs 15,000 under-deducted the employee and under-accrued the employer. A ceiling that changes on 17 September is not a
    fact about a financial year, so the year's entry could not hold it.

WHAT THE FIX DOES
    `domain/payroll/statutory.PF_WAGE_CEILINGS` is a dated table of notifications; `pf_rates_for_month` reads the ceiling for the
    wage month and `_compute_pf`, the ECR route and the Statutory Deductions projection all take it from there. The month the change
    falls INSIDE (September 2026) is worked in two parts, 16 days under Rs 15,000 and 14 under Rs 25,000, as EPFO's own FAQs do
    (questions 7 to 9, read 26-12-2026; POST-A-906). It kept Rs 15,000 throughout and was named until then, because no text read said
    which ceiling it took, so a member on Rs 25,000 or more was deducted Rs 1,800 where Rs 2,360 is due.

WHAT THIS PROVES, AND THE NEGATIVE CONTROLS (each mutant was run and the tests named fail)
    * the registry's own figures                          — change either date or figure and `test_the_notifications_are_what_the_text_says`
                                                            fails
    * a month before the change keeps Rs 15,000, a month after takes Rs 25,000, and September is EPFO's own illustration to the rupee
                                                          — make `PFRates.ceiling_for` answer `wage_ceiling_paise` always and every
                                                            September test fails
    * who the illustration does not reach is named, off the slips, at the draft and the release (`domain/payroll/ceiling_change`)
    * the whole contribution on the new ceiling, to the rupee: employee 3,000, EPS 2,083 (8.33% of 25,000 is 2,082.50, half up),
      EPF 917, EDLI 125, admin 125                        — make `_compute_pf` read `payroll_rates_for(fy).pf` and every October test
                                                            fails
    * the same through the REAL run, the real ECR and the real release-gap recompute
                                                          — take `month=` off `_pf_for_slip`'s call, or off `_build_run_ecr`'s, or
                                                            drop `_wage_ceiling_gap` from `_release_gaps` and the matching test fails
    * a property over every wage and every month of the year against an oracle written longhand here, apart from the registry
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import routers.payroll as pr
from services.payroll import contributions, fund_returns, run_builder, run_release
from domain.payroll import ceiling_change, statutory
from domain.payroll.statutory import (
    PF_WAGE_CEILINGS,
    pf_rates_for_month,
    wage_ceiling_for_month,
    wage_month_of,
)
from tests.e2e_harness import FakeDB, wire_e2e

REPO = Path(__file__).resolve().parents[3]

# ── AN ORACLE WRITTEN APART FROM THE REGISTRY ────────────────────────────────
# Longhand, with literals, so a test of "the figure is right" cannot be passed by moving both sides.


def _oracle_ceiling(year: int, month: int) -> int:
    """The ceiling on the month's first day: Rs 25,000 from October 2026, Rs 15,000 before it."""
    return 25_000_00 if (year, month) >= (2026, 10) else 15_000_00


def _oracle_wage(wages: int, year: int, month: int) -> int:
    """The wage a contribution is worked on. September 2026 is 16 days held to Rs 15,000 and 14 held to Rs 25,000."""
    if (year, month) == (2026, 9):
        thirtieths = 16 * min(wages, 15_000_00) + 14 * min(wages, 25_000_00)
        return int(Decimal(thirtieths) / 30 + Decimal("0.5"))
    return min(wages, _oracle_ceiling(year, month))


def _rupee(paise: int) -> int:
    return ((paise + 50) // 100) * 100


def _oracle_pf(capped: int) -> dict:
    employer = _rupee(capped * 1200 // 10000)
    eps = min(_rupee(capped * 833 // 10000), employer)
    return {
        "employee": _rupee(capped * 1200 // 10000),
        "employer": employer,
        "employer_eps": eps,
        "employer_epf": employer - eps,
        "edli": _rupee(capped * 50 // 10000),
        "admin": _rupee(capped * 50 // 10000),
    }


def _pf(wages: int, fy: str, month: int, **kw) -> dict:
    return contributions._compute_pf(wages, fy, month=month, **kw)


# ═════════════════════════════════════════════════════════════════════════════
# THE REGISTRY
# ═════════════════════════════════════════════════════════════════════════════

def test_the_notifications_are_what_the_text_says():
    assert [(n.effective_from, n.ceiling_paise) for n in PF_WAGE_CEILINGS] == [
        (date(2014, 9, 1), 15_000_00),
        (date(2026, 9, 17), 25_000_00),
    ]
    old, new = PF_WAGE_CEILINGS
    # Only the figure whose primary text was read is graded verified: the Rs 15,000 is the old schemes' own text and the Code
    # notification that carried it (S.O. 2702(E)) is known from secondary reports only.
    assert new.verified is True and "5109(E)" in new.source and "17-09-2026" in new.source
    assert old.verified is False


@pytest.mark.parametrize("year, month, ceiling, straddles", [
    (2025, 4, 15_000_00, False),
    (2026, 2, 15_000_00, False),
    (2026, 8, 15_000_00, False),
    (2026, 9, 15_000_00, True),        # 17-09-2026 falls inside: the ceiling on the first day, and the parts beside it
    (2026, 10, 25_000_00, False),
    (2026, 12, 25_000_00, False),
    (2027, 3, 25_000_00, False),
])
def test_a_wage_month_takes_the_ceiling_notified_for_it(year, month, ceiling, straddles):
    got = wage_ceiling_for_month(year, month)
    assert got.ceiling_paise == ceiling
    assert got.straddles is straddles
    assert got.ceiling_paise == _oracle_ceiling(year, month)


def test_the_month_the_change_falls_inside_is_sixteen_days_and_fourteen():
    got = wage_ceiling_for_month(2026, 9)
    assert got.effective_from == date(2026, 9, 17)
    assert got.parts == ((15_000_00, 16), (25_000_00, 14))
    assert wage_ceiling_for_month(2026, 8).parts == wage_ceiling_for_month(2026, 10).parts == ()


@pytest.mark.parametrize("wages, worked_on", [
    (12_000_00, 12_000_00),            # within the earlier ceiling: both parts take the whole of it
    (15_000_00, 15_000_00),
    (20_000_00, 17_333_33),            # EPFO's own figure: 8,000.00 + 9,333.33
    (25_000_00, 19_666_67),
    (40_000_00, 19_666_67),            # held to each ceiling for its own days
])
def test_a_september_wage_is_held_to_each_ceiling_for_the_days_it_was_in_force(wages, worked_on):
    r = pf_rates_for_month("2026-27", 9)
    assert min(wages, r.ceiling_for(wages)) == worked_on == _oracle_wage(wages, 2026, 9)
    # every other month answers one figure for everybody
    assert pf_rates_for_month("2026-27", 8).ceiling_for(wages) == 15_000_00
    assert pf_rates_for_month("2026-27", 10).ceiling_for(wages) == 25_000_00


def test_the_financial_year_label_and_month_number_make_the_calendar_month():
    assert wage_month_of("2026-27", 4) == (2026, 4)
    assert wage_month_of("2026-27", 12) == (2026, 12)
    assert wage_month_of("2026-27", 1) == (2027, 1)
    assert wage_month_of("2026-27", 3) == (2027, 3)
    # unknown stays unknown: no month is invented for a caller that did not say
    assert wage_month_of("2026-27", None) is None
    assert wage_month_of(None, 5) is None
    assert wage_month_of("2026-27", 0) is None
    assert wage_month_of("2026-27", 13) is None
    assert wage_month_of("garbage", 5) is None


def test_the_three_ceilings_move_together_because_the_schemes_tie_them_to_one_notification():
    for fy, month in (("2026-27", 8), ("2026-27", 10), ("2026-27", 3)):
        r = pf_rates_for_month(fy, month)
        assert r.wage_ceiling_paise == r.eps_ceiling_paise == r.edli_ceiling_paise
    assert pf_rates_for_month("2026-27", 10).wage_ceiling_paise == 25_000_00
    assert pf_rates_for_month("2026-27", 8).wage_ceiling_paise == 15_000_00


def test_a_caller_with_no_month_gets_the_years_own_figures_as_before():
    base = statutory.rates_for("2026-27").pf
    assert pf_rates_for_month("2026-27", None) == base
    assert base.wage_ceiling_paise == 15_000_00        # 1 April 2026 is before the notification
    assert pf_rates_for_month("2025-26", None).wage_ceiling_paise == 15_000_00
    # the rates did not move with the ceiling
    r = pf_rates_for_month("2026-27", 10)
    assert (r.employee_rate_bps, r.employer_rate_bps, r.eps_rate_bps, r.edli_rate_bps, r.admin_rate_bps) == (
        1200, 1200, 833, 50, 50)


def test_the_figures_here_are_the_ones_epfo_printed():
    text = " ".join((REPO / "docs/compliance/sources/labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt").read_text().split())
    for printed in ("(₹15,000 × 16/30)", "(₹20,000 × 14/30)", "₹17,333.33", "₹2,080.00", "₹1,443.87", "₹636.13", "₹86.67",
                    "SINGLE ECR", "₹9,333.33"):
        assert printed in text, printed


# ═════════════════════════════════════════════════════════════════════════════
# THE CONTRIBUTION, TO THE RUPEE
# ═════════════════════════════════════════════════════════════════════════════

def test_from_october_2026_a_member_above_the_ceiling_is_computed_on_rs_25000():
    pf = _pf(40_000_00, "2026-27", 10)
    assert pf["employee"] == 3_000_00
    assert pf["employer"] == 3_000_00
    assert pf["employer_eps"] == 2_083_00          # 8.33% of 25,000 is 2,082.50, half up
    assert pf["employer_epf"] == 917_00
    assert pf["edli"] == 125_00
    assert pf["admin"] == 125_00


def test_up_to_august_2026_the_same_member_is_still_computed_on_rs_15000():
    pf = _pf(40_000_00, "2026-27", 8)
    assert pf["employee"] == 1_800_00
    assert pf["employer"] == 1_800_00
    assert pf["employer_eps"] == 1_250_00          # 8.33% of 15,000 is 1,249.50, half up
    assert pf["employer_epf"] == 550_00
    assert pf["edli"] == 75_00
    assert pf["admin"] == 75_00


def test_september_2026_is_epfos_own_illustration_to_the_rupee():
    """Question 7, scenario C: Rs 20,000, a member of all three schemes. EPFO prints 2,080.00 / 1,443.87 / 636.13 / 86.67 / 86.67; each
    contribution is to the nearest rupee here, as in every other month."""
    got = _pf(20_000_00, "2026-27", 9)
    assert {k: got[k] for k in ("employee", "employer", "employer_eps", "employer_epf", "edli", "admin")} == {
        "employee": 2_080_00, "employer": 2_080_00, "employer_eps": 1_444_00, "employer_epf": 636_00, "edli": 87_00, "admin": 87_00}


def test_a_september_wage_above_both_ceilings_is_deducted_rs_2360_and_not_1800():
    pf = _pf(40_000_00, "2026-27", 9)
    assert (pf["employee"], pf["employer"]) == (2_360_00, 2_360_00)
    assert (pf["employer_eps"], pf["employer_epf"]) == (1_638_00, 722_00)      # 8.33% of 19,666.67 is 1,638.23
    assert (pf["edli"], pf["admin"]) == (98_00, 98_00)


def test_an_election_in_september_takes_the_whole_wage_and_the_pension_and_insurance_the_two_parts():
    pf = _pf(40_000_00, "2026-27", 9, on_actual_wages=True)
    assert (pf["employee"], pf["employer_eps"], pf["edli"], pf["admin"]) == (4_800_00, 1_638_00, 98_00, 200_00)


def test_a_wage_between_the_two_ceilings_is_computed_on_the_whole_of_itself_only_from_october():
    # Rs 20,000: above the old ceiling and below the new one
    octo = _pf(20_000_00, "2026-27", 10)
    assert octo["employee"] == 2_400_00
    assert octo["employer_eps"] == 1_666_00        # 8.33% of 20,000
    assert octo["employer_epf"] == 734_00
    assert octo["edli"] == 100_00
    assert octo["admin"] == 100_00


@pytest.mark.parametrize("wages, employee", [
    (24_999_00, _rupee(24_999_00 * 1200 // 10000)),
    (25_000_00, 3_000_00),
    (25_001_00, 3_000_00),                         # the cap bites one rupee above the new ceiling
])
def test_the_boundary_of_the_new_ceiling(wages, employee):
    assert _pf(wages, "2026-27", 11)["employee"] == employee


def test_a_wage_below_both_ceilings_does_not_move():
    for month in (8, 9, 10, 11):
        assert _pf(12_000_00, "2026-27", month) == _pf(12_000_00, "2026-27", 8)


def test_an_election_to_contribute_on_actual_wages_still_leaves_eps_and_edli_at_the_ceiling():
    pf = _pf(40_000_00, "2026-27", 10, on_actual_wages=True)
    assert pf["employee"] == 4_800_00                        # 12% of the whole wage
    assert pf["employer_eps"] == 2_083_00                    # EPS never follows the election
    assert pf["edli"] == 125_00                              # nor does EDLI
    assert pf["admin"] == 200_00                             # the admin charge follows the PF wage


@settings(max_examples=250, deadline=None)
@given(wages=st.integers(min_value=0, max_value=2_000_000_00),
       month=st.integers(min_value=1, max_value=12),
       fy=st.sampled_from(["2025-26", "2026-27"]),
       eps_eligible=st.booleans())
def test_every_wage_in_every_month_agrees_with_the_longhand_oracle(wages, month, fy, eps_eligible):
    year, cal_month = wage_month_of(fy, month)
    expected = _oracle_pf(_oracle_wage(wages, year, cal_month))
    if not eps_eligible:
        expected["employer_epf"] = expected["employer"]
        expected["employer_eps"] = 0
    got = _pf(wages, fy, month, eps_eligible=eps_eligible)
    assert {k: got[k] for k in expected} == expected


# ═════════════════════════════════════════════════════════════════════════════
# THE REAL SLIP, RUN, RELEASE CHECK AND ECR
# ═════════════════════════════════════════════════════════════════════════════

FIRM = "FIRM-PF516"
CALLER = {"firm_id": FIRM, "id": "u-1", "auth_user_id": "auth-1",
          "email": "ca@f.test", "role": "Partner"}


@pytest.fixture()
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [pr])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": "CLI", "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    d.seed("client_payroll_settings", {"id": "cps-1", "firm_id": FIRM, "client_id": "CLI",
                                       "payroll_enabled": True})
    return d


def _seed_employee(db, emp_id: str, name: str, basic: int, **kw):
    row = {"id": emp_id, "firm_id": FIRM, "client_id": "CLI", "name": name,
           "uan": "1002003004" + emp_id[-2:], "basic_paise": basic,
           "hra_percent": 0.0, "da_percent": 0.0, "other_allowances_paise": 0,
           "lta_paise": 0, "medical_paise": 0, "special_allowance_paise": 0,
           "pf_applicable": True, "eps_eligible": True, "esi_applicable": False,
           "pt_applicable": False, "is_active": True, "status": "active"}
    row.update(kw)
    return db.seed("payroll_employees", row)


def _roster(db):
    _seed_employee(db, "e-01", "Forty Thousand", 40_000_00)
    _seed_employee(db, "e-02", "Twenty Thousand", 20_000_00)
    _seed_employee(db, "e-03", "Twelve Thousand", 12_000_00)


def _run(db, month: str) -> dict:
    out = pr.create_run(run_builder.PayrollRunIn(client_id="CLI", month=month), CALLER)
    assert out["success"] is True
    return out["data"]


def _slips(db, run_id: str) -> dict:
    return {s["employee_id"]: s for s in db.rows("payroll_slips") if s["run_id"] == run_id}


def test_a_real_run_for_october_computes_every_member_on_the_new_ceiling(db):
    _roster(db)
    slips = _slips(db, _run(db, "2026-10")["id"])
    assert slips["e-01"]["pf_employee_paise"] == 3_000_00
    assert slips["e-01"]["pf_employer_eps_paise"] == 2_083_00
    assert slips["e-01"]["pf_employer_epf_paise"] == 917_00
    assert slips["e-01"]["edli_paise"] == 125_00
    assert slips["e-01"]["pf_admin_paise"] == 125_00
    assert slips["e-02"]["pf_employee_paise"] == 2_400_00
    assert slips["e-03"]["pf_employee_paise"] == 1_440_00        # Rs 12,000 is below both ceilings


def test_a_real_run_for_august_is_what_it_always_was(db):
    _roster(db)
    slips = _slips(db, _run(db, "2026-08")["id"])
    assert slips["e-01"]["pf_employee_paise"] == 1_800_00
    assert slips["e-02"]["pf_employee_paise"] == 1_800_00
    assert slips["e-03"]["pf_employee_paise"] == 1_440_00


LIMIT = "The provident fund wage limit went from ₹15,000 to ₹25,000 on 17 Sep 2026"
OUTSIDE = "recorded as outside the pension scheme"


def _said(gaps: list[str]) -> list[str]:
    return [g for g in gaps if LIMIT in g or OUTSIDE in g]


def test_a_real_run_for_september_is_in_two_parts_and_names_who_the_new_limit_may_have_brought_in(db):
    _roster(db)
    out = _run(db, "2026-09")
    slips = _slips(db, out["id"])
    assert slips["e-01"]["pf_employee_paise"] == 2_360_00
    assert slips["e-02"]["pf_employee_paise"] == 2_080_00
    assert slips["e-03"]["pf_employee_paise"] == 1_440_00        # Rs 12,000 is within both limits
    (said,) = _said(out["statutory_gaps"])
    # Only the member between the two limits can have been outside provident fund until the 17th, and EPFO's own figure is given.
    assert "Twenty Thousand" in said and "Forty Thousand" not in said and "Twelve Thousand" not in said
    assert "₹9,333.33 of wages and not ₹17,333.33" in said


def test_a_september_run_of_people_the_illustration_reaches_says_nothing(db):
    _seed_employee(db, "e-01", "Forty Thousand", 40_000_00)
    _seed_employee(db, "e-03", "Twelve Thousand", 12_000_00)
    assert _said(_run(db, "2026-09")["statutory_gaps"]) == []


def test_september_names_the_pension_the_unpaid_days_and_the_whole_wage_each_on_its_own_line(db):
    _seed_employee(db, "e-01", "No Pension", 20_000_00, eps_eligible=False)
    _seed_employee(db, "e-02", "Past Fifty Eight", 20_000_00, eps_eligible=False, date_of_birth="1960-01-01")
    _seed_employee(db, "e-03", "Whole Wage", 40_000_00, pf_on_actual_wages=True, pf_on_actual_wages_from="2026-04-01")
    _seed_employee(db, "e-04", "Joined Mid Month", 40_000_00, joining_date="2026-09-10")
    said = _said(_run(db, "2026-09")["statutory_gaps"])
    assert len(said) == 3
    pension, broken, whole = said
    assert "No Pension" in pension and "Past Fifty Eight" not in pension and "₹9,333.33 of wages" in pension
    assert "Joined Mid Month" in broken and "16 and 14 days of 30" in broken and "Whole Wage" not in broken
    assert "Whole Wage" in whole and "₹19,666.67 of wages" in whole


@pytest.mark.parametrize("month", ["2026-08", "2026-10", "2026-12", "2027-03"])
def test_a_month_the_change_does_not_fall_inside_adds_no_gap(db, month):
    _roster(db)
    assert _said(_run(db, month)["statutory_gaps"]) == []


@pytest.mark.parametrize("month, named", [("2026-08", False), ("2026-10", True), ("2027-03", True)])
def test_a_member_within_the_limit_and_outside_the_pension_is_named_until_the_record_answers(db, month, named):
    """Pension Scheme para 7(1)(iii) (G.S.R. 847(E)) from 17-09-2026. Before it nothing required it; a wage above the limit, unpaid days
    that bring one under it, and somebody past the pension age are not named."""
    _seed_employee(db, "e-01", "Outside", 20_000_00, eps_eligible=False)
    _seed_employee(db, "e-02", "Above", 40_000_00, eps_eligible=False)
    _seed_employee(db, "e-03", "Past Fifty Eight", 20_000_00, eps_eligible=False, date_of_birth="1960-01-01")
    _seed_employee(db, "e-04", "In It", 20_000_00)
    said = _said(_run(db, month)["statutory_gaps"])
    assert len(said) == (1 if named else 0)
    if named:
        assert "outside the pension scheme: Outside." in said[0] and "paragraph 7(1)(iii)" in said[0]


def test_unpaid_days_that_bring_a_higher_wage_under_the_limit_name_nobody():
    slip = {"employee_id": "e", "pf_employee_paise": 2_400_00, "pf_wages_paise": 20_000_00, "lop_days": 13}
    emp = {"e": {"name": "Above", "eps_eligible": False}}
    assert ceiling_change.gaps([slip], emp, "2026-27", 10) == []
    assert ceiling_change.gaps([{**slip, "lop_days": 0}], emp, "2026-27", 10)


def test_a_long_list_of_people_is_counted_after_ten():
    slips = [{"employee_id": str(i), "pf_employee_paise": 2_080_00, "pf_wages_paise": 20_000_00} for i in range(13)]
    (said,) = ceiling_change.gaps(slips, {str(i): {"name": f"P{i}"} for i in range(13)}, "2026-27", 9)
    assert "P9 and 3 more" in said and "P10" not in said
    assert ceiling_change.gaps(slips, {}, None, 9) == [] == ceiling_change.gaps(slips, {}, "2026-27", None)


def test_releasing_a_september_run_asks_the_same_questions_again(db):
    """What a CA saw on the draft is asked again at release: finalising a September run with such a person needs the typed reason."""
    _roster(db)
    _seed_employee(db, "e-04", "No Pension", 20_000_00, eps_eligible=False, joining_date="2026-09-10")
    out = _run(db, "2026-09")
    run = next(r for r in db.rows("payroll_runs") if r["id"] == out["id"])
    draft = _said(out["statutory_gaps"])
    assert len(draft) == 3 and _said(run_release._release_gaps(db, FIRM, run)) == draft


def test_releasing_an_october_run_carries_no_ceiling_gap(db):
    _roster(db)
    run_id = _run(db, "2026-10")["id"]
    run = next(r for r in db.rows("payroll_runs") if r["id"] == run_id)
    assert _said(run_release._release_gaps(db, FIRM, run)) == []


def _finalise_and_build(db, run_id):
    for row in db.rows("payroll_runs"):
        if row["id"] == run_id:
            row["status"] = "finalized"
    return fund_returns._build_run_ecr(db, CALLER, run_id)


def test_the_ecr_of_an_october_run_declares_wages_up_to_rs_25000(db):
    _roster(db)
    _run_row, _month, f = _finalise_and_build(db, _run(db, "2026-10")["id"])
    assert f.problems == []
    by_name = {m.name: m for m in f.members}
    forty = by_name["FORTY THOUSAND"]
    assert (forty.epf_wages, forty.eps_wages, forty.edli_wages) == (25_000, 25_000, 25_000)
    assert by_name["TWENTY THOUSAND"].epf_wages == 20_000
    assert by_name["TWELVE THOUSAND"].epf_wages == 12_000


def test_the_ecr_of_a_september_run_declares_one_line_a_member_on_the_two_parts_added_up(db):
    """Question 8: a SINGLE return. The file is in whole rupees, so 17,333.33 is declared as 17,333 and 19,666.67 as 19,667."""
    _roster(db)
    _run_row, _month, f = _finalise_and_build(db, _run(db, "2026-09")["id"])
    assert f.problems == []
    by_name = {m.name: m for m in f.members}
    assert len(f.members) == 3
    for name, declared in (("FORTY THOUSAND", 19_667), ("TWENTY THOUSAND", 17_333), ("TWELVE THOUSAND", 12_000)):
        m = by_name[name]
        assert (m.epf_wages, m.eps_wages, m.edli_wages) == (declared,) * 3, name


def test_the_ecr_of_an_august_run_declares_wages_up_to_rs_15000(db):
    _roster(db)
    _run_row, _month, f = _finalise_and_build(db, _run(db, "2026-08")["id"])
    assert f.problems == []
    by_name = {m.name: m for m in f.members}
    forty = by_name["FORTY THOUSAND"]
    assert (forty.epf_wages, forty.eps_wages, forty.edli_wages) == (15_000, 15_000, 15_000)


def test_the_statutory_deductions_projection_agrees_with_the_run_for_the_month(db):
    _roster(db)
    for month, expected in (("2026-08", 1_800_00), ("2026-09", 2_360_00), ("2026-10", 3_000_00)):
        resp = pr.statutory_position(client_id="CLI", month=month, current_user=CALLER)
        assert resp["success"] is True
        rows = {r["employee_id"]: r for r in resp["data"]["rows"]}
        assert rows["e-01"]["pf_employee_paise"] == expected, month
