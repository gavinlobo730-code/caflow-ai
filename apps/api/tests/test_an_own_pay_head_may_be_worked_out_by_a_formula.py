"""A client's own pay head may be worked out by a formula (POST-B-153, migration 994).

WHAT WAS WRONG
    An own pay head was one typed amount a person, so "5% of basic" was worked out by hand for everybody and again at every increment.

Figures by hand: basic Rs 40,000, HRA 40% = 16,000, DA 10% = 4,000, special 5,000, so the fixed pay is Rs 65,000 a month.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from hypothesis import given, settings, strategies as st

from domain.payroll import pay_formula as F, pay_heads as H
from routers import payroll as P, payroll_pay_heads as doors
from models import payroll_requests
from services.payroll import pay_revisions, run_builder, slip_engine, slip_gaps
from services import pay_head_formula_service, pay_head_service
from tests import seams
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, EMP, HEAD = "F1", "C1", "e1", "h1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
OCT, FY = "2026-10", "2026-27"
PAY = {"basic_paise": 40_000_00, "hra_percent": 40, "da_percent": 10, "special_allowance_paise": 5_000_00}
MOST, FULL = H.MOST_A_MONTH_PAISE, F.Days()


def _of(text, days=FULL, **pay):
    paise, problem = F.work_out(text, F.pay_of({**PAY, **pay}, days), most_paise=MOST)
    assert problem == "", problem
    return paise


@pytest.mark.parametrize("text,rupees", [
    ("5% of basic", 2_000), ("5% * basic", 2_000), ("basic * 5 / 100", 2_000), ("min(50% of basic, 5000)", 5_000), ("max(1% of basic, 750)", 750), ("10% of (basic + da)", 4_400),
    ("gross - 60000", 5_000), ("basic - 45000", 0), ("if(gross > 50000, 1000, 500)", 1_000), ("if(gross <= 50000, 1000, 2 * 250)", 500), ("50 * days_paid", 1_300),
    ("basic / working_days * days_paid", 40_000), ("round(12.5% of special + 0.49)", 625), ("-(1000) + 5% of basic", 1_000), ("HRA", 16_000), ("other + medical + lta", 0),
])
def test_what_each_form_gives(text, rupees):
    assert _of(text) == rupees * 100


def test_an_answer_is_rounded_once_and_to_the_paisa():
    assert _of("basic / 3", basic_paise=100_00) == 33_33
    assert _of("basic / 3 * 3", basic_paise=100_00) == 100_00, "a third is not rounded on the way"
    assert _of("0.005 * basic", basic_paise=1_00) == 1, "half a paisa goes up"


@pytest.mark.parametrize("text,said", [
    ("", "Write the formula"), ("5% of salary", "\"salary\" is not one of the names"), ("basic %", "before what it is of"), ("5000", "one amount for everybody"), ("(basic", "A \")\" is missing"),
    ("basic basic", "is not expected"), ("basic / da", "Divide only"), ("basic / 0", "Divide only"), ("basic * gross", "One amount of pay cannot"), ("min(basic)", "two figures or more"),
    ("if(basic, 1, 2)", "Write if(a > b, c, d)"), ("basic; drop", "\";\" cannot be in a formula"), ("basic + 999999999", "more than one crore"), ("basic *", "stops before it is finished"),
    ("__import__('os')", "cannot be in a formula"), ("1,000 + basic", "is not expected"), ("basic + " * 60 + "basic", "characters at most"), ("round(basic, 2)", "one figure"),
])
def test_what_is_not_a_formula_is_refused_in_words(text, said):
    with pytest.raises(F.FormulaError) as e:
        F.read(text)
    assert said in str(e.value), str(e.value)


def test_a_result_past_a_crore_pays_nothing_and_says_so():
    paise, problem = F.work_out("basic * 1000", F.pay_of(PAY), most_paise=MOST)
    assert paise == 0 and "₹4,00,00,000" in problem and "nothing was taken from it" in problem


@settings(max_examples=150, deadline=None)
@given(st.text(alphabet="basicdhrgo_() +-*/%,<>=.0123456789mnxifu", max_size=60))
def test_no_text_does_anything_but_read_or_refuse(text):
    try:
        F.read(text)
    except F.FormulaError:
        return
    paise, problem = F.work_out(text, F.pay_of(PAY), most_paise=MOST)
    assert isinstance(paise, int) and 0 <= paise <= MOST and isinstance(problem, str)


# ── the payslip ──────────────────────────────────────────────────────────────

def _head(**over):
    return {"id": HEAD, "firm_id": FIRM, "client_id": CLIENT, "name": "Shift allowance", "side": "earning", "nature": "regular", "pf_wages": True, "esi_wages": True, "taxable": True,
            "follows_attendance": True, "carries_forward": True, "is_active": True, "created_at": "2026-04-01T00:00:00Z", **over}


def _emp(text, head=None, **over):
    held = H.held_from([{"head_id": HEAD, "amount_paise": None, "from_month": OCT}], {HEAD: head or _head()}, OCT, None, {HEAD: text})
    return H.put_on({"id": EMP, "name": "Asha", **PAY, "pf_applicable": False, "esi_applicable": False, "pt_applicable": False, **over}, held)


def _slip(emp, **attendance):
    return slip_engine._compute_slip(emp, attendance or None, fy=FY, pt_month=10)


def test_the_payslip_works_it_out_on_the_pay_in_force_and_cuts_it_by_unpaid_days():
    whole, cut = _slip(_emp("5% of basic")), _slip(_emp("5% of basic"), working_days=26, lop_days=13)
    assert (whole["own_heads"][0]["amount_paise"], cut["own_heads"][0]["amount_paise"], cut["own_heads"][0]["recorded_paise"]) == (2_000_00, 1_000_00, 2_000_00)
    assert _slip(pay_revisions._pay_in_force(_emp("5% of basic"), {EMP: {"basic_paise": 60_000_00}}))["own_heads"][0]["amount_paise"] == 3_000_00
    assert whole["gross_paise"] == 67_000_00


def test_one_that_counts_the_days_is_not_cut_again():
    slip = _slip(_emp("50 * days_paid", _head(follows_attendance=False)), working_days=26, lop_days=6)
    assert slip["own_heads"][0]["amount_paise"] == 1_000_00


def test_a_deduction_by_a_formula_reads_the_months_own_days_and_a_broken_one_is_said():
    canteen = _head(side="deduction", nature="amenity", name="Canteen", pf_wages=False, esi_wages=False)
    gaps: list[str] = []
    emp = _emp("40 * days_paid", canteen)
    out = run_builder._with_own_deductions(_slip(emp, working_days=26, lop_days=1), emp, OCT, gaps)
    assert out["own_deductions_paise"] == 1_000_00 and gaps == []
    emp = _emp("basic * 9000", canteen)
    out = run_builder._with_own_deductions(_slip(emp), emp, OCT, gaps)
    assert out["own_deductions_paise"] == 0 and len(gaps) == 1 and "Asha, October 2026: Canteen is nil on the payslip" in gaps[0]


# ── the record ───────────────────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "A", "is_internal": False})
    db.seed("client_payroll_settings", {"id": "s1", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    db.seed("payroll_employees", {"id": EMP, "name": "Asha", **PAY, "firm_id": FIRM, "client_id": CLIENT, "status": "active", "joining_date": "2024-04-01"})
    db.seed("payroll_pay_heads", _head())
    wire_e2e(monkeypatch, db, [doors, P])
    seams.put(monkeypatch, (doors, P), "_db", lambda: db)
    seams.put(monkeypatch, (doors, P), "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: None)
    for service in (pay_head_service, pay_head_formula_service):
        monkeypatch.setattr(service, "service_db_or_503", lambda what: db)
    monkeypatch.setattr(pay_head_service, "privileged_for", lambda d: d)
    return db


def _keep(text="5% of basic", month="2026-04", head=HEAD):
    return doors.keep_a_formula(head, doors.PayHeadFormulaIn(client_id=CLIENT, formula=text, from_month=month), current_user=USER)["data"]


def _give(amount=None, month=OCT):
    return doors.give_pay_head(HEAD, doors.GivePayHeadIn(client_id=CLIENT, employee_ids=[EMP], amount_paise=amount, from_month=month), current_user=USER)


def _held(db, month=OCT):
    (row,) = pay_head_service.put_on_all(db, FIRM, CLIENT, month, db.rows("payroll_employees"))
    return [h.amount_paise for h in H.held_by(row)]


def test_a_formula_works_its_own_months_and_a_typed_amount_still_stands(world):
    with pytest.raises(HTTPException) as e:
        _give()
    assert e.value.status_code == 422 and "has no formula for October 2026" in e.value.detail
    _keep(); _keep("6% of basic", "2027-01"); _give()
    assert (_held(world), _held(world, "2026-09"), _held(world, "2027-01")) == ([2_000_00], [], [2_400_00])
    _give(1_500_00, "2027-02")
    assert _held(world, "2027-02") == [1_500_00]
    (shown,) = doors.list_pay_heads(CLIENT, current_user=USER)["data"]["heads"]
    assert [f["formula"] for f in shown["formulas"]] == ["5% of basic", "6% of basic"]


def test_the_roster_across_clients_reads_the_same_formula(world):
    _keep(); _give()
    (row,) = pay_head_service.put_on_a_roster(world, FIRM, OCT, world.rows("payroll_employees"))
    assert [h.amount_paise for h in H.held_by(row)] == [2_000_00]


def test_one_that_counts_days_and_is_cut_by_them_is_refused_from_both_sides(world):
    with pytest.raises(HTTPException) as e:
        _keep("50 * days_paid")
    assert e.value.detail == F.CUT_TWICE
    world.rows("payroll_pay_heads")[0]["follows_attendance"] = False
    _keep("50 * days_paid")
    with pytest.raises(HTTPException) as e:
        doors.change_pay_head(HEAD, doors.PayHeadIn(client_id=CLIENT, name="Shift allowance", side="earning", nature="regular", follows_attendance=True), current_user=USER)
    assert e.value.detail == F.CUT_TWICE


def test_a_formula_somebody_is_paid_by_is_not_removed_and_a_released_month_is_not_restated(world):
    first = _keep(); _give()
    with pytest.raises(HTTPException) as e:
        doors.take_a_formula_away(first["id"], CLIENT, current_user=USER)
    assert e.value.status_code == 409 and "worked out by this formula" in e.value.detail
    with pytest.raises(HTTPException) as e:
        _keep("7% of basic")
    assert e.value.status_code == 409 and "already has a formula from April 2026" in e.value.detail
    world.seed("payroll_runs", {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, "month": OCT, "status": "finalized"})
    world.seed("payroll_slips", {"id": "s1", "run_id": "r1", "employee_id": EMP, "own_heads": []})
    with pytest.raises(HTTPException) as e:
        _keep("7% of basic", OCT)
    assert e.value.status_code == 409 and "October 2026 is released" in e.value.detail
    later = _keep("7% of basic", "2026-11")
    assert doors.take_a_formula_away(later["id"], CLIENT, current_user=USER)["data"] == {"removed": 1}


def test_it_is_tried_on_everybody_before_it_is_saved_on_the_pay_of_that_month(world):
    world.seed("payroll_salary_revisions", {"id": "v1", "firm_id": FIRM, "client_id": CLIENT, "employee_id": EMP, "effective_from": "2026-11-01", "basic_paise": 60_000_00})

    def ask(month):
        return P.try_a_pay_head_formula(HEAD, payroll_requests.PayHeadFormulaTryIn(client_id=CLIENT, formula="5% of basic", month=month), current_user=USER)["data"]
    assert ask(OCT)["people"] == [{"employee_id": EMP, "name": "Asha", "amount_paise": 2_000_00, "problem": None}] and ask("2026-11")["total_paise"] == 3_000_00
    assert world.rows("payroll_pay_head_formulas") == []


def test_a_formula_changed_after_the_draft_is_said_at_the_release(world):
    _keep(); _give()
    held = pay_head_service.held_for(world, FIRM, CLIENT, OCT)
    slip = {**_slip(_emp("5% of basic"), working_days=26, lop_days=2), "employee_id": EMP}
    row = world.rows("payroll_employees")[0]
    assert slip_gaps._own_head_gaps([slip], {EMP: row}, OCT, held) == []
    world.rows("payroll_pay_head_formulas")[0]["formula"] = "6% of basic"
    (said,) = slip_gaps._own_head_gaps([slip], {EMP: row}, OCT, pay_head_service.held_for(world, FIRM, CLIENT, OCT))
    assert "Recompute the run" in said
