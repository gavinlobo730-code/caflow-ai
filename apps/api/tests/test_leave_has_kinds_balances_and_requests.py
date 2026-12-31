"""Leave: a client's own kinds, what each gives, requests, and the attendance sheet they fill (POST-B-154, migration 981)."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.payroll import attendance, leave
from routers import payroll_leave as R
from routers import portal_employee_leave as E
from services import leave_service as S
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "F1", "C1"
ITS_CLIENTS = {FIRM: [CLIENT]}
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
TODAY = date(2026, 12, 7)
SUNDAY = {6}
TEXT = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes" / "osh-code-2020.txt"


def _kind(**over) -> leave.Kind:
    return leave.kind_of({"id": "k", "name": "Earned leave", "counts_as": "earned", "gives": "year", "days": 12, "carries": False, "from_year": 2026, **over})


def _balance(kind, year=2026, *, as_on=TODAY, joined=date(2020, 1, 1), left=None, openings=None, taken=None, refused=None, worked=None, counted=None):
    return leave.balance(kind, year, as_on=as_on, joined=joined, left=left, openings=openings or {}, taken=taken or {}, refused=refused or {}, worked=worked or {}, counted=counted or {})


def test_the_code_says_what_the_module_says_it_says():
    text = re.sub(r"\s+", " ", TEXT.read_text(encoding="utf-8"))
    for words in ("that he has worked one hundred and eighty days or more in such calendar year", "one-day leave for every twenty days of his work",
                  "but he shall not earn leave for the period so counted", "if he has worked for one-fourth", "of the total number of days in the remainder of the calendar year",
                  "exceed thirty days", "the leave refused without any limit", "drawing wage exceeding eighteen thousand", "in which ten or more workers are employed"):
        assert words in text, words


# ── the days of a leave ─────────────────────────────────────────

@pytest.mark.parametrize("first, last, over, days", [
    (date(2026, 11, 5), date(2026, 11, 10), {}, "5"),                                     # Thursday to Tuesday, over one Sunday
    (date(2026, 11, 7), date(2026, 11, 9), {"holidays": {date(2026, 11, 9)}}, "1"),       # the Sunday and the holiday are at the end
    (date(2026, 11, 7), date(2026, 11, 9), {"holidays_inside_count": True}, "3"),         # a rule that counts the day inside
    (date(2026, 11, 7), date(2026, 11, 8), {"holidays_inside_count": True}, "1"),         # and never the one at the end
    (date(2026, 11, 5), date(2026, 11, 6), {"from_midday": True}, "1.5"), (date(2026, 11, 5), date(2026, 11, 5), {"until_midday": True}, "0.5")])
def test_a_leave_takes_the_working_days_in_it(first, last, over, days):
    said = {"from_midday": False, "until_midday": False, "weekly_off": SUNDAY, "holidays": set(), "holidays_inside_count": False, **over}
    assert leave.total(leave.days_of(first, last, **said)) == D(days)


@pytest.mark.parametrize("first, last, over, words", [
    (date(2026, 11, 8), date(2026, 11, 8), {}, "already a weekly off or a holiday"), (date(2026, 11, 9), date(2026, 11, 8), {}, "before the first"),
    (date(2026, 12, 30), date(2027, 1, 2), {}, "Ask for 2026 and 2027 apart"), (date(2026, 11, 9), date(2026, 11, 9), {"from_midday": True, "until_midday": True}, "first half or its second half")])
def test_a_leave_that_cannot_be_is_said_in_words(first, last, over, words):
    with pytest.raises(leave.LeaveError, match=words):
        leave.days_of(first, last, **{"from_midday": False, "until_midday": False, "weekly_off": SUNDAY, "holidays": set(), "holidays_inside_count": False, **over})


def test_the_days_without_pay_are_the_last_ones():
    days = [(date(2026, 11, d), D(1)) for d in (2, 3, 4)]
    assert leave.paid_and_unpaid(days, D("1.5")) == [(date(2026, 11, 2), D(1), D(0)), (date(2026, 11, 3), D("0.5"), D("0.5")), (date(2026, 11, 4), D(0), D(1))]


# ── what a year gives ───────────────────────────────────────────

@pytest.mark.parametrize("over, joined, as_on, days", [
    ({"gives": "year", "days": 12}, date(2020, 1, 1), TODAY, "12"), ({"gives": "year", "days": 15}, date(2026, 10, 20), TODAY, "4"),    # 3 months of 12: 3.75, to the nearest half
    ({"gives": "month", "days": "1.25"}, date(2020, 1, 1), TODAY, "15"), ({"gives": "month", "days": "1.25"}, date(2026, 10, 20), TODAY, "4"),
    ({"gives": "month", "days": "1.25"}, date(2020, 1, 1), date(2026, 3, 31), "4"), ({"gives": "year", "days": 12}, date(2027, 1, 5), TODAY, "0")])
def test_what_a_year_or_a_month_gives(over, joined, as_on, days):
    assert leave.given(_kind(**over), 2026, as_on=as_on, joined=joined).days == D(days)


@pytest.mark.parametrize("worked, counted, joined, days, usable", [
    ("230", "0", date(2020, 1, 1), "11", "11"), ("179", "0", date(2020, 1, 1), "8", "0"), ("175", "5", date(2020, 1, 1), "8", "8"),
    ("45", "0", date(2026, 7, 5), "2", "2"), ("44", "0", date(2026, 7, 5), "2", "0"), ("179", "0", date(2026, 1, 1), "8", "0")])    # 5 July leaves 180 days: a quarter is 45
def test_the_codes_own_rule(worked, counted, joined, days, usable):
    got = leave.given(_kind(gives="work", days=None, work_days=20, needs_days=180), 2026, as_on=TODAY, joined=joined, worked=D(worked), counted=D(counted))
    assert (got.days, got.usable, got.why is None) == (D(days), D(usable), D(usable) > 0)


def test_what_was_brought_in_is_unknown_until_it_is_said_and_is_never_nil():
    kind = _kind(carries=True, carry_most=30)
    said = _balance(kind)
    assert (said.opening, said.left) == (None, None) and leave.unpaid_needed(kind, D(3), said.left) == 0
    assert _balance(kind, openings={2026: D("4.5")}, taken={2026: D(2)}).left == D("14.5")
    assert _balance(kind, joined=date(2026, 7, 1)).left == D(6)              # somebody who joined here brought nothing in
    assert _balance(_kind()).left == D(12)                                   # a kind that is not carried has nothing to bring


@pytest.mark.parametrize("refused, carried", [("0", "30"), ("4", "34"), ("50", "36")])
def test_only_leave_that_was_refused_goes_over_the_limit(refused, carried):
    kind = _kind(carries=True, carry_most=30)
    year = _balance(kind, openings={2026: D(24)}, as_on=date(2026, 12, 31))
    assert year.left == D(36) and year.carried(kind, D(refused)) == D(carried)
    assert _balance(kind, 2027, as_on=date(2027, 1, 1), openings={2026: D(24)}, refused={2026: D(refused)}).opening == D(carried)
    assert _balance(kind, 2027, as_on=date(2027, 1, 1), openings={2026: D(24), 2027: D(10)}).opening == D(10)      # a figure recorded for a year outranks it


@pytest.mark.parametrize("over, words", [
    ({"name": "x"}, "2 to 60"), ({"name": "sick LEAVE"}, "already has a leave called"), ({"days": 0}, "how many days it gives"), ({"gives": "month", "days": 32}, "up to 31"),
    ({"gives": "work", "work_days": 0}, "days of work give one day"), ({"counts_as": "unpaid"}, "no balance to give"), ({"carries": True, "carry_most": "2.3"}, "whole or half")])
def test_a_rule_that_cannot_be_is_said_in_words(over, words):
    row = {"name": "Earned leave", "counts_as": "earned", "gives": "year", "days": 12, "carries": False, **over}
    assert any(words in p for p in leave.problems_of_kind(row, taken_names=["Sick leave"])), leave.problems_of_kind(row, taken_names=["Sick leave"])


def test_a_rule_below_section_32_is_said_and_the_codes_own_is_not():
    assert leave.short_of_the_code(_kind(**{**leave.THE_CODE, "from_year": 2026})) == []
    assert len(leave.short_of_the_code(_kind(gives="work", days=None, work_days=24, needs_days=240, holidays_inside_count=True))) == 5
    assert leave.short_of_the_code(_kind()) == []           # 12 days a year cannot be compared with days worked


# ── the attendance sheet takes half days ────────────────────────

def test_a_month_with_half_a_day_without_pay_is_typed_by_hand_and_is_not_rounded():
    line = leave.sheet_line("e1", "2026-08", working=25, joined=None, leave={leave.UNPAID: D("1.5")})
    assert line.days is None and "1.5 days without pay" in line.why and "whole days" in line.why
    whole = leave.sheet_line("e1", "2026-08", working=25, joined=None, leave={leave.UNPAID: D("2")})
    assert whole.why is None and whole.days["lop_days"] == 2.0 and whole.days["days_present"] == 23.0


def test_half_a_day_is_worked_or_on_leave_and_never_without_pay():
    row = attendance.build_row({"employee_id": "e", "working_days": 25, "days_present": 22.5, "casual_leaves": 1.5, "other_leaves": 1}, period="2026-11", who="Asha")
    assert row.as_write() == {"employee_id": "e", "working_days": 25, "days_present": 22.5, "casual_leaves": 1.5, "sick_leaves": 0, "earned_leaves": 0, "other_leaves": 1, "lop_days": 0}
    with pytest.raises(attendance.AttendanceError, match="0.5 for loss of pay, which is in whole days"):
        attendance.build_row({"working_days": 25, "days_present": 24.5}, period="2026-11", who="Asha")
    with pytest.raises(attendance.AttendanceError, match="whole or half days"):
        attendance.build_row({"working_days": 25, "days_present": 22.3}, period="2026-11", who="Asha")


# ── the doors ───────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    for module in (R, E):
        monkeypatch.setattr(module, "ist_today", lambda: TODAY, raising=False)
    monkeypatch.setattr(S, "ist_today", lambda: TODAY)
    monkeypatch.setattr(S, "service_db_or_503", lambda _what: db)
    monkeypatch.setattr(R, "_db", lambda: db)
    monkeypatch.setattr(E, "_portal_db", lambda _e: db)
    monkeypatch.setattr(E, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(R.personal_data_access, "record", lambda *a, **k: None)
    monkeypatch.setattr(R, "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Kaveri Pumps"})
    db.seed("client_payroll_settings", {"id": "s", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for i, name, joined, to in (("e1", "Asha", "2020-01-01", "e2"), ("e2", "Ravi", "2020-01-01", None), ("e3", "Meena", "2026-11-12", "e2")):
        db.seed("payroll_employees", {"id": i, "firm_id": FIRM, "client_id": CLIENT, "name": name, "status": "active", "joining_date": joined, "reports_to_employee_id": to})
    for i, name, counts_as, gives, days in (("cl", "Casual leave", "casual", "year", 8), ("mat", "Maternity leave", "other", "none", None), ("lwp", "Leave without pay", "unpaid", "none", None)):
        db.seed("payroll_leave_kinds", {"id": i, "firm_id": FIRM, "client_id": CLIENT, "name": name, "counts_as": counts_as, "gives": gives, "days": days, "work_days": None, "needs_days": None,
                                        "carries": False, "carry_most": None, "half_days": True, "holidays_inside_count": False, "counts_as_worked": False, "paid_on_leaving": gives == "year",
                                        "from_year": 2026, "is_active": True, "created_at": f"2026-01-0{len(db.rows('payroll_leave_kinds')) + 1}"})
    return db


def _record(kind="cl", first="2026-11-02", last="2026-11-04", employee="e1", approve=True, **over):
    return R.record_leave(R.LeaveRecordedIn(client_id=CLIENT, employee_id=employee, kind_id=kind, first_day=first, last_day=last, approve=approve, **over), current_user=USER)["data"]


def _left(employee="e1", kind="cl", year=2026):
    people = R.leave_of_the_year(CLIENT, year, current_user=USER)["data"]["people"]
    return next(b for p in people if p["employee_id"] == employee for b in p["balances"] if b["kind_id"] == kind)


def test_an_approved_leave_comes_off_the_balance_and_a_cancelled_one_goes_back(world):
    row = _record()
    assert _left()["left"] == 5 and _left()["taken"] == 3 and _left("e2")["left"] == 8
    R.cancel(row["id"], R.LeaveCancelIn(client_id=CLIENT, note="Came to work"), current_user=USER)
    assert _left()["left"] == 8


def test_what_the_balance_does_not_cover_is_approved_without_pay_only_when_somebody_says_so(world):
    with pytest.raises(HTTPException) as short:
        _record(last="2026-11-13")                                           # eleven working days, eight held
    assert short.value.status_code == 409 and "Asha has 8 days of Casual leave left and this takes 11 days. Approve it with 3 days without pay" in short.value.detail
    assert _record(last="2026-11-13", unpaid_days=3)["unpaid_days"] == "3" and _left()["left"] == 0
    lines = R.sheet_from_leave(CLIENT, "2026-11", current_user=USER)["data"]
    asha = next(x for x in lines["lines"] if x["employee_id"] == "e1")
    assert lines["working_days"] == 25 and asha["days"] == {"working_days": 25, "days_present": 14, "casual_leaves": 8, "sick_leaves": 0, "earned_leaves": 0, "other_leaves": 0, "lop_days": 3}


def test_a_leave_without_pay_is_all_without_pay_and_one_with_no_balance_is_all_paid(world):
    assert _record("lwp")["unpaid_days"] == "3" and _record("mat", "2026-11-09", "2026-11-14")["unpaid_days"] == "0"


def test_two_leaves_never_cover_the_same_half_day(world):
    _record(first="2026-11-05", last="2026-11-05", until_midday=True)
    _record("lwp", first="2026-11-05", last="2026-11-05", from_midday=True, approve=False)
    with pytest.raises(HTTPException) as twice:
        _record(first="2026-11-04", last="2026-11-05")
    assert twice.value.status_code == 409 and "already leave from 05 Nov 2026" in twice.value.detail


def test_a_finalised_month_takes_no_new_days_without_pay(world):
    world.seed("payroll_runs", {"id": "r", "firm_id": FIRM, "client_id": CLIENT, "month": "2026-11", "status": "finalized"})
    with pytest.raises(HTTPException) as shut:
        _record("lwp")
    assert shut.value.status_code == 409 and "Payroll for November 2026 is finalised" in shut.value.detail
    assert _record()["status"] == "approved"                                 # leave with pay changes no pay


def test_the_sheet_says_who_has_to_be_typed_by_hand_and_where_it_differs(world):
    _record()
    world.seed("payroll_leave_holidays", {"id": "h", "firm_id": FIRM, "client_id": CLIENT, "on_date": "2026-11-09", "name": "Diwali"})
    world.seed("attendance", {"id": "a", "firm_id": FIRM, "employee_id": "e1", "year": 2026, "month": 11, "casual_leaves": 1, "sick_leaves": 0, "earned_leaves": 0, "other_leaves": 0, "lop_days": 2})
    said = R.sheet_from_leave(CLIENT, "2026-11", current_user=USER)["data"]
    assert said["working_days"] == 24 and said["differences"] == ["Asha: Casual leave: 3 days approved, 1 day on the sheet."]
    assert next(x for x in said["lines"] if x["employee_id"] == "e3")["why"] == "joined on 12 Nov 2026: type this month by hand"


def test_the_codes_rule_counts_the_sheets_and_names_the_months_with_none(world):
    world.seed("payroll_leave_kinds", {**{k: v for k, v in leave.THE_CODE.items()}, "id": "el", "firm_id": FIRM, "client_id": CLIENT, "from_year": 2026, "is_active": True, "created_at": "2026-02-01"})
    for m in range(1, 11):
        world.seed("attendance", {"id": f"a{m}", "firm_id": FIRM, "employee_id": "e1", "year": 2026, "month": m, "days_present": 23.5})
    R.save_opening("e1", R.LeaveOpeningIn(client_id=CLIENT, kind_id="el", year=2026, days=D("6.5")), current_user=USER)
    mine = _left(kind="el")
    assert (mine["opening"], mine["given"], mine["left"]) == (6.5, 11, 17.5) and mine["why"] == "No attendance is saved for November, so those days are not counted."
    assert _left("e2", "el")["left"] is None                                 # nobody has said what Ravi brought in
    owed = R.owed_on_leaving("e1", CLIENT, date(2026, 12, 7), current_user=USER)["data"]["kinds"]
    assert {k["kind"]: k["days"] for k in owed} == {"Casual leave": 8, "Earned leave": 17.5}


def test_a_kind_somebody_used_is_switched_off_and_not_removed(world):
    _record()
    with pytest.raises(HTTPException) as used:
        R.remove_kind("cl", CLIENT, current_user=USER)
    assert used.value.status_code == 409 and "Switch it off instead" in used.value.detail
    R.remove_kind("mat", CLIENT, current_user=USER)
    assert [k["id"] for k in world.rows("payroll_leave_kinds")] == ["cl", "lwp"]


# ── the employee's own door ─────────────────────────────────────

def _me(i):
    return {"employee_id": i, "firm_id": FIRM, "client_id": CLIENT, "auth_user_id": f"auth-{i}", "email": "x@y.test"}


def _ask(i, first="2026-12-14", last="2026-12-15"):
    return E.ask(R.LeaveAskedIn(kind_id="cl", first_day=first, last_day=last, reason="Wedding"), employee=_me(i))["data"]


def test_an_employee_asks_and_the_colleague_they_report_to_decides(world):
    asked = _ask("e1")
    seen = E.my_leave(employee=_me("e2"))["data"]
    assert seen["decides_for"] == 2 and [(w["employee"], w["days"], w["reason"]) for w in seen["waiting"]] == [("Asha", 2, "Wedding")]
    assert E.my_leave(employee=_me("e1"))["data"]["balances"][0]["asked"] == 2
    for nobody in ("e1", "e3"):
        with pytest.raises(HTTPException) as hidden:
            E.decide_for_a_colleague(asked["id"], E.ColleagueDecisionIn(approve=True), employee=_me(nobody))
        assert hidden.value.status_code == 404
    E.decide_for_a_colleague(asked["id"], E.ColleagueDecisionIn(approve=True), employee=_me("e2"))
    row = next(r for r in world.rows("payroll_leave_requests") if r["id"] == asked["id"])
    assert (row["status"], row["decided_by_employee_id"], row["decided_by"], row["by_day"]) == ("approved", "e2", None, [["2026-12-14", 1.0, 0.0], ["2026-12-15", 1.0, 0.0]])
    with pytest.raises(HTTPException) as again:
        E.decide_for_a_colleague(asked["id"], E.ColleagueDecisionIn(approve=False), employee=_me("e2"))
    assert again.value.status_code == 409


def test_an_employee_withdraws_their_own_request_and_nobody_elses(world):
    asked = _ask("e1")
    with pytest.raises(HTTPException) as other:
        E.withdraw(asked["id"], employee=_me("e3"))
    assert other.value.status_code == 404
    assert E.withdraw(asked["id"], employee=_me("e1"))["data"]["status"] == "withdrawn"


def test_nobody_decides_their_own_leave_by_going_round_in_a_circle(world):
    with pytest.raises(HTTPException) as circle:
        R.save_who_decides("e2", R.ReportsToIn(client_id=CLIENT, reports_to_employee_id="e1"), current_user=USER)
    assert circle.value.status_code == 422 and "decide each other's leave" in circle.value.detail
    assert R.save_who_decides("e1", R.ReportsToIn(client_id=CLIENT, reports_to_employee_id=None), current_user=USER)["data"]["reports_to_employee_id"] is None
