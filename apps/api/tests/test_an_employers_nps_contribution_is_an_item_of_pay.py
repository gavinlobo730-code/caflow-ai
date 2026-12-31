"""What an employer puts into an employee's National Pension System account is on the payslip, in the books, in the year's salary and in its tax (POST-B-155, migration 978).

WHAT WAS WRONG
    Payroll had no place for it. The only way in was a declaration by the EMPLOYEE under section 80CCD(2), and that took the deduction from a salary that never
    held the contribution, although section 17(1)(viii) makes it salary first: too little tax was withheld.

Figures by hand, tax year 2026-27, new regime: basic pay Rs 2,00,000 a month is Rs 24,00,000 a year, and 14% of that is Rs 3,36,000.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import HTTPException

from domain.payroll import annexure2, department_cost, employer_nps as N, register
from domain.payroll import declarations as D
from routers import payroll as P
from services.payroll import contributions, run_builder, run_release, slip_engine, slip_gaps
from tests import seams
from routers import payroll_employer_nps as doors
from services import employer_nps_service as service
from services import payslip_pdf_service
from services.phase2_journal_service import Phase2JournalService

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT, EMP = "F1", "C1", "e1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
FY, OCT = "2026-27", "2026-10"
LAKH = 1_00_000_00


def _squeezed(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_acts_say_what_the_module_says_they_say():
    old = _squeezed("income-tax/ita-1961-pages-0001-0100.txt")
    assert "(viii) the contribution made by the Central Government or any other employer in the previous year, to the account of an employee under a pension scheme" in old
    assert "to the extent it exceeds seven lakh and fifty thousand rupees in a previous year" in old
    new = _squeezed("income-tax/income-tax-act-2025.txt")
    assert "(k) the contribution made by the Central Government or any other employer in any tax year, to the account of an employee under a pension scheme" in new
    assert "any contribution paid by the employer to any pension or provident fund" in _squeezed("labour-codes/code-on-social-security-2020.txt")


# ── the month's figure ────────────────────────────────────────

def _emp(rate=None, amount=None, first=OCT, last=None, **held):
    return N.put_on({"id": EMP}, N.Held(N.Choice(first, last, rate, amount), **held))


def test_a_rate_is_on_the_basic_pay_and_da_earned_and_a_fixed_amount_needs_some():
    assert N.of_the_month(_emp(rate=1000), 1_23_456_00) == 12_346_00, "Rs 12,345.60 to the nearest rupee"
    assert N.of_the_month(_emp(amount=5_000_00), 1_23_456_00) == 5_000_00
    assert N.of_the_month(_emp(amount=5_000_00), 0) == 0, "a month with no pay carries none"
    assert N.of_the_month({"id": EMP}, 1_23_456_00) == 0


def test_the_choice_that_began_last_decides_and_an_older_one_does_not_come_back():
    rows = [{"first_month": "2026-04-01", "last_month": None, "rate_bps": 1000, "amount_paise": None},
            {"first_month": "2026-08-01", "last_month": "2026-09-01", "rate_bps": 1400, "amount_paise": None}]
    assert [getattr(N.in_force(rows, m), "rate_bps", None) for m in ("2026-03", "2026-07", "2026-09", OCT)] == [None, 1000, 1400, None]


@pytest.mark.parametrize("month, left, last, months", [(OCT, 12, None, 6), (OCT, 6, None, 6), (OCT, 6, "2026-12", 3), ("2027-03", 1, None, 1), ("2026-04", 12, "2027-06", 12)])
def test_the_years_estimate_counts_what_was_paid_and_the_months_still_to_come(month, left, last, months):
    emp = _emp(rate=1000, first="2026-04", last=last, already_paise=7_000_00)
    assert N.of_the_year(emp, 1_000_00, month=month, months_left=left) == 7_000_00 + months * 1_000_00


# ── the payslip and its tax ──────────────────────────────────────

def _slip(emp_nps: dict, **over):
    emp = {**emp_nps, "name": "Asha", "basic_paise": 2 * LAKH, "da_percent": 0, "hra_percent": 0, "pf_applicable": False, "esi_applicable": False, "pt_applicable": False}
    return slip_engine._compute_slip(emp, None, fy=FY, pt_month=10, **over)


def test_within_the_limit_it_moves_no_tax_and_no_take_home_pay():
    bare, with_nps = _slip({"id": EMP}), _slip(_emp(rate=1000))
    assert bare["tds_paise"] > 0, "or nothing below means anything"
    assert with_nps["nps_employer_paise"] == 20_000_00 and bare["nps_employer_paise"] == 0
    assert {k: v for k, v in with_nps.items() if k != "nps_employer_paise"} == {k: v for k, v in bare.items() if k != "nps_employer_paise"}


def test_what_passes_the_limit_is_taxed_as_salary():
    """40% is Rs 80,000 a month from October, Rs 4,80,000 in the year, Rs 1,44,000 above 14% of the year's Rs 24,00,000."""
    year = D.withholding_tax_paise(decl=None, projected_annual_salary_paise=24 * LAKH + 1_44_000_00, fy=FY, verified_only=False)
    assert _slip(_emp(rate=4000))["tds_paise"] == year // 12


def test_a_figure_the_employee_declared_changes_nothing_and_the_run_says_so():
    declared = D.Declaration(employee_id=EMP, fy=FY, regime="new", status="submitted",
                             items=[D.DeclarationItem(section=D.SECTION_80CCD2, amount_declared_paise=2 * LAKH)])
    assert _slip({"id": EMP}, declaration=declared)["tds_paise"] == _slip({"id": EMP})["tds_paise"]
    said = slip_gaps._employer_nps_gaps([{"employee_id": EMP}], {EMP: {"id": EMP, "name": "Asha"}}, OCT, FY, {EMP: declared})
    assert len(said) == 1 and "none is recorded in payroll" in said[0] and "s.124(1)" in said[0]
    both = slip_gaps._employer_nps_gaps([{"employee_id": EMP, "nps_employer_paise": 1}], {EMP: {**_emp(rate=1000), "name": "Asha"}}, OCT, FY, {EMP: declared})
    assert len(both) == 1 and "not counted a second time" in both[0]


def test_contributions_past_the_years_limit_are_named_and_not_worked():
    row = {"employee_id": EMP, "nps_employer_paise": 80_000_00, "pf_employer_paise": 24_000_00}
    asha = {**_emp(rate=4000, first="2026-04", already_paise=4_80_000_00), "name": "Asha"}
    (said,) = slip_gaps._employer_nps_gaps([row], {EMP: asha}, OCT, FY, {})
    assert "₹12,48,000" in said and "₹7,50,000" in said and "s.17(1)(h)" in said, said
    assert slip_gaps._employer_nps_gaps([{**row, "nps_employer_paise": 0}], {EMP: {"id": EMP, "name": "Asha"}}, OCT, FY, {}) == []


def test_it_counts_in_the_one_half_only_where_the_employers_provident_fund_does():
    parts = dict(basic_paise=40_000_00, da_paise=0, hra_paise=38_000_00, lta_paise=0, medical_paise=0, special_allowance_paise=0, other_allowances_paise=0,
                 own_wages_paise=0, own_excluded_paise=0, fy=FY, month=10)
    emp = {**_emp(rate=1000), "pf_applicable": True, "eps_eligible": True}
    counted, left_out = (contributions._pf_wage(emp, parts, client_pf=contributions.ClientPf(c)) for c in (True, False))
    # Rs 38,000 of HRA, the provident fund's Rs 3,000 and Rs 4,000 here are Rs 45,000 left out of Rs 85,000: Rs 2,500 past the half.
    assert (left_out.base.wages_paise, counted.base.wages_paise) == (40_000_00, 42_500_00)


# ── the run, the release and the books ───────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P, doors])
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    seams.put(monkeypatch, (P, doors), "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(service.db_provider, "privileged_for", lambda _db: db)
    monkeypatch.setattr(service.db_provider, "service_db_or_503", lambda _what: db)
    db.logged = []
    monkeypatch.setattr(service, "log_event", lambda *a, **k: db.logged.append((a, k)))
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: None)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for i, name in ((EMP, "Asha"), ("e2", "Bala")):
        db.seed("payroll_employees", {"id": i, "name": name, "basic_paise": 2 * LAKH, "pf_applicable": False, "esi_applicable": False, "pt_applicable": False,
                                      "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True, "joining_date": "2024-04-01"})
        db.seed("attendance", {"firm_id": FIRM, "employee_id": i, "month": 10, "year": 2026, "working_days": 26, "days_present": 26,
                               "casual_leaves": 0, "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    return db


def _recorded(db, **over):
    db.seed("payroll_employer_nps", {"id": "n1", "firm_id": FIRM, "client_id": CLIENT, "employee_id": EMP, "first_month": "2026-10-01", "last_month": None,
                                     "rate_bps": 1000, "amount_paise": None, "note": None, **over})


def _run(db):
    made = P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=OCT), current_user=USER)
    assert made["success"], made
    return db.rows("payroll_runs")[-1]


def test_the_run_keeps_it_on_the_payslip_and_the_books_owe_it(world):
    _recorded(world)
    run = _run(world)
    slips = {s["employee_id"]: s for s in world.rows("payroll_slips")}
    assert (slips[EMP]["nps_employer_paise"], slips["e2"]["nps_employer_paise"], run["total_nps_paise"]) == (20_000_00, 0, 20_000_00)
    contribution = Phase2JournalService._payroll_employer_contribution(world, run)
    lines = Phase2JournalService._build_payroll_lines({k: k for k in ("salary_exp", "net", "pf", "esi", "pt", "tds", "loans", "lwf", "nps", "own", "employer_contribution")},
                                                      run, contribution)
    assert contribution == 20_000_00
    assert [l["credit_paise"] for l in lines if l["account_id"] == "nps"] == [20_000_00]
    assert [l["debit_paise"] for l in lines if l["account_id"] == "employer_contribution"] == [20_000_00]
    assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines)


def test_a_record_made_or_changed_after_the_draft_is_said_at_the_release_until_it_is_recomputed(world):
    run = _run(world)
    _recorded(world)
    said = [g for g in run_release._release_gaps(world, FIRM, run) if "NPS" in g]
    assert len(said) == 1 and "Asha, October 2026" in said[0] and "Recompute the run" in said[0]


def test_the_payslip_the_register_and_the_department_table_show_it(world):
    slip = {"pf_employer_paise": 0, "nps_employer_paise": 20_000_00}
    rows, total = payslip_pdf_service.employer_contribution_lines(slip)
    assert ["National Pension System (Employer)", "Rs.20,000.00"] in rows and total == 20_000_00
    assert ("NPS (employer)", "nps_employer_paise") in register.COLUMNS
    assert "nps_employer_paise" in department_cost.EMPLOYER_COST_FIELDS


# ── the year's salary statement ──────────────────────────────────

@pytest.mark.parametrize("regime, allowed", [("new", 3_36_000_00), ("old", 2_40_000_00)])
def test_the_years_salary_holds_it_and_its_deduction_stops_at_the_regimes_limit(regime, allowed):
    slips = [{"employee_id": EMP, "basic_paise": 2 * LAKH, "nps_employer_paise": 40_000_00, "tds_paise": 1}] * 12
    declared = D.Declaration(employee_id=EMP, fy=FY, regime=regime, status="submitted", proofs_verified=True,
                             items=[D.DeclarationItem(section=D.SECTION_80CCD2, amount_declared_paise=LAKH, amount_verified_paise=LAKH, status="verified")])
    ann = annexure2.build_annexure_ii(slips=slips, employees_by_id={EMP: {"name": "Asha", "pan": "ABCPR1234K"}}, financial_year=FY, standard_deduction_paise=75_000_00,
                                      old_regime_standard_deduction_paise=50_000_00, declarations_by_employee={EMP: declared})
    (row,) = ann.rows
    assert row.salary_17_1_paise == 28_80_000_00
    assert (row.employer_nps_paise, row.employer_nps_deducted_paise, row.chapter_vi_a_paise) == (4_80_000_00, allowed, allowed), "the declared line is not added to it"


# ── the record ───────────────────────────────────────────

def _body(**over):
    return doors.EmployerNpsIn(**{"client_id": CLIENT, "employee_id": EMP, "first_month": OCT, "rate_bps": 1000, **over})


def test_a_contribution_is_recorded_read_stopped_and_removed_and_each_is_logged(world):
    kept = doors.record_employer_nps(_body(), current_user=USER)["data"]
    listed = doors.list_employer_nps(CLIENT, EMP, current_user=USER)["data"]
    assert [r["id"] for r in listed["rows"]] == [kept["id"]] and "14% under the new tax regime and 10% under the old one" in listed["notes"]["tax"]
    doors.stop_employer_nps(kept["id"], doors.StopEmployerNpsIn(client_id=CLIENT, last_month="2026-12"), current_user=USER)
    assert world.rows("payroll_employer_nps")[0]["last_month"] == "2026-12-01"
    assert doors.remove_employer_nps(kept["id"], CLIENT, current_user=USER)["data"] == {"removed": 1}
    assert [a[0][3] for a in world.logged] == ["create", "update", "delete"]


@pytest.mark.parametrize("over, words", [
    ({"amount_paise": 100_00}, "not both"), ({"rate_bps": None}, "not both"), ({"rate_bps": 0}, "above 0"), ({"rate_bps": None, "amount_paise": 150}, "whole rupees"),
    ({"last_month": "2026-09"}, "cannot be before the first")])
def test_what_cannot_be_is_refused_in_words(world, over, words):
    with pytest.raises(HTTPException) as refused:
        doors.record_employer_nps(_body(**over), current_user=USER)
    assert refused.value.status_code == 422 and words in refused.value.detail


def test_a_released_month_keeps_what_was_paid_in_it(world):
    _recorded(world)
    _run(world)["status"] = "finalized"
    for act in (lambda: doors.record_employer_nps(_body(first_month="2026-09"), current_user=USER), lambda: doors.remove_employer_nps("n1", CLIENT, current_user=USER)):
        with pytest.raises(HTTPException) as refused:
            act()
        assert refused.value.status_code == 409 and "October 2026 is released" in refused.value.detail
    assert service.of_the_released_months(world, FIRM, CLIENT, "2026-11") == {EMP: (20_000_00, 2 * LAKH), "e2": (0, 2 * LAKH)}
    assert service.of_the_released_months(world, FIRM, CLIENT, OCT) == {}
