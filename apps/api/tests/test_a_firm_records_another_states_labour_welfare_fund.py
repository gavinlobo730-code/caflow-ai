"""A firm records another State's Labour Welfare Fund off the notification it read, and payroll, the hand-off, the payment and the calendar use it (POST-B-159).

The fourteen States here are not held in code: until a firm records one, an employee there is a named gap every month. The amounts in these tests are made up.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.payroll as payroll
from services.payroll import run_builder
from domain import compliance_engine as ce
from domain.compliance_names import OBLIGATION_NAMES
from domain.payroll import handoff, lwf, lwf_recorded
from domain.payroll.lwf import Recorded, Registration
from services import compliance_obligation_service as obligations
from services import lwf_payment_closes_obligation as closes
from services import lwf_service
from services import statutory_remittance_service as remittances
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "firm-1", "client-1"
TODAY = date(2026, 12, 28)


def _row(**kw):
    return {"state": "GJ", "effective_from": "2026-01-01", "employee_paise": 12_00, "employer_paise": 24_00, "count_months": [6, 12], "pay_by_months": 1,
            "pay_by_day": 14, "establishment": "a factory", "from_people": 10, "leaves_out": ["apprentice"], "notification_reference": "GHR/2026/1",
            "notification_date": "2025-12-20", "note": None, **kw}


def _emp(**kw):
    return {"id": "E1", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha", "status": "active", "is_active": True, "pt_state": "GJ", "joining_date": "2024-06-01",
            "basic_paise": 20_000_00, "da_percent": 0, "hra_percent": 0, "pf_applicable": False, "esi_applicable": False, "pt_applicable": False, **kw}


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    fake.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme"})
    fake.seed("payroll_employees", _emp())
    fake.seed("payroll_runs", {"id": "RUN", "firm_id": FIRM, "client_id": CLIENT, "month": "2026-12", "status": "draft"})
    monkeypatch.setattr(lwf_service, "service_db_or_503", lambda what: fake)
    return fake


def _reached(fake, state="GJ"):
    fake.seed("client_lwf_registrations", {"firm_id": FIRM, "client_id": CLIENT, "state": state, "is_reached": True, "reached_since": None, "board_number": "G-1"})


# ── what may be recorded ──────────────────────────────────────────────────────

@pytest.mark.parametrize("over, says", [
    ({"state": "MH"}, "already worked out here from its own Act"), ({"state": "RJ"}, "Choose the State from the list"),
    ({"employee_paise": 0, "employer_paise": 0}, "not both"), ({"employer_paise": 6_000_00}, "above Rs 5,000"), ({"employee_paise": 12_50}, "whole rupees"),
    ({"count_months": [6, 6]}, "Choose the months"), ({"establishment": " "}, "who the State's Act reaches"), ({"notification_reference": ""}, "which notification"),
    ({"notification_date": "2027-01-01"}, "after today")])
def test_a_set_that_cannot_be_right_is_refused_in_words(over, says):
    assert lwf_recorded.problem_with(_row(), [], TODAY) is None
    assert says in (lwf_recorded.problem_with(_row(**over), [], TODAY) or "")


def test_two_sets_of_one_state_agree_on_the_months_and_the_day():
    later = _row(effective_from="2026-07-01", employee_paise=15_00)
    assert lwf_recorded.problem_with(later, [_row()], TODAY) is None
    assert "different months or another pay-by day" in (lwf_recorded.problem_with({**later, "count_months": [12]}, [_row()], TODAY) or "")


def test_a_row_for_a_state_held_here_is_never_used():
    assert lwf_recorded.acts_of([_row(state="MH", employee_paise=1_00)])["MH"] is lwf.ACTS["MH"]
    assert set(lwf_recorded.may_be_recorded()) == set(lwf.LEVYING_STATES) - set(lwf.ACTS)


def test_every_state_that_levies_it_has_a_deadline_of_its_own_with_a_name():
    assert set(ce.LWF_OBLIGATION_TYPES) == set(lwf.LEVYING_STATES)
    assert all(OBLIGATION_NAMES[t] == f"Labour Welfare Fund, {lwf.LEVYING_STATES[code]}" for code, t in ce.LWF_OBLIGATION_TYPES.items())


# ── the days ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("months, count, starts, words", [
    ([6, 12], date(2026, 12, 31), date(2026, 7, 1), "July to December 2026"), ([6, 12], date(2026, 6, 30), date(2026, 1, 1), "January to June 2026"),
    ([3], date(2027, 3, 31), date(2026, 4, 1), "April 2026 to March 2027"), ([3, 9], date(2027, 3, 31), date(2026, 10, 1), "October 2026 to March 2027"),
    (list(range(1, 13)), date(2027, 2, 28), date(2027, 2, 1), "February 2027")])
def test_a_period_begins_the_day_after_the_count_before_it(months, count, starts, words):
    act = lwf_recorded.acts_of([_row(count_months=months)])["GJ"]
    assert lwf.count_day("GJ", count.year, count.month, {"GJ": act}) == count
    assert (lwf.period_start(act, count), lwf.period_words(act, count)) == (starts, words)


@pytest.mark.parametrize("after, day, due", [(1, 14, date(2027, 1, 14)), (0, 31, date(2026, 12, 31)), (2, 31, date(2027, 2, 28)), (3, 15, date(2027, 3, 15))])
def test_the_pay_by_day_is_the_one_recorded(after, day, due):
    act = lwf_recorded.acts_of([_row(pay_by_months=after, pay_by_day=day)])["GJ"]
    assert act.paid_by(date(2026, 12, 31)) == due


# ── the run ───────────────────────────────────────────────────────────────

def _run(monkeypatch, fake, month="2026-12"):
    wire_e2e(monkeypatch, fake, [payroll])
    done = run_builder._compute_and_store_slips(fake, FIRM, CLIENT, month, "RUN")
    return fake.rows("payroll_slips")[-1], [g for g in done["statutory_gaps"] if "Welfare" in g]


def test_nothing_recorded_is_the_gap_it_always_was(monkeypatch, db):
    slip, gaps = _run(monkeypatch, db)
    assert slip["lwf_employee_paise"] == 0 and len(gaps) == 1 and "record it under Settings, Statutory values" in gaps[0]


def test_recorded_and_not_answered_asks_whether_the_client_is_one(monkeypatch, db):
    db.seed("firm_lwf_amounts", {**_row(), "firm_id": FIRM})
    slip, gaps = _run(monkeypatch, db)
    assert slip["lwf_employee_paise"] == 0 and len(gaps) == 1 and "Rs 12 from the employee and Rs 24 from the employer" in gaps[0] and "a factory" in gaps[0]


def test_recorded_and_answered_is_taken_and_another_firms_row_is_not(monkeypatch, db):
    db.seed("firm_lwf_amounts", {**_row(), "firm_id": FIRM})
    db.seed("firm_lwf_amounts", {**_row(state="WB"), "firm_id": "another"})
    _reached(db)
    slip, gaps = _run(monkeypatch, db)
    assert (slip["lwf_employee_paise"], slip["lwf_employer_paise"], slip["net_paise"]) == (12_00, 24_00, 19_988_00) and gaps == []
    assert "WB" not in lwf_service.acts(db, FIRM)


# ── paying it, and the calendar ───────────────────────────────────────────────

def _fund():
    acts = lwf_recorded.acts_of([_row()])
    return Recorded({"GJ": Registration(True, None, "G-1")}, acts)


def test_the_hand_off_says_what_was_recorded_and_from_where():
    [panel] = handoff.labour_welfare_fund_obligations(wage_month="2026-12", shares={"GJ": (3, 36_00, 72_00)}, numbers={"GJ": "G-1"}, recorded_by_state={}, acts=_fund().acts)
    assert (panel.title, panel.due_date, panel.period_label) == ("Labour Welfare Fund — Gujarat", "2027-01-14", "July to December 2026")
    assert "by the 14th of the month after the count, as recorded from GHR/2026/1" in panel.due_note and panel.statute == "GHR/2026/1"


def test_the_payment_is_entered_for_the_month_counted(db):
    held = _fund().acts
    remittances._validate_the_fund("2026-12", "GJ", "paid", held)
    with pytest.raises(remittances.RemittanceError, match="staff of June or December"):
        remittances._validate_the_fund("2026-11", "GJ", "paid", held)
    with pytest.raises(remittances.RemittanceError, match="Maharashtra or Karnataka or Gujarat"):
        remittances._validate_the_fund("2026-12", "WB", "paid", held)


def test_the_calendar_carries_its_two_dates():
    specs, gaps = obligations._lwf_obligations("2026-27", (_fund(), {"GJ"}))
    assert [(s["obligation_type"], s["period_start"], s["due_date"]) for s in specs] == [
        ("LWF_GJ_DEPOSIT", "2026-01-01", "2026-07-14"), ("LWF_GJ_DEPOSIT", "2026-07-01", "2027-01-14")] and gaps == []
    specs, gaps = obligations._lwf_obligations("2026-27", (Recorded({}, _fund().acts), {"GJ"}))
    assert specs == [] and "Gujarat's Labour Welfare Fund" in gaps[0]


def test_a_payment_names_the_period_it_closes(db):
    entry = {"scheme": "lwf", "state": "GJ", "wage_month": "2026-12", "status": "paid"}
    assert closes._count_day_of(db, FIRM, entry) is None, "not recorded: nothing to close"
    db.seed("firm_lwf_amounts", {**_row(), "firm_id": FIRM})
    act, on = closes._count_day_of(db, FIRM, entry)
    assert closes._what(act, on) == "Gujarat Labour Welfare Fund obligation for July to December 2026"


# ── changing what was recorded ───────────────────────────────────────────────

def _record(db, **over):
    lwf_service.record_amounts(db, firm_id=FIRM, row=_row(**over), user_id="u")
    return lwf_service.recorded_amounts(db, FIRM)


def test_a_set_is_kept_replaced_on_its_own_day_and_followed_by_a_later_one(db):
    assert [r["employee_paise"] for r in _record(db)] == [12_00]
    assert [r["employee_paise"] for r in _record(db, employee_paise=13_00)] == [13_00]
    rows = _record(db, effective_from="2027-01-01", employee_paise=15_00)
    assert len(rows) == 2
    acts = lwf_service.acts(db, FIRM)
    assert lwf.rate_on("GJ", date(2026, 12, 31), acts).employee_paise == 13_00 and lwf.rate_on("GJ", date(2027, 6, 30), acts).employee_paise == 15_00


def test_a_released_month_is_not_changed_under(db):
    _record(db)
    db.rows("payroll_runs")[0]["status"] = "finalized"
    assert _record(db, employee_paise=13_00)[0]["employee_paise"] == 13_00, "no client is within the fund yet, so no payslip took it"
    _reached(db)
    for change in (lambda: _record(db, employee_paise=14_00), lambda: _record(db, effective_from="2026-12-01", employee_paise=14_00), lambda: _record(db, pay_by_day=15),
                   lambda: lwf_service.remove_amounts(db, firm_id=FIRM, state="gj", effective_from="2026-01-01")):
        with pytest.raises(HTTPException) as refused:
            change()
        assert refused.value.status_code == 409 and "December 2026 is released for 1 client" in refused.value.detail
    assert len(_record(db, effective_from="2027-01-01", employee_paise=14_00)) == 2, "a later day changes nothing that was released"
    with pytest.raises(HTTPException) as missing:
        lwf_service.remove_amounts(db, firm_id=FIRM, state="WB", effective_from="2026-01-01")
    assert missing.value.status_code == 404


def test_a_client_can_be_answered_for_only_where_the_amounts_are_known(db):
    say = dict(firm_id=FIRM, client_id=CLIENT, state="GJ", reached=True, since=None, number="", user_id="u")
    with pytest.raises(HTTPException) as refused:
        lwf_service.record(db, **say)
    assert "a State you have recorded" in refused.value.detail
    _record(db)
    lwf_service.record(db, **say)
    assert lwf_service.registrations(db, FIRM, CLIENT)["GJ"].reached is True
