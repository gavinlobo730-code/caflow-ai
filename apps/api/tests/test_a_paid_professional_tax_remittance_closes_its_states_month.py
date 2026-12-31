"""A professional tax payment recorded on time and in full closes that state's month on the compliance calendar (POST-A-894).

WHAT WAS WRONG
    The calendar has carried professional tax dates since 26-12-2026 (POST-B-152), and the hand-off, where the payment is recorded, never told
    it: a month paid and recorded went on to read Overdue. ESI's half had been closed by POST-A-267.

WHAT IS HELD
    * the state's own month closes when the entry is PAID, payroll's finalised run deducted that much or less from the employees of THAT state,
      and it was paid on or before the state's own date; each way of failing leaves it open with its own sentence;
    * Karnataka and Maharashtra take a return with the tax: a return submitted late leaves the month open, and a month closed says the entry
      is what says the return was filed;
    * a Maharashtra client that files yearly is told that one month closes nothing; a state with no date answers nothing;
    * another state's, another month's and another client's rows do not move; the ESI rule and its words are what they were.
"""
from __future__ import annotations

from datetime import date

import pytest

from services.payroll import fund_returns
from repositories.compliance_records_repository import compliance_records_repo
from services import esi_deposit_closes_obligation as esi
from services import pt_payment_closes_obligation as closes
from tests.e2e_harness import FakeDB
from tests import stores

FIRM, CLIENT = "firm-1", "client-1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "email": "ca@f.test", "role": "Partner"}


@pytest.fixture
def world(monkeypatch):
    import services.audit_service as au
    import services.timeline_service as ts
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(closes, "ist_today", lambda: date(2026, 9, 1))
    yield
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _db(status="finalized") -> FakeDB:
    """June 2026: two staff in Karnataka at Rs 200, one in West Bengal at Rs 110, and one in Maharashtra at Rs 200."""
    db = FakeDB()
    db.seed("payroll_runs", {"id": "run-1", "firm_id": FIRM, "client_id": CLIENT, "month": "2026-06", "status": status})
    for i, (state, pt) in enumerate([("KA", 200_00), ("ka", 200_00), ("WB", 110_00), ("MH", 200_00)]):
        db.seed("payroll_employees", {"id": f"e{i}", "firm_id": FIRM, "client_id": CLIENT, "pt_state": state})
        db.seed("payroll_slips", {"id": f"s{i}", "run_id": "run-1", "employee_id": f"e{i}", "pt_paise": pt})
    return db


def _row(otype, start="2026-06-01", end="2026-06-30", client=CLIENT):
    return compliance_records_repo.create({
        "firm_id": FIRM, "client_id": client, "compliance_type": "Payroll", "obligation_type": otype, "period_start": start,
        "period_end": end, "period_label": otype, "due_date": "2026-07-20", "status": "Not Started"})


def _entry(state="KA", **over):
    return {"scheme": "professional_tax", "state": state, "wage_month": "2026-06", "status": "paid", "amount_paise": 400_00,
            "paid_on": "2026-07-18", "submitted_on": "2026-07-18", "challan_number": "CH-7", **over}


def _close(db, entry, **over):
    return closes.close_for_recorded_remittance(**{**dict(db=db, firm_id=FIRM, client_id=CLIENT, remittance=entry, actor=USER,
                                                          may_write_compliance=True), **over})


def _status(row):
    return compliance_records_repo.find_by_id(row["id"])["status"]


def test_the_states_own_month_closes_and_nothing_else_moves(world):
    mine, wb, july, other = _row("PT_KA_DEPOSIT"), _row("PT_WB_DEPOSIT"), _row("PT_KA_DEPOSIT", "2026-07-01", "2026-07-31"), \
        _row("PT_KA_DEPOSIT", client="client-2")
    [said] = _close(_db(), _entry())
    assert said["closed"] and said["filed_on"] == "2026-07-18" and said["reference"] == "CH-7" and not said["needs_action"]
    assert "Karnataka takes the month's statement with the tax, and this entry says it was submitted on 18 Jul 2026" in said["message"]
    assert [_status(r) for r in (mine, wb, july, other)] == ["Filed", "Not Started", "Not Started", "Not Started"]
    assert _close(_db(), _entry()) == [], "a month already filed keeps its own date"


def test_west_bengal_takes_no_monthly_return(world):
    row = _row("PT_WB_DEPOSIT")
    [said] = _close(_db(), _entry("WB", amount_paise=110_00, paid_on="2026-07-21", submitted_on="2026-07-21"))
    assert said["closed"] and "with the tax" not in said["message"] and _status(row) == "Filed"


@pytest.mark.parametrize("db_status, over, says", [
    ("finalized", {"amount_paise": 399_99}, "is less than the ₹400.00 payroll computed for the month (deducted from the employees in Karnataka)"),
    ("finalized", {"amount_paise": 0}, "the amount paid was not recorded"),
    ("finalized", {"paid_on": "2026-07-21", "submitted_on": "2026-07-18"}, "after the due date 20 Jul 2026"),
    ("finalized", {"submitted_on": "2026-07-25"}, "it was submitted on 25 Jul 2026, when it was due by 20 Jul 2026"),
    ("finalized", {"submitted_on": None}, "no day it was submitted is recorded"),
    ("finalized", {"paid_on": None}, "no payment date"),
    ("draft", {}, "payroll has no finalised run"),
])
def test_what_leaves_it_open_is_said(world, db_status, over, says):
    row = _row("PT_KA_DEPOSIT")
    [said] = _close(_db(db_status), _entry(**over))
    assert not said["closed"] and said["needs_action"] and says in said["message"], said["message"]
    assert _status(row) == "Not Started"


def test_the_later_of_the_two_days_is_the_date_it_was_met(world):
    _row("PT_MH_DEPOSIT")
    [said] = _close(_db(), _entry("MH", amount_paise=200_00, paid_on="2026-07-10", submitted_on="2026-07-14"))
    assert said["filed_on"] == "2026-07-14" and "Maharashtra takes the month's return with the tax" in said["message"]


def test_a_yearly_filer_in_maharashtra_is_told_that_one_month_closes_nothing(world):
    row = _row("PT_MH_YEARLY_DEPOSIT", "2026-03-01", "2027-02-28")
    [said] = _close(_db(), _entry("MH", amount_paise=200_00))
    assert not said["closed"] and not said["needs_action"] and "files Maharashtra professional tax yearly" in said["message"]
    assert _status(row) == "Not Started"


def test_what_answers_nothing_and_who_may_not(world):
    row = _row("PT_KA_DEPOSIT")
    assert _close(_db(), _entry("GJ")) == [] and _close(_db(), _entry(status="submitted")) == []
    assert _close(_db(), _entry(scheme="esic")) == [], "ESI's own closer answers for ESI"
    [said] = _close(_db(), _entry(), may_write_compliance=False)
    assert "does not include Compliance" in said["message"]
    [said] = _close(_db(), _entry(), may_read_payroll=False)
    assert "does not include payroll" in said["message"] and "₹" not in said["message"] and _status(row) == "Not Started"


def test_the_route_asks_the_closer_of_the_scheme_and_a_failure_does_not_fail_the_recording(world, monkeypatch):
    assert fund_returns._obligation_closer({"scheme": "professional_tax"}) is closes and fund_returns._obligation_closer({"scheme": "esic"}) is esi
    _row("PT_KA_DEPOSIT")
    [said] = fund_returns._close_the_deposit_obligation(_db(), USER, CLIENT, _entry())
    assert said["closed"]
    monkeypatch.setattr(closes, "close_for_recorded_remittance", lambda **_k: (_ for _ in ()).throw(RuntimeError("down")))
    [said] = fund_returns._close_the_deposit_obligation(_db(), USER, CLIENT, _entry())
    assert not said["closed"] and "The remittance is recorded" in said["message"]


def test_retracting_an_entry_says_the_month_stays_filed(world):
    _row("PT_KA_DEPOSIT")
    db = _db()
    assert fund_returns._calendar_note_after_retraction(db, FIRM, CLIENT, _entry()) is None, "the month is open"
    _close(db, _entry())
    note = fund_returns._calendar_note_after_retraction(db, FIRM, CLIENT, _entry())
    assert note is not None and "still shows the Karnataka professional tax obligation for June 2026 as filed on 18 Jul 2026" in note
    assert fund_returns._calendar_note_after_retraction(db, FIRM, CLIENT, _entry(scheme="esic", state=None)) is None
