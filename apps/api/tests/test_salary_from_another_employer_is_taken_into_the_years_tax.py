"""Salary from another employer in the same year is taken into this employer's deduction (POST-A-084, migration 901).

WHAT WAS WRONG
    An employee who joins part-way through a year may furnish the salary the earlier employer paid and the tax it deducted, and
    the new employer must take both into account. Payroll held no such record, so the joiner's tax was worked on this employer's
    pay alone: Rs 1,50,000 a month from October after Rs 9,00,000 elsewhere was withheld NOTHING (Rs 9,00,000 here is under the
    rebate) where the year's income of Rs 18,00,000 bears Rs 1,50,800.

THE TEXTS (read 25-12-2026, docs/compliance/sources/)
    s.192(2) of the Income-tax Act 1961 and Rule 26A (Form No. 12B); s.392(4) of the Income-tax Act 2025 and rule 204 of the
    Income-tax Rules 2026 (Form No. 122); s.16 and s.19 for the deductions from salary; Protean's file format for the Q4 salary
    detail record for the statement's own arithmetic. Each is pinned below.

THE ONE READING THAT IS NOT SETTLED
    s.392(4)(b) of the 2025 Act. Where the other employer's figures would LOWER this employer's month below what its own salary
    bears, a 2025-Act year is withheld on this employer's salary alone and the run says so; a 1961-Act year takes the figures as
    furnished.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import pytest
from fastapi import HTTPException

from domain.payroll import declarations as decl_domain
from domain.payroll import other_employer as O
from domain.payroll.annexure2 import ANNEXURE_II_COLUMNS, build_annexure_ii, to_csv
from domain.tds import vocabulary
from routers import payroll as P
from models import payroll_requests
from services.payroll import attendance_sheet, opening_figures, other_employer_pay, run_builder, run_release, slip_engine, slip_inputs, tax_projection
from tests import seams

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT, EMP = "F1", "C1", "e1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}


def _flat(relative: str) -> str:
    text = (SOURCES / relative).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", text.replace("“", '"').replace("”", '"'))


# ── the texts ───────────────────────────────────────────────────────────────

def test_section_192_2_makes_the_employer_take_the_furnished_details_into_account():
    act = _flat("income-tax/ita-1961-pages-0701-0800.txt")
    assert re.search(r'such details of the income under the head "Salaries" due or received by him from the other employer or '
                     r'employers, the tax deducted at source therefrom', act)
    assert ("thereupon the person responsible for making the payment referred to above shall take into account the details so "
            "furnished for the purposes of making the deduction under sub-section (1)") in act
    rules = _flat("income-tax/income-tax-rules-1962-part-4.txt")
    assert re.search(r'26A\. \(1\) The assessee may furnish .{0,400}of any tax deducted at source from such income in Form No\. 12B\.',
                     rules)
    assert O.form_for("2025-26") == ("Form 12B", "Rule 26A", "section 192(2)")
    assert O.form_for("2024-25")[0] == "Form 12B"


def test_the_2025_act_names_the_same_particulars_and_the_2026_rules_name_form_122():
    act = _flat("income-tax/income-tax-act-2025.txt")
    assert re.search(r'shall take into account the following particulars furnished by the assessee, at his option, .{0,200}such '
                     r'particulars shall have an effect of increasing or decreasing the tax to be deducted', act)
    assert re.search(r'\(i\) any income under the head "Salaries" due or received by the assessee, from any other employer or '
                     r'employers during the tax year;', act)
    assert re.search(r'\(v\) any tax deducted or collected at source under this Chapter for the same tax year;', act)
    rules = _flat("income-tax/income-tax-rules-2026-pages-201-300.txt")
    assert re.search(r'204\. \(1\) The assessee may furnish the following particulars in Form No\. 122 to the person responsible '
                     r'for making the payment referred to in sub-section \(1\) of section 392', rules)
    assert O.form_for("2026-27") == ("Form 122", "rule 204 of the Income-tax Rules 2026", "section 392(4) of the Income-tax Act 2025")
    # Which Act governs a year is the TDS vocabulary's to say (the Act's s.1(3)), and this rule asks it.
    assert "it shall come into force on the 1st April, 2026" in act and vocabulary.COMMENCEMENT == date(2026, 4, 1)
    assert vocabulary.other_employer_particulars(fy_label="2026-27") == O.form_for("2026-27")
    assert vocabulary.other_employer_particulars(fy_label="2025-26") == O.form_for("2025-26") == O.form_for(None)


def test_the_words_the_open_reading_turns_on_are_the_acts_own():
    act = _flat("income-tax/income-tax-act-2025.txt")
    assert re.search(r'\(b\) the tax deductible from income under the head "Salaries" shall not be reduced in any case, except on '
                     r'account of.{0,6}\(i\) loss under the head "Income from house property"; and \(ii\) the tax deducted and '
                     r'collected as per other provisions of this Chapter\.', act)
    assert O.floor_applies("2026-27") and O.floor_applies("2027-28")
    assert not O.floor_applies("2025-26") and not O.floor_applies(None)
    said = O.held_sentence("Asha", "2026-10", 13_700_00, 25_133_33)
    assert '"shall not be reduced in any case"' in said and "is not confirmed" in said and "₹25,133" in said and "₹13,700" in said


def test_the_deductions_from_salary_are_made_once_on_the_head():
    old = _flat("income-tax/ita-1961-pages-0001-0100.txt")
    assert ('16. The income chargeable under the head "Salaries" shall be computed after making the following deductions') in old
    assert "(ia) a deduction of fifty thousand rupees or the amount of the salary, whichever is less" in old
    assert ("(iii) a deduction of any sum paid by the assessee on account of a tax on employment within the meaning of clause (2) "
            "of article 276 of the Constitution") in old
    new = _flat("income-tax/income-tax-act-2025.txt")
    assert re.search(r'19\. \(1\) The income chargeable under the head "Salaries" shall be computed .{0,40}after making the '
                     r'deductions', new)


def test_the_salary_statement_adds_the_reported_salary_and_the_reported_tax():
    layout = _flat("protean/file_format_24q_regular_q4_version_7.5_27052025_201112.xls.txt")
    assert "Total amount of salary (338 + 339)" in layout
    assert "Reported Taxable Amount on which tax is deducted by previous employer(s) | 339" in layout
    assert ("Reported amount of tax deducted at source by other employer(s) (income in respect of which included in computing "
            "total taxable income in column 367) | 388") in layout
    assert "Total amount of tax deducted/collected at source for the whole year (Total of field 36, 37, 65 & 81)" in layout
    assert "Field No 13 - (field no 16 + field no 76), in case of statement pertains to FY 2018-19 onwards" in layout


# ── the record ────────────────────────────────────────────────────────────────

def record(**over):
    base = dict(employer_name="Old Co Private Limited", employer_tan="MUMA12345B", period_from="2026-04-01", period_to="2026-09-30",
                salary_paise=900_000_00, tds_paise=45_000_00, professional_tax_paise=1_200_00, furnished_on="2026-10-05",
                source_note="Form 122 with the earlier employer's certificate")
    base.update(over)
    return base


TODAY = date(2026, 12, 25)


def test_a_record_inside_the_year_is_acceptable():
    assert O.validate(record(), fy="2026-27", today=TODAY) == []
    assert O.validate(record(employer_tan=None, professional_tax_paise=0, source_note=None), fy="2026-27", today=TODAY) == []


@pytest.mark.parametrize("over,words", [
    (dict(employer_name="  "), "Name the other employer"),
    (dict(employer_tan="MUMA1234"), "TAN is four letters, five digits and a letter"),
    (dict(period_from="2026-09-30", period_to="2026-04-01"), "last day is before its first day"),
    (dict(period_from="2026-03-01"), "must lie inside the financial year 2026-27"),
    (dict(period_to="not a date"), "needs a first day and a last day"),
    (dict(salary_paise=0, tds_paise=0, professional_tax_paise=0), "nothing to take into account"),
    (dict(salary_paise=-1), "whole number of paise, zero or more"),
    (dict(tds_paise=900_000_01), "more than the salary reported"),
    (dict(tds_paise=899_000_00, professional_tax_paise=2_000_00), "add up to more than the salary"),
    (dict(tds_paise=True), "whole number of paise"),
    (dict(furnished_on=None), "Say the day the employee furnished"),
    (dict(furnished_on="2026-12-26"), "is in the future"),
    (dict(furnished_on="2026-03-31"), "must be in that year"),
    (dict(source_note="x" * 501), "longer than 500 characters"),
])
def test_what_a_record_cannot_be(over, words):
    problems = O.validate(record(**over), fy="2026-27", today=TODAY)
    assert any(words in p for p in problems), problems


def test_every_problem_is_said_at_once():
    problems = O.validate(record(employer_name="", tds_paise=-5, furnished_on=None), fy="2026-27", today=TODAY)
    assert len(problems) == 3


def test_a_record_counts_from_the_month_it_was_furnished_and_several_employers_add_up():
    rows = [{"employee_id": EMP, **record()},
            {"employee_id": EMP, **record(employer_name="Older Co", salary_paise=100_000_00, tds_paise=0, professional_tax_paise=0,
                                          furnished_on="2026-11-20")},
            {"employee_id": "e2", **record(salary_paise=5, tds_paise=1, professional_tax_paise=0)}]
    assert O.reported_for(rows, "2026-09") == {}
    assert O.reported_for(rows, "2026-10") == {EMP: O.Reported(900_000_00, 45_000_00, 1_200_00, 1), "e2": O.Reported(5, 1, 0, 1)}
    assert O.reported_for(rows, "2026-11")[EMP] == O.Reported(1_000_000_00, 45_000_00, 1_200_00, 2)
    assert O.reported_for(rows, "2027-01")[EMP].employers == 2


def test_which_of_two_figures_a_month_withholds():
    up = O.month_tax(with_particulars_paise=17_633_33, stand_alone_paise=0, fy="2026-27")
    assert (up.tds_paise, up.held_at_stand_alone) == (17_633_33, False)
    held = O.month_tax(with_particulars_paise=13_700_00, stand_alone_paise=25_133_33, fy="2026-27")
    assert (held.tds_paise, held.held_at_stand_alone) == (25_133_33, True)
    old_act = O.month_tax(with_particulars_paise=13_700_00, stand_alone_paise=25_133_33, fy="2025-26")
    assert (old_act.tds_paise, old_act.held_at_stand_alone) == (13_700_00, False)
    same = O.month_tax(with_particulars_paise=5, stand_alone_paise=5, fy="2026-27")
    assert (same.tds_paise, same.held_at_stand_alone) == (5, False)


# ── the engine ─────────────────────────────────────────────────────────────

def _emp(**over):
    base = {"id": EMP, "name": "Asha", "basic_paise": 150_000_00, "hra_percent": 0, "da_percent": 0, "lta_paise": 0,
            "medical_paise": 0, "special_allowance_paise": 0, "other_allowances_paise": 0, "pf_applicable": False,
            "esi_applicable": False, "pt_applicable": False, "joining_date": "2026-10-01"}
    base.update(over)
    return base


def _slip(fy="2026-27", month=10, other=None, emp=None, **kw):
    return slip_engine._compute_slip(emp or _emp(), None, fy=fy, pt_month=month, months_employed_in_fy=kw.pop("employed", 6),
                           other_employer=other, **kw)


def test_with_nothing_furnished_the_slip_is_what_it_was():
    slip = _slip()
    # Rs 9,00,000 here less the Rs 75,000 standard deduction is Rs 8,25,000: under the Rs 12,00,000 the s.87A rebate reaches.
    assert slip["tds_paise"] == 0
    assert slip["other_employer_salary_in_tds_estimate_paise"] == 0 and slip["other_employer_tds_credited_paise"] == 0
    assert slip["tds_with_other_employer_paise"] is None and slip["tds_on_own_salary_alone_paise"] is None


def test_the_reported_salary_joins_the_years_estimate_and_the_reported_tax_what_was_deducted():
    """Rs 9,00,000 here and Rs 9,00,000 reported is Rs 18,00,000; ONE standard deduction of Rs 75,000 leaves Rs 17,25,000:
    20,000 + 40,000 + 60,000 + 20% of 1,25,000 (25,000) is Rs 1,45,000, with the 4% cess Rs 1,50,800. Less the Rs 45,000 the
    other employer deducted is Rs 1,05,800, over the six months this employer pays: Rs 17,633.33. (Two standard deductions
    would have made it Rs 15,033.33.)"""
    slip = _slip(other=O.Reported(900_000_00, 45_000_00, 0, 1))
    assert slip["tds_paise"] == 105_800_00 // 6 == 17_633_33
    assert slip["other_employer_salary_in_tds_estimate_paise"] == 900_000_00
    assert slip["other_employer_tds_credited_paise"] == 45_000_00
    assert (slip["tds_with_other_employer_paise"], slip["tds_on_own_salary_alone_paise"]) == (17_633_33, 0)
    assert slip["gross_paise"] == 150_000_00, "nothing of the other employer's is paid, posted or contributed on here"


def test_the_other_employers_months_are_not_this_employers_months():
    """The reported tax is credited; the spread is still over the months THIS employer pays. In November, one month paid."""
    first = _slip(other=O.Reported(900_000_00, 45_000_00, 0, 1))["tds_paise"]
    second = _slip(month=11, other=O.Reported(900_000_00, 45_000_00, 0, 1), tds_already_deducted_paise=first,
                   months_already_paid=1, gross_already_paid_paise=150_000_00)["tds_paise"]
    assert second == (150_800_00 - 45_000_00 - first) // 5


def test_a_1961_act_year_takes_an_over_deduction_elsewhere_as_furnished():
    """Rs 3,00,000 a month here from October (Rs 18,00,000) and Rs 9,00,000 reported with Rs 3,00,000 deducted: Rs 27,00,000
    less 75,000 is Rs 26,25,000, tax 3,00,000 + 30% of 2,25,000 (67,500) = 3,67,500, with cess Rs 3,82,200; less the Rs 3,00,000
    is Rs 82,200, Rs 13,700 a month. On this employer's salary alone it would be Rs 25,133.33."""
    slip = _slip(fy="2025-26", emp=_emp(basic_paise=300_000_00, joining_date="2025-10-01"),
                 other=O.Reported(900_000_00, 300_000_00, 0, 1))
    assert slip["tds_paise"] == 13_700_00
    assert (slip["tds_with_other_employer_paise"], slip["tds_on_own_salary_alone_paise"]) == (13_700_00, 25_133_33)
    assert slip["other_employer_tds_credited_paise"] == 300_000_00


def test_a_2025_act_year_is_not_lowered_below_this_employers_own_figure():
    slip = _slip(fy="2026-27", emp=_emp(basic_paise=300_000_00), other=O.Reported(900_000_00, 300_000_00, 0, 1))
    assert slip["tds_paise"] == 25_133_33, "this employer's salary alone: the reading of s.392(4)(b) is open, so nothing is reduced"
    assert (slip["tds_with_other_employer_paise"], slip["tds_on_own_salary_alone_paise"]) == (13_700_00, 25_133_33)
    assert slip["other_employer_salary_in_tds_estimate_paise"] == 0 and slip["other_employer_tds_credited_paise"] == 0


def test_a_2025_act_year_still_takes_the_figures_where_they_raise_the_tax():
    slip = _slip(fy="2026-27", other=O.Reported(900_000_00, 45_000_00, 0, 1))
    assert slip["tds_paise"] == 17_633_33


def _old_regime():
    return decl_domain.Declaration(employee_id=EMP, fy="2025-26", regime=decl_domain.REGIME_OLD,
                                   status=decl_domain.STATUS_VERIFIED, proofs_verified=True)


def test_professional_tax_deducted_elsewhere_is_allowed_where_the_regime_allows_it():
    """Old regime, Rs 6,00,000 here and Rs 6,00,000 reported: the income is in the 30% band, so Rs 1,200 of professional tax
    deducted by the other employer saves 30% of it and the cess, Rs 374.40 for the year and Rs 62.40 a month over six months."""
    emp = _emp(basic_paise=100_000_00, joining_date="2025-10-01")
    without = _slip(fy="2025-26", emp=emp, declaration=_old_regime(), other=O.Reported(600_000_00, 50_000_00, 0, 1))["tds_paise"]
    with_pt = _slip(fy="2025-26", emp=emp, declaration=_old_regime(), other=O.Reported(600_000_00, 50_000_00, 1_200_00, 1))["tds_paise"]
    assert abs((without - with_pt) - 62_40) <= 1
    # Under the new regime s.115BAC(2) allows no section 16 deduction but the standard one, so it changes nothing.
    assert (_slip(fy="2025-26", emp=emp, other=O.Reported(600_000_00, 50_000_00, 1_200_00, 1))["tds_paise"]
            == _slip(fy="2025-26", emp=emp, other=O.Reported(600_000_00, 50_000_00, 0, 1))["tds_paise"])


# ── the run, the release, the projection and the settlement ───────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P])
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    seams.put(monkeypatch, "payroll", "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    logged = []
    import services.audit_service as audit
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: logged.append((a, k)))
    db.logged = logged
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for name in ("Salaries Expense", "Net Salary Payable", "PF Payable", "ESI Payable", "PT Payable", "TDS Payable - Salary"):
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": name, "is_active": True})
    db.seed("payroll_employees", {**_emp(), "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True})
    db.seed("attendance", {"firm_id": FIRM, "employee_id": EMP, "month": 10, "year": 2026, "working_days": 26,
                           "days_present": 26, "casual_leaves": 0, "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    return db


def _seed_record(db, **over):
    db.seed("payroll_other_employer_salary", {"id": over.pop("id", "r1"), "firm_id": FIRM, "client_id": CLIENT, "employee_id": EMP,
                                              "financial_year": "2026-27", **record(**over)})


def _run(month="2026-10"):
    out = P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), USER)
    assert out["success"] is True
    return out["data"]


def _slip_of(db, run_id):
    return next(s for s in db.rows("payroll_slips") if s["run_id"] == run_id)


def test_the_run_takes_a_furnished_record_into_the_months_tax(world):
    _seed_record(world, professional_tax_paise=0)
    run = _run()
    slip = _slip_of(world, run["id"])
    assert slip["tds_paise"] == 17_633_33 and slip["other_employer_salary_in_tds_estimate_paise"] == 900_000_00
    assert not any("another employer" in g for g in run["statutory_gaps"]), run["statutory_gaps"]


def test_a_record_furnished_next_month_is_not_in_this_months_run(world):
    _seed_record(world, professional_tax_paise=0, furnished_on="2026-11-03")
    run = _run()
    slip = _slip_of(world, run["id"])
    assert slip["tds_paise"] == 0 and slip["tds_with_other_employer_paise"] is None
    assert not any("another employer" in g for g in run["statutory_gaps"])


def test_another_clients_or_another_years_record_is_not_read(world):
    world.seed("payroll_other_employer_salary", {"id": "x1", "firm_id": FIRM, "client_id": "C2", "employee_id": EMP,
                                                 "financial_year": "2026-27", **record()})
    world.seed("payroll_other_employer_salary", {"id": "x2", "firm_id": "F2", "client_id": CLIENT, "employee_id": EMP,
                                                 "financial_year": "2026-27", **record()})
    world.seed("payroll_other_employer_salary", {"id": "x3", "firm_id": FIRM, "client_id": CLIENT, "employee_id": EMP,
                                                 "financial_year": "2025-26", **record(period_from="2025-04-01",
                                                                                       period_to="2025-09-30",
                                                                                       furnished_on="2025-10-05")})
    assert _slip_of(world, _run()["id"])["tds_paise"] == 0


def test_a_month_held_at_this_employers_own_figure_is_named_on_the_run_and_at_the_release(world):
    world.rows("payroll_employees")[0]["basic_paise"] = 300_000_00
    _seed_record(world, tds_paise=300_000_00, professional_tax_paise=0)
    run = _run()
    assert _slip_of(world, run["id"])["tds_paise"] == 25_133_33
    said = [g for g in run["statutory_gaps"] if "another employer" in g]
    assert len(said) == 1 and said[0].startswith("Asha:") and "Section 392(4)(b)" in said[0] and "₹25,133" in said[0]
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    assert said[0] in run_release._release_gaps(world, FIRM, row), "asked again at the release, off the slip"


def test_a_record_made_after_the_draft_is_said_at_the_release_until_the_run_is_recomputed(world):
    run = _run()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    assert not any("another employer" in g for g in run_release._release_gaps(world, FIRM, row))
    _seed_record(world, professional_tax_paise=0)
    stale = [g for g in run_release._release_gaps(world, FIRM, row) if "another employer" in g]
    assert len(stale) == 1 and "computed without it" in stale[0] and "Recompute the run" in stale[0] and "Form 122" in stale[0]
    P.recompute_run(run["id"], USER)
    assert _slip_of(world, run["id"])["tds_paise"] == 17_633_33
    assert not any("another employer" in g for g in run_release._release_gaps(world, FIRM, row))


def test_a_read_that_fails_is_said_on_the_draft_and_refused_at_the_release(world, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no route to the database")
    run_ok = _run()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run_ok["id"])
    monkeypatch.setattr(slip_inputs, "_other_employer_records", broken)
    world.rows("payroll_runs").clear()
    world.rows("payroll_slips").clear()
    run = _run()
    assert any("could not be read" in g and "Recompute the run" in g for g in run["statutory_gaps"])
    with pytest.raises(RuntimeError):
        run_release._release_gaps(world, FIRM, row)


def _projection():
    return tax_projection.compute_tds_projection(attendance_sheet._db(), firm_id=FIRM, client_id=CLIENT, employee_id=EMP, fy="2026-27")


def test_the_projection_is_the_runs_own_figure_and_says_what_it_took_in(world):
    _seed_record(world, professional_tax_paise=0)
    d = _projection()
    assert d["projected_monthly_paise"] == 17_633_33 == _slip_of(world, _run()["id"])["tds_paise"]
    assert d["other_employer"] == {"form": "Form 122", "employers": 1, "salary_paise": 900_000_00, "tds_paise": 45_000_00,
                                   "professional_tax_paise": 0, "tds_with_other_employer_paise": 17_633_33,
                                   "tds_on_own_salary_alone_paise": 0, "held_at_own_salary": False}
    said = [g for g in d["gaps"] if "other employer" in g]
    assert len(said) == 1 and "₹9,00,000" in said[0] and "₹45,000" in said[0] and "Form 122" in said[0] and "rule 204" in said[0]
    assert d["deducted_so_far_paise"] == 0, "what THIS employer has deducted: the other employer's tax is not its own"


def test_the_projection_names_a_held_month_and_a_failed_read(world, monkeypatch):
    world.rows("payroll_employees")[0]["basic_paise"] = 300_000_00
    _seed_record(world, tds_paise=300_000_00, professional_tax_paise=0)
    d = _projection()
    assert d["projected_monthly_paise"] == 25_133_33 and d["other_employer"]["held_at_own_salary"] is True
    assert any("Section 392(4)(b)" in g for g in d["gaps"])

    def broken(*a, **k):
        raise RuntimeError("no route to the database")
    monkeypatch.setattr(slip_inputs, "_other_employer_records", broken)
    d = _projection()
    assert d["other_employer"] is None and any("could not be read" in g for g in d["gaps"])


# ── the year's salary detail ─────────────────────────────────────────────────────

def _annexure(other=None, regime_old=False):
    slips = [{"employee_id": EMP, "basic_paise": 150_000_00, "pt_paise": 200_00, "tds_paise": 17_633_33} for _ in range(6)]
    decl = None
    if regime_old:
        decl = decl_domain.Declaration(employee_id=EMP, fy="2025-26", regime=decl_domain.REGIME_OLD,
                                       status=decl_domain.STATUS_VERIFIED, proofs_verified=True)
    return build_annexure_ii(slips=slips, employees_by_id={EMP: {"name": "Asha", "pan": "ABCCE1234F"}}, financial_year="2025-26",
                             standard_deduction_paise=75_000_00, old_regime_standard_deduction_paise=50_000_00,
                             months_expected=12, declarations_by_employee={EMP: decl} if decl else None,
                             other_employer_by_employee={EMP: other} if other else None)


def test_the_salary_detail_carries_the_reported_salary_and_tax_in_their_own_columns():
    row = _annexure(O.Reported(900_000_00, 45_000_00, 1_200_00, 1)).rows[0]
    assert row.gross_salary_paise == 900_000_00, "this employer's own (the statement's column 338)"
    assert row.other_employer_salary_paise == 900_000_00 and row.total_salary_paise == 1_800_000_00
    assert row.standard_deduction_16_ia_paise == 75_000_00, "once, on the total"
    assert row.income_under_salaries_paise == 1_800_000_00 - 75_000_00, "new regime: no professional tax"
    assert (row.tds_deducted_paise, row.other_employer_tds_paise, row.total_tds_paise) == (105_799_98, 45_000_00, 150_799_98)


def test_the_old_regime_takes_professional_tax_from_both_employers():
    row = _annexure(O.Reported(900_000_00, 45_000_00, 1_200_00, 1), regime_old=True).rows[0]
    assert row.allowable_professional_tax_paise == 6 * 200_00 + 1_200_00
    assert row.income_under_salaries_paise == 1_800_000_00 - 50_000_00 - 2_400_00


def test_with_nothing_reported_the_detail_is_what_it_was_and_says_where_to_record_it():
    ann = _annexure()
    row = ann.rows[0]
    assert row.other_employer_salary_paise == 0 and row.total_salary_paise == row.gross_salary_paise == 900_000_00
    assert row.total_tds_paise == row.tds_deducted_paise
    assert any("record it under Other employers" in g for g in ann.gaps)
    told = _annexure(O.Reported(900_000_00, 45_000_00, 0, 1))
    assert any("carried in their own columns" in g for g in told.gaps)
    assert not any("record it under Other employers" in g for g in told.gaps)


def test_the_file_has_the_two_columns_and_the_total():
    headers = [h for h, _k in ANNEXURE_II_COLUMNS]
    assert headers.index("Salary reported by other employer(s)") == headers.index("Gross Salary") + 1
    assert headers.index("Total Salary") == headers.index("Gross Salary") + 2
    # Last but for the tax reported from elsewhere, which is no employer's (POST-A-929).
    assert headers[-2:] == ["TDS reported by other employer(s)", "Other TDS and TCS reported u/s 192(2B)"]
    body = to_csv(_annexure(O.Reported(900_000_00, 45_000_00, 0, 1)), financial_year="2025-26").decode("utf-8-sig")
    line = next(ln for ln in body.splitlines() if ln.startswith("ASHA,"))
    assert ",900000.00,900000.00,1800000.00," in line and line.endswith(",45000.00,0.00")


# ── the doors ────────────────────────────────────────────────────────────────

def _in(**over):
    base = dict(client_id=CLIENT, employee_id=EMP, financial_year="2026-27", **record())
    base.update(over)
    return other_employer_pay.OtherEmployerSalaryIn(**base)


def test_a_record_is_saved_listed_changed_and_taken_back_and_each_write_is_logged(world, monkeypatch):
    seams.put(monkeypatch, "payroll", "ist_today", lambda: TODAY)
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record", lambda *a, **k: None)
    made = P.record_other_employer_salary(_in(), USER)["data"]
    stored = world.rows("payroll_other_employer_salary")
    assert len(stored) == 1 and stored[0]["firm_id"] == FIRM and stored[0]["client_id"] == CLIENT
    assert stored[0]["entered_by"] == "u1", "the internal user id, as the column's key asks"
    assert stored[0]["salary_paise"] == 900_000_00 and stored[0]["employer_tan"] == "MUMA12345B"
    assert made["form"] == "Form 122" and "392(4)(b)" in made["open_reading"]

    listed = P.get_other_employer_salary(CLIENT, "2026-27", USER)["data"]
    assert [r["employee_name"] for r in listed["rows"]] == ["Asha"]
    assert listed["employees"] == [{"employee_id": EMP, "employee_name": "Asha", "joining_date": "2026-10-01"}]
    assert "BEFORE the standard deduction" in listed["which_figure"] and "on their declaration" in listed["does_not_carry"]

    record_id = stored[0]["id"]
    P.change_other_employer_salary(record_id, _in(tds_paise=50_000_00), USER)
    assert world.rows("payroll_other_employer_salary")[0]["tds_paise"] == 50_000_00

    assert P.delete_other_employer_salary(record_id, CLIENT, USER)["data"] == {"deleted": 1}
    assert world.rows("payroll_other_employer_salary") == []
    actions = [(a[1], a[3]) for a, _k in world.logged]
    assert actions == [("payroll_other_employer_salary", "create"), ("payroll_other_employer_salary", "update"),
                       ("payroll_other_employer_salary", "delete")]
    assert all(k["actor_id"] == "au1" for _a, k in world.logged), "the audit log takes the auth id"


def test_a_1961_act_year_names_form_12b_and_has_no_open_reading(world, monkeypatch):
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record", lambda *a, **k: None)
    listed = P.get_other_employer_salary(CLIENT, "2025-26", USER)["data"]
    assert (listed["form"], listed["rule"], listed["section"]) == ("Form 12B", "Rule 26A", "section 192(2)")
    assert listed["open_reading"] is None


def test_a_refused_record_writes_nothing_and_says_every_problem(world, monkeypatch):
    seams.put(monkeypatch, "payroll", "ist_today", lambda: TODAY)
    with pytest.raises(HTTPException) as e:
        P.record_other_employer_salary(_in(employer_name=" ", tds_paise=950_000_00), USER)
    assert e.value.status_code == 422 and "Name the other employer" in e.value.detail and "more than the salary" in e.value.detail
    assert world.rows("payroll_other_employer_salary") == [] and world.logged == []


def test_the_same_employer_and_period_twice_is_refused_and_another_period_is_not(world, monkeypatch):
    seams.put(monkeypatch, "payroll", "ist_today", lambda: TODAY)
    P.record_other_employer_salary(_in(), USER)
    with pytest.raises(HTTPException) as e:
        P.record_other_employer_salary(_in(employer_name="old co private limited"), USER)
    assert e.value.status_code == 409 and "already has a record" in e.value.detail
    P.record_other_employer_salary(_in(period_from="2026-04-01", period_to="2026-06-30"), USER)
    assert len(world.rows("payroll_other_employer_salary")) == 2


def test_a_record_keeps_its_employee_and_its_year(world, monkeypatch):
    seams.put(monkeypatch, "payroll", "ist_today", lambda: TODAY)
    world.seed("payroll_employees", {**_emp(id="e2", name="Bala"), "firm_id": FIRM, "client_id": CLIENT, "status": "active"})
    P.record_other_employer_salary(_in(), USER)
    record_id = world.rows("payroll_other_employer_salary")[0]["id"]
    with pytest.raises(HTTPException) as e:
        P.change_other_employer_salary(record_id, _in(employee_id="e2"), USER)
    assert e.value.status_code == 422 and "keeps its employee" in e.value.detail


def test_a_record_of_another_client_and_one_that_is_not_there_say_the_same_words(world, monkeypatch):
    seams.put(monkeypatch, "payroll", "ist_today", lambda: TODAY)
    world.seed("payroll_other_employer_salary", {"id": "other", "firm_id": FIRM, "client_id": "C2", "employee_id": "eX",
                                                 "financial_year": "2026-27", **record()})
    said = []
    for record_id in ("other", "nowhere"):
        with pytest.raises(HTTPException) as e:
            P.delete_other_employer_salary(record_id, CLIENT, USER)
        said.append((e.value.status_code, e.value.detail))
        with pytest.raises(HTTPException) as e:
            P.change_other_employer_salary(record_id, _in(), USER)
        said.append((e.value.status_code, e.value.detail))
    assert set(said) == {(404, "That record of another employer's salary was not found.")}
    assert len(world.rows("payroll_other_employer_salary")) == 1, "the other client's record is still there"


def test_the_opening_position_screen_no_longer_says_this_is_not_built():
    assert "not built yet" not in opening_figures._OPENING_DOES_NOT_CARRY and "Other employers" in opening_figures._OPENING_DOES_NOT_CARRY


# ── the leaver's settlement ──────────────────────────────────────────────────────

def _settle(db, salary_to_last_day=300_000_00):
    body = payroll_requests.SettlementRecordIn(client_id=CLIENT, leaving_date="2026-12-31", on_retirement=False, on_death_or_disablement=False,
                                salary_to_last_day_paise=salary_to_last_day)
    out = P.record_settlement(EMP, body, USER)
    assert out["success"] is True, out
    return out["data"], next(r for r in db.rows("payroll_settlements") if r["employee_id"] == EMP)


def test_a_settlement_with_nothing_furnished_is_what_it_was(world):
    data, stored = _settle(world)
    # Rs 3,00,000 of salary in the year is under the rebate: nothing to withhold.
    assert stored["tds_paise"] == 0
    assert not any("another employer" in g for g in data.get("gaps") or [])


def test_a_settlement_takes_the_furnished_salary_and_tax_into_the_last_deduction(world):
    """Rs 3,00,000 here and Rs 16,00,000 reported is Rs 19,00,000; less the Rs 75,000 standard deduction Rs 18,25,000:
    20,000 + 40,000 + 60,000 + 20% of 2,25,000 (45,000) is Rs 1,65,000, with cess Rs 1,71,600; less the Rs 45,000 the other
    employer deducted, Rs 1,26,600 comes off the settlement."""
    _seed_record(world, salary_paise=1_600_000_00, tds_paise=45_000_00, professional_tax_paise=0)
    data, stored = _settle(world)
    assert stored["tds_paise"] == 126_600_00
    said = [g for g in data["gaps"] if "another employer" in g]
    assert len(said) == 1 and "₹16,00,000" in said[0] and "₹45,000" in said[0] and "Form 122" in said[0]


def test_a_settlement_is_refused_when_the_records_cannot_be_read(world, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no route to the database")
    monkeypatch.setattr(slip_inputs, "_other_employer_records", broken)
    with pytest.raises(RuntimeError):
        _settle(world)
    assert world.rows("payroll_settlements") == [], "nothing is recorded on a read that did not come back"
