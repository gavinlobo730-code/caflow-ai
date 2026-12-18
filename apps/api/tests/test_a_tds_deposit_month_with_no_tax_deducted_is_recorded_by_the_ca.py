"""A monthly TDS deposit in which no tax was deducted is recorded so by the CA, never by the product, and only where the books agree (POST-A-674).

WHAT WAS WRONG
    The compliance calendar carries a salary and a non-salary TDS deposit for every month of an engagement's year, and only a
    recorded challan closed one. A month with nothing deducted owes nothing (Rule 30(2): "all sums deducted" are paid by the
    seventh), had no challan, and turned overdue: the robot CA's company showed seven such months on 7-12-2026.

WHAT THIS HOLDS
    * the "not required" door takes both monthly TDS deposits, the screen is told so, and a quarterly statement is still refused;
    * it records a month whose books hold no tax: a finalised run that deducted none, a register with no deduction or only rows
      with none, and a month with nothing recorded at all (the CA's statement, said as such);
    * it refuses, in the books' own words and with nothing written, a month whose books hold tax (the run's slips, the register's
      rows), a month not yet over, a payroll run still in draft, and a month whose books could not be read;
    * the reply says that it records nothing deducted and not whether anything should have been;
    * the Compliance tab's read answers the same three states for the client's open months that have ended, and leaves out a
      settled month and the current one.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from core.ist_clock import ist_today
from domain import compliance_record_service as crs
from mock_data import MOCK_COMPLIANCE_RECORDS
from repositories.compliance_records_repository import compliance_records_repo
from services import tds_month_books as books
from tests.e2e_harness import FakeDB

REASON = "No tax was deducted in this month."


def _user(role="Partner"):
    return {"id": "u1", "firm_id": "F1", "role": role, "email": f"{role.lower()}@f1.test", "auth_user_id": f"auth-{role.lower()}"}


@pytest.fixture
def world(monkeypatch):
    import routers.compliance_ops as ops
    import services.audit_service as au
    import services.timeline_service as ts
    MOCK_COMPLIANCE_RECORDS.clear()
    db = FakeDB()
    db.seed("firms", {"id": "F1", "name": "F1", "locked_financial_years": []})
    monkeypatch.setattr(crs, "_filing_db", lambda: db)
    monkeypatch.setattr(ops.db_provider, "request_db_or_none", lambda: db)
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(ops.router)
    app.dependency_overrides[get_current_user] = lambda: _user()
    yield TestClient(app, raise_server_exceptions=False), db
    MOCK_COMPLIANCE_RECORDS.clear()


def _month(otype, year=2025, mon=10, status="Not Started"):
    start = date(year, mon, 1)
    end = date(year + (mon == 12), mon % 12 + 1, 1)
    return compliance_records_repo.create({
        "firm_id": "F1", "client_id": "C1", "compliance_type": "Payroll" if otype == books.SALARY else "TDS",
        "obligation_type": otype, "period_label": f"{otype} {start:%b %Y}", "period_start": start.isoformat(),
        "period_end": (end - timedelta(days=1)).isoformat(),
        "due_date": date(end.year, end.month, 7).isoformat(), "status": status})


def _run(db, month="2025-10", status="paid", slips=(0, 0)):
    run = db.seed("payroll_runs", {"firm_id": "F1", "client_id": "C1", "month": month, "status": status,
                                   "total_tds_paise": sum(slips)})
    for t in slips:
        db.seed("payroll_slips", {"run_id": run["id"], "tds_paise": t})
    return run


def _deduction(db, on="2025-10-14", tds=0):
    db.seed("tds_deductions", {"firm_id": "F1", "client_id": "C1", "transaction_date": on, "tds_paise": tds})


def _post(client, rec, reason=REASON):
    return client.post(f"/api/compliance/obligations/{rec['id']}/not-required", json={"reason": reason})


def _status(rec):
    return compliance_records_repo.find_by_id(rec["id"])["status"]


def test_the_door_takes_both_deposits_and_the_screen_is_told():
    assert books.TYPES <= crs.NOT_REQUIRABLE_OBLIGATION_TYPES
    assert crs.NO_TAX_DEDUCTED_OBLIGATION_TYPES == books.TYPES | books.STATEMENT_TYPES


def test_the_door_refuses_a_month_when_nobody_hands_it_the_books():
    """The rule layer cannot ask the books itself: a caller that hands it no answer gets a refusal, never a record."""
    MOCK_COMPLIANCE_RECORDS.clear()
    rec = _month(books.SALARY)
    with pytest.raises(crs.ValidationError, match="could not be asked"):
        crs.compliance_record_service.mark_not_required(rec["id"], REASON, firm_id="F1")
    assert _status(rec) == "Not Started"
    MOCK_COMPLIANCE_RECORDS.clear()


@pytest.mark.parametrize("slips,ok", [((0, 0), True), ((0, 125000), False)])
def test_a_finalised_salary_run_decides(world, slips, ok):
    client, db = world
    _run(db, slips=slips)
    rec = _month(books.SALARY)
    r = _post(client, rec)
    if ok:
        assert r.status_code == 200, r.text
        assert _status(rec) == "Not Required" and books.WHAT_IT_DOES_NOT_SAY in r.json()["data"]["message"]
    else:
        assert r.status_code == 422 and "₹1,250.00" in r.json()["detail"] and "record its challan" in r.json()["detail"]
        assert _status(rec) == "Not Started"


def test_a_draft_run_waits(world):
    client, db = world
    _run(db, status="draft", slips=(0,))
    rec = _month(books.SALARY)
    r = _post(client, rec)
    assert r.status_code == 422 and "still a draft" in r.json()["detail"] and _status(rec) == "Not Started"


def test_a_month_with_no_run_is_the_cas_statement(world):
    client, _db = world
    rec = _month(books.SALARY)
    assert _post(client, rec).status_code == 200 and _status(rec) == "Not Required"


@pytest.mark.parametrize("rows,ok", [((), True), ((0,), True), ((0, 5000), False)])
def test_the_register_decides_a_non_salary_month(world, rows, ok):
    client, db = world
    for t in rows:
        _deduction(db, tds=t)
    _deduction(db, on="2025-11-02", tds=99999)          # another month's tax is not this month's
    rec = _month(books.NON_SALARY)
    r = _post(client, rec)
    assert (r.status_code == 200) is ok, r.text
    assert _status(rec) == ("Not Required" if ok else "Not Started")
    if not ok:
        assert "₹50.00" in r.json()["detail"]


def test_a_month_not_over_waits(world):
    client, _db = world
    today = ist_today()
    rec = _month(books.NON_SALARY, year=today.year, mon=today.month)
    r = _post(client, rec)
    assert r.status_code == 422 and "not over yet" in r.json()["detail"] and _status(rec) == "Not Started"


def test_books_that_cannot_be_read_are_not_taken_as_nothing(world, monkeypatch):
    client, _db = world
    import routers.compliance_ops as ops
    monkeypatch.setattr(ops.db_provider, "request_db_or_none", lambda: None)
    rec = _month(books.NON_SALARY)
    r = _post(client, rec)
    assert r.status_code == 422 and "could not be read" in r.json()["detail"] and _status(rec) == "Not Started"


def _quarter(otype, year=2025, mon=10, status="Not Started"):
    start = date(year, mon, 1)
    end = date(year + (mon >= 10), (mon + 2) % 12 + 1, 1)
    return compliance_records_repo.create({
        "firm_id": "F1", "client_id": "C1", "compliance_type": "TDS", "obligation_type": otype,
        "period_label": f"{otype} {start:%b %Y}", "period_start": start.isoformat(),
        "period_end": (end - timedelta(days=1)).isoformat(), "due_date": date(year + 1, 1, 31).isoformat(), "status": status})


def test_a_salary_statement_for_a_quarter_whose_runs_deducted_nothing_is_recorded_not_required(world):
    """POST-A-673: s.200(3) asks the statement of a person "deducting any sum", after paying the tax deducted; a quarter whose three
    finalised runs deducted nothing owes none, and the answer quotes the reading."""
    client, db = world
    for m in ("2025-10", "2025-11", "2025-12"):
        _run(db, month=m, slips=(0, 0))
    rec = _quarter("TDS24Q")
    r = _post(client, rec)
    assert r.status_code == 200, r.text
    assert _status(rec) == "Not Required"


def test_a_salary_statement_is_refused_when_one_runs_of_the_quarter_deducted_tax(world):
    client, db = world
    _run(db, month="2025-10", slips=(0,))
    _run(db, month="2025-11", slips=(25000,))
    rec = _quarter("TDS24Q")
    r = _post(client, rec)
    assert r.status_code == 422 and "deducted" in r.json()["detail"] and "statement is owed" in r.json()["detail"]
    assert _status(rec) == "Not Started"


def test_a_salary_statement_waits_for_a_draft_run_in_the_quarter(world):
    client, db = world
    _run(db, month="2025-12", status="draft", slips=(0,))
    rec = _quarter("TDS24Q")
    r = _post(client, rec)
    assert r.status_code == 422 and "still a draft" in r.json()["detail"]


def test_a_resident_statement_reads_only_its_own_rows_of_the_register(world):
    client, db = world
    db.seed("tds_deductions", {"firm_id": "F1", "client_id": "C1", "transaction_date": "2025-11-02", "tds_paise": 50000,
                               "return_type": "27Q"})
    rec = _quarter("TDS26Q")
    assert _post(client, rec).status_code == 200 and _status(rec) == "Not Required"
    other = _quarter("TDS27Q")
    r = _post(client, other)
    assert r.status_code == 422 and "Form 27Q" in r.json()["detail"]


def test_a_register_row_with_no_statement_recorded_counts_against_every_statement(world):
    client, db = world
    _deduction(db, on="2025-12-05", tds=10000)
    for otype in ("TDS26Q", "TDS27Q"):
        rec = _quarter(otype)
        assert _post(client, rec).status_code == 422, otype


def test_a_quarter_not_over_waits_and_27eq_is_never_taken(world):
    client, _db = world
    today = ist_today()
    q_start_month = ((today.month - 1) // 3) * 3 + 1
    rec = _quarter("TDS26Q", year=today.year, mon=q_start_month)
    r = _post(client, rec)
    assert r.status_code == 422 and "not over yet" in r.json()["detail"]
    assert "TDS27EQ" not in crs.NOT_REQUIRABLE_OBLIGATION_TYPES


def test_the_reading_quotes_section_200_3_and_rule_29c_5():
    s = books.STATEMENT_NOT_DUE_READING
    assert '"deducting any sum"' in s and '"after paying the tax deducted"' in s and "section 397(3)(b)" in s
    assert "Rule 29C(5)" in s and '"irrespective of the fact that no tax has been deducted"' in s and "portal behaviour" in s


def test_the_compliance_tab_is_told_what_the_books_hold(world):
    client, db = world
    _run(db, month="2025-10", slips=(0,))
    _run(db, month="2025-11", slips=(40000,))
    _deduction(db, on="2025-10-20", tds=0)
    oct_salary, nov_salary = _month(books.SALARY), _month(books.SALARY, mon=11)
    oct_other, nov_other = _month(books.NON_SALARY), _month(books.NON_SALARY, mon=11)
    settled = _month(books.NON_SALARY, mon=12, status="Filed")
    today = ist_today()
    current = _month(books.NON_SALARY, year=today.year, mon=today.month)

    body = client.get("/api/compliance/tds-month-books", params={"client_id": "C1"}).json()["data"]

    months = body["months"]
    assert months[oct_salary["id"]]["state"] == books.NO_TAX
    assert months[nov_salary["id"]]["state"] == books.TAX and months[nov_salary["id"]]["deducted_paise"] == 40000
    assert months[oct_other["id"]]["state"] == books.NO_TAX
    assert months[nov_other["id"]]["state"] == books.NO_TAX and "no deduction" in months[nov_other["id"]]["sentence"]
    assert settled["id"] not in months and current["id"] not in months
    assert body["caution"] == books.WHAT_IT_DOES_NOT_SAY
