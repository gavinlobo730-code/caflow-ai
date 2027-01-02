"""POST-A-998, the employee: four answers nobody gave used to be stored on somebody new.

The form opened at HRA 40%, dearness allowance 10%, no provident fund, no ESI and a member of the pension scheme; the file at HRA 40%, both funds and the same membership; the
server at the same membership and at "the gratuity law reaches this employer". Each is asked now. Two things a month's pay does not turn on, the gratuity law's reach and a
disability, may stay unsaid, and the place whose figure turns on one of them asks it there.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from domain.payroll import employee_import, esi_disability, gratuity, pf_terms
from domain.payroll.statutory import rates_for as payroll_rates_for
from fastapi import HTTPException
from models.payroll import EmployeeIn, EmployeeUpdateIn
from services.payroll import contributions, employee_records, slip_gaps
from tests.e2e_harness import FakeDB, wire_e2e
from tests.staff_file import SAID_OF_SOMEBODY_NEW

USER = {"id": "U1", "auth_user_id": "A1", "firm_id": "F1", "role": "Partner"}


# ── whether somebody in the provident fund is in the pension scheme ─────────

def test_a_member_of_the_provident_fund_says_whether_they_are_in_the_pension_scheme():
    with pytest.raises(ValidationError, match="Say whether this employee is a member of the Employees' Pension Scheme"):
        EmployeeIn(client_id="c", name="A", pf_applicable=True, eps_eligible=None)
    for eps in (True, False):
        assert EmployeeIn(client_id="c", name="A", pf_applicable=True, eps_eligible=eps).eps_eligible is eps
    assert EmployeeIn(client_id="c", name="A", pf_applicable=False, eps_eligible=None).eps_eligible is None, "nobody outside the fund is asked"


@pytest.mark.parametrize("in_it, held, sent, refused", [
    (False, None, {"pf_applicable": True}, True), (False, None, {"pf_applicable": True, "eps_eligible": False}, False),
    (False, True, {"pf_applicable": True}, False), (False, None, {"pf_applicable": False}, False), (False, None, {"name": "B"}, False),
    (True, None, {"pf_applicable": True, "name": "B"}, False)])
def test_an_edit_that_brings_somebody_into_the_fund_asks_it_of_a_record_that_does_not_say(monkeypatch, in_it, held, sent, refused):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [employee_records])
    db.seed("payroll_employees", {"id": "E1", "firm_id": "F1", "client_id": "C1", "name": "A", "status": "active", "pf_applicable": in_it, "esi_applicable": False,
                                  "basic_paise": 1, "hra_percent": 0, "da_percent": 0, "eps_eligible": held})
    monkeypatch.setattr(employee_records.payroll_scope, "_assert_employee_scope", lambda *a, **k: "C1")
    edit = lambda: employee_records.update_employee(employee_id="E1", data=EmployeeUpdateIn(**sent), current_user=USER)
    if refused:
        with pytest.raises(HTTPException, match="Pension Scheme"):
            edit()
        assert db.rows("payroll_employees")[0]["pf_applicable"] is False
    else:
        edit()


def test_a_run_names_a_member_nobody_said_it_of():
    named = lambda **emp: [g for g in slip_gaps._statutory_gaps({"name": "Asha", "pf_applicable": True, "pt_applicable": False, "pt_state": "MH", **emp}) if "Pension" in g]
    [said] = named(eps_eligible=None)
    assert said.startswith("Say whether Asha is a member") and "the whole of the employer's share is shown as provident fund" in said
    assert named(eps_eligible=False) == named(eps_eligible=True) == named(eps_eligible=None, pf_applicable=False) == []
    assert pf_terms.membership_not_said(False, None) is None


# ── a disability, which decides between two ESI wage limits ─────────────────

def _esi_gaps(wage_paise: int, charged: int = 0, earlier: bool = False, **emp):
    slip = {"esi_wages_paise": wage_paise, "esi_employee_paise": charged}
    return contributions._esi_higher_limit_gap({"name": "Asha", "esi_applicable": True, **emp}, slip, earlier, "2026-27", 12)


def test_a_disability_is_asked_about_only_where_the_wage_is_between_the_two_limits():
    [said] = _esi_gaps(23_000_00, person_with_disability=None)
    assert said.startswith("Asha: is this person one with a disability?") and "Rs 25,000" in said.replace("₹", "Rs ") and "nothing has been charged" in said
    for wage in (21_000_00, 25_000_01):
        assert _esi_gaps(wage, person_with_disability=None) == [], "the two limits give one answer"
    assert _esi_gaps(23_000_00, person_with_disability=False) == [], "no is an answer"
    assert _esi_gaps(23_000_00, person_with_disability=None, esi_applicable=False) == []
    assert _esi_gaps(23_000_00, earlier=True, person_with_disability=None) == [], "somebody who contributed earlier in the period stays covered either way"
    rates = payroll_rates_for("2026-27").esi
    assert esi_disability.wage_limit_paise({"person_with_disability": None}, rates) == rates.wage_ceiling_paise


# ── whether the gratuity law reaches the employer ───────────────────────────

def _worked(reached, **more):
    return gratuity.for_an_employer(reached, **{"basic_plus_da_paise": 40_000_00, "code_wages_paise": 50_000_00, "average_last_ten_months_paise": 40_000_00,
                                                "exemption_already_used_paise": 0, "joining": date(2016, 4, 1), "leaving": date(2026, 12, 1), **more})


def test_gratuity_is_worked_both_ways_and_asked_only_where_they_differ():
    law, outside, unsaid = _worked(True), _worked(False), _worked(None)
    assert law.payable_paise and law.payable_paise != outside.payable_paise
    assert unsaid.payable_is_asked and (unsaid.exempt_paise, unsaid.taxable_paise) == (0, 0)
    [question] = unsaid.questions
    assert "reach this employer?" in question and "Record it on the employee." in question
    short = _worked(None, joining=date(2025, 12, 1))
    assert not short.questions and not short.payable_paise, "short of the qualifying service nothing is payable either way, so nothing is asked"


def test_where_only_the_relief_differs_what_is_payable_is_not_in_question():
    same = dict(code_wages_paise=40_000_00)
    law, outside, unsaid = _worked(True, **same), _worked(False, **same), _worked(None, **same)
    assert law.payable_paise == outside.payable_paise and law.exempt_paise != outside.exempt_paise
    assert unsaid.payable_paise == law.payable_paise and not unsaid.payable_is_asked
    assert "How much of it is free of tax turns on this" in unsaid.questions[0]


# ── a client's own pay head ─────────────────────────────────────────────────

@pytest.mark.parametrize("side, sent, asked", [
    ("earning", {"follows_attendance": None, "carries_forward": None}, "cut by unpaid days"), ("deduction", {"follows_attendance": None, "carries_forward": None}, "added to the next month"),
    ("earning", {"follows_attendance": False, "carries_forward": None}, None), ("deduction", {"follows_attendance": None, "carries_forward": False}, None)])
def test_a_pay_head_says_what_the_month_does_to_it(side, sent, asked):
    from domain.payroll import pay_heads
    from services import pay_head_service
    nature = next(iter(pay_heads.NATURES[side]))
    given = {"name": "Shift allowance", "side": side, "nature": nature, "pf_wages": False, "esi_wages": False, "taxable": True, **sent}
    if asked:
        with pytest.raises(HTTPException, match=asked):
            pay_head_service._clean(given, [])
    else:
        assert pay_head_service._clean(given, [])["follows_attendance" if side == "earning" else "carries_forward"] is False


# ── the file ────────────────────────────────────────────────────────────────

def test_a_file_without_the_columns_is_asked_once_for_each_and_not_once_a_row():
    rows = [{"name": f"P{i}", "basic": "20000"} for i in range(50)]
    asked = employee_import.validate(rows, existing_by_code={}).problems
    assert len(asked) == 4 and all("50 employees in it are not on file yet" in p for p in asked), asked
    assert not any("eps_eligible" in p for p in asked), "the pension scheme is asked of a member of the provident fund"


def test_a_blank_cell_is_named_by_its_rows_and_nobody_outside_the_fund_is_asked_about_the_pension():
    rows = [{**SAID_OF_SOMEBODY_NEW, "name": "A", "basic": "1", "hra_percent": ""}, {**SAID_OF_SOMEBODY_NEW, "name": "B", "basic": "1"},
            {**SAID_OF_SOMEBODY_NEW, "name": "C", "basic": "1", "hra_percent": None, "pf_applicable": "no", "eps_eligible": ""}]
    asked = employee_import.validate(rows, existing_by_code={}).problems
    assert asked == ["Rows 1, 3: hra_percent is blank for somebody not on file yet: give the house rent allowance as a percentage of basic pay, 0 for none."]


def test_an_update_that_brings_somebody_into_the_fund_is_asked_where_the_record_does_not_say():
    row = {"name": "A", "basic": "1", "employee_code": "E1", "pf_applicable": "yes"}
    read = lambda **kw: employee_import.validate([row], existing_by_code={"e1": "X"}, **kw)
    assert read().ok
    [asked] = read(pension_not_said=frozenset({"X"})).problems
    assert "eps_eligible" in asked
