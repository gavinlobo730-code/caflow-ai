"""An appraisal's increment becomes the member's salary in the firm's own payroll from its date (POST-A-589, decided by the owner on 29-11-2026).

It was recorded and changed nothing: a Partner who decided Rs 7,000 a month had to work it into basic, HRA and the rest by hand and type it again in payroll,
and nothing said whether anybody had.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.payroll_increment as doors
import services.appraisal_increment_service as service
import services.practice_staff_link_service as links
import services.team_appraisal_service as appraisals
import services.voluntary_pf_service as slips
from core import db_provider
from domain.payroll import increment as rule
from tests.e2e_harness import FakeDB

FIRM, PRACTICE = "00000000-0000-4000-8000-0000000000f1", "00000000-0000-4000-8000-0000000000c1"
ASHA, EMP = "00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000e1"
FY = "2026-27"
PARTNER = {"id": "00000000-0000-4000-8000-0000000000b1", "auth_user_id": "auth-1", "firm_id": FIRM, "role": "Partner", "email": "p@f.in"}
PAY = {"basic_paise": 4_000_000, "hra_percent": 40, "da_percent": 0, "lta_paise": 0, "medical_paise": 125_000, "special_allowance_paise": 1_275_000, "other_allowances_paise": 0}


# ── the arithmetic ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("pay, amount", [
    (PAY, 700_000), (PAY, 123_457), ({"basic_paise": 4_000_000, "hra_percent": "40.00", "da_percent": 12.5}, 333_333), ({"basic_paise": 2_500_000}, 100_000),
    ({**PAY, "da_percent": 7, "other_allowances_paise": 99_999}, 1), ({"special_allowance_paise": 3_000_000}, 250_000),
])
def test_the_new_pay_is_the_old_one_and_the_increment_to_the_paisa_and_keeps_its_shape(pay, amount):
    before, after = rule.monthly_paise(pay), rule.raised(pay, amount)
    assert rule.monthly_paise(after) == before + amount
    assert (after.get("hra_percent"), after.get("da_percent")) == (pay.get("hra_percent"), pay.get("da_percent"))
    if amount >= 100_000 and pay.get("basic_paise"):
        assert abs(after["basic_paise"] * before - pay["basic_paise"] * (before + amount)) <= 100 * before, "basic grew as the whole did, to the rupee"
        assert after["basic_paise"] % 100 == 0


def test_a_pay_of_nothing_and_no_increment_are_refused_in_words():
    with pytest.raises(rule.CannotBeRaised, match="No monthly salary is recorded"):
        rule.raised({}, 100)
    with pytest.raises(rule.CannotBeRaised, match="no increment"):
        rule.raised(PAY, 0)


def test_the_month_first_paid_and_what_is_arrears():
    assert rule.first_month_paid(date(2027, 4, 1)) == "2027-04" and rule.first_month_paid(date(2027, 12, 15)) == "2028-01"
    assert rule.paid_at_the_old_pay(["2027-03", "2027-05", "2027-04"], date(2027, 4, 15)) == ["2027-04", "2027-05"]


def test_the_pay_it_starts_from_is_the_one_a_run_would_pay():
    """`pay_on` is the payroll run's own rule read for one person: the latest revision that has begun, over the master."""
    from services.payroll.pay_revisions import _pay_in_force
    revisions = [{"effective_from": "2026-04-01", **PAY, "basic_paise": 1}, {"effective_from": "2026-10-01", **PAY, "basic_paise": 2}]
    for on, latest in (("2026-03-01", None), ("2026-04-01", revisions[0]), ("2026-09-30", revisions[0]), ("2026-12-01", revisions[1])):
        merged = _pay_in_force({"id": "e", **PAY}, {"e": latest} if latest else {})
        assert rule.pay_on(PAY, revisions, on) == {h: merged.get(h) for h in rule.HEADS}


# ── against the books ────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    held = FakeDB()
    held.seed("team_appraisals", {"id": "ap1", "firm_id": FIRM, "member_id": ASHA, "financial_year": FY, "rating": 4, "notes": None, "increment_monthly_paise": 700_000,
                                  "increment_effective_from": "2027-04-01", "salary_revision_id": None, "decided_by": PARTNER["id"]})
    held.seed("payroll_employees", {"id": EMP, "firm_id": FIRM, "client_id": PRACTICE, "name": "Asha Rao", "staff_user_id": ASHA, "employee_code": "1", "designation": None, "status": "active", **PAY})
    held.seed("client_payroll_settings", {"id": "s1", "firm_id": FIRM, "client_id": PRACTICE, "payroll_enabled": True})
    for mod in (service, links):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: held)
    monkeypatch.setattr(slips.db_provider, "privileged_for", lambda _db: held)
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: held)
    monkeypatch.setattr(db_provider, "service_db", lambda: held)
    monkeypatch.setattr(doors, "_db", lambda _what: held)
    monkeypatch.setattr(doors, "get_internal_client_id", lambda _f: PRACTICE)
    monkeypatch.setattr(links, "get_internal_client_id", lambda _f: PRACTICE)
    monkeypatch.setattr(doors, "assert_practice_payroll_is_the_partners", lambda c, u: None)
    monkeypatch.setattr(doors, "assert_payroll_enabled", lambda *a: None)
    held.read = []
    monkeypatch.setattr(doors.personal_data_access, "record", lambda user, **k: held.read.append(k))
    held.logged = []
    monkeypatch.setattr(service, "log_event", lambda *a, **k: held.logged.append((a, k)))
    return held


def _plan():
    return doors.preview_increment(ASHA, FY, PARTNER)["data"]


def _carry():
    return doors.carry_increment(ASHA, doors.CarryIn(financial_year=FY), PARTNER)["data"]


def _month(db, month, status="finalized"):
    db.seed("payroll_runs", {"id": f"run-{month}", "firm_id": FIRM, "client_id": PRACTICE, "month": month, "status": status})
    db.seed("payroll_slips", {"id": f"slip-{month}", "run_id": f"run-{month}", "employee_id": EMP})


def test_the_salary_is_shown_before_and_after_and_then_recorded_once(db):
    plan = _plan()
    assert plan["why_not"] is None and (plan["before_total_paise"], plan["after_total_paise"]) == (7_000_000, 7_700_000)
    assert [h["paise"] for h in plan["after"]] == [4_400_000, 1_760_000, 0, 0, 137_500, 1_402_500, 0]
    assert "heads" not in plan and [r["client_id"] for r in db.read] == [PRACTICE], "who read whose salary is kept"
    assert db.rows("payroll_salary_revisions") == [], "looking writes nothing"
    done = _carry()
    (row,) = db.rows("payroll_salary_revisions")
    assert (row["id"], row["employee_id"], row["client_id"], row["effective_from"], row["basic_paise"], row["special_allowance_paise"]) == \
        (done["revision_id"], EMP, PRACTICE, "2027-04-01", 4_400_000, 1_402_500)
    assert row["created_by"] == PARTNER["id"] and "FY 2026-27" in row["reason"]
    assert db.logged[0][1]["actor_id"] == "auth-1" and db.logged[0][1]["new_data"]["monthly_paise"] == 7_700_000
    assert appraisals.of_member(FIRM, ASHA)[0]["in_payroll"] is True and "salary_revision_id" not in appraisals.of_member(FIRM, ASHA)[0]
    with pytest.raises(HTTPException) as again:
        _carry()
    assert again.value.status_code == 409 and "already in the firm's payroll, from 01 Apr 2027" in again.value.detail and len(db.rows("payroll_salary_revisions")) == 1


def test_a_click_that_stopped_before_the_appraisal_was_marked_is_finished_by_the_next(db):
    first = _carry()["revision_id"]
    db.rows("team_appraisals")[0]["salary_revision_id"] = None
    assert _carry()["revision_id"] == first and len(db.rows("payroll_salary_revisions")) == 1
    assert db.rows("team_appraisals")[0]["salary_revision_id"] == first


def test_months_already_paid_keep_what_they_were_paid_and_the_difference_is_named_as_arrears(db):
    _month(db, "2027-04")
    _month(db, "2027-05", "paid")
    _month(db, "2027-06", "draft")
    (note,) = _plan()["notes"]
    assert "April 2027 and May 2027 is released at the old salary" in note and "₹14,000.00 at full attendance" in note and "section 157" in note.replace("s.157", "section 157")
    assert _carry()["notes"] == [note]


def test_a_start_in_the_middle_of_a_month_is_first_paid_in_the_next_and_a_later_revision_is_named(db):
    db.rows("team_appraisals")[0]["increment_effective_from"] = "2027-04-16"
    db.seed("payroll_salary_revisions", {"id": "r9", "firm_id": FIRM, "client_id": PRACTICE, "employee_id": EMP, "effective_from": "2027-07-01", **PAY})
    _month(db, "2027-04")
    middle, short, later = _plan()["notes"]
    assert "first paid for May 2027" in middle and "April 2027 is released" in short and "at full attendance" not in short and "from 01 Jul 2027" in later


@pytest.mark.parametrize("change, words", [
    (lambda d: d.rows("payroll_employees")[0].update(staff_user_id=None), "not linked to an employee"),
    (lambda d: d.rows("client_payroll_settings")[0].update(payroll_enabled=False), "Payroll is not switched on"),
    (lambda d: d.rows("team_appraisals")[0].update(increment_monthly_paise=None, increment_effective_from=None), "no increment"),
    (lambda d: d.rows("payroll_employees")[0].update({k: 0 for k in PAY}), "No monthly salary is recorded"),
    (lambda d: d.seed("payroll_salary_revisions", {"id": "r1", "firm_id": FIRM, "client_id": PRACTICE, "employee_id": EMP, "effective_from": "2027-04-01", **PAY}),
     "Another salary revision from 01 Apr 2027 is already recorded for Asha Rao"),
])
def test_what_stands_in_the_way_is_said_and_nothing_is_written(db, change, words):
    change(db)
    before = len(db.rows("payroll_salary_revisions"))
    assert words in _plan()["why_not"]
    with pytest.raises(HTTPException) as refused:
        _carry()
    assert refused.value.status_code == 409 and words in refused.value.detail and len(db.rows("payroll_salary_revisions")) == before


def test_an_increment_in_the_payroll_is_not_changed_on_the_appraisal_and_the_rating_still_is(db):
    _carry()
    kept = dict(increment_monthly_paise=700_000, increment_effective_from="2027-04-01", decided_by=PARTNER["id"])
    assert appraisals.save(FIRM, ASHA, FY, rating=5, notes="More", **kept)["rating"] == 5
    for change in ({"increment_monthly_paise": 800_000}, {"increment_effective_from": "2027-05-01"}, {"increment_monthly_paise": None, "increment_effective_from": None}):
        with pytest.raises(HTTPException) as refused:
            appraisals.save(FIRM, ASHA, FY, rating=5, notes=None, **{**kept, **change})
        assert refused.value.status_code == 409 and "already in the firm's payroll" in refused.value.detail


def test_the_doors_ask_payroll_and_the_team_and_a_partner(db, monkeypatch):
    from core.permissions import rbac  # noqa: F401 - the pairs are read off the routes below
    asked = {}
    for route in doors.router.routes:
        asked[next(iter(route.methods))] = sorted(getattr(d.call, "_rbac", getattr(d.call, "pair", None)) or ("?", "?") for d in route.dependant.dependencies if d.call)
    assert set(asked) == {"GET", "POST"} and all(len(v) == 2 for v in asked.values())

    def not_a_partner(_client, _user):
        raise HTTPException(status_code=404, detail="Not found")
    monkeypatch.setattr(doors, "assert_practice_payroll_is_the_partners", not_a_partner)
    for act in (_plan, _carry):
        with pytest.raises(HTTPException) as refused:
            act()
        assert refused.value.status_code == 404
    assert db.rows("payroll_salary_revisions") == []
