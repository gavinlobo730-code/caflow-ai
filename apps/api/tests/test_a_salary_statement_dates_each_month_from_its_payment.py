"""POST-A-745: the salary statement dates each month's tax from the day the salary was paid, and puts it in that day's quarter.

Tax on salary is deducted "at the time of payment" (section 192(1) of the 1961 Act; section 392(1) of the 2025 Act), and the quarterly
statement is a statement of the tax deducted, for the quarter (Rule 31A(1) of the 1962 Rules; rule 219(1) of the 2026 Rules). The
builder used to date every row the wage month's last day and take the quarter's three wage months, so November's salary paid on 1
December was dated 30 November, and March's salary paid on 2 April sat in Q4 of the year before the one it was deducted in.
"""
from __future__ import annotations

from datetime import date

import pytest

import routers.payroll as pr
from services.payroll import salary_statement
from domain.payroll import form24q
from domain.payroll.form24q import build_24q_from_payroll, to_csv
from domain.tds.tds_computer import TDSDeducteeRecord
from tests.e2e_harness import FakeDB, wire_e2e


def _slip(**over) -> dict:
    base = dict(employee_id="e1", gross_paise=1_00_000_00, tds_paise=5_000_00)
    base.update(over)
    return base


def _build(slips_by_month, *, quarter, financial_year, paid_on=None):
    return build_24q_from_payroll(
        slips_by_month=slips_by_month, employees_by_id={"e1": {"id": "e1", "name": "Asha Kumar", "pan": "ABCCE1234F"}},
        challans=[{"challan_no": "1", "bsr_code": "0510308", "payment_date": "2026-01-05", "section": "192", "tds_paise": 1}],
        record_cls=TDSDeducteeRecord, financial_year=financial_year, quarter=quarter, paid_on_by_month=paid_on or {})


def test_a_row_is_dated_the_day_the_salary_was_paid():
    src = _build({"2025-11": [_slip()]}, quarter="Q3", financial_year="2025-26", paid_on={"2025-11": date(2025, 12, 1)})
    (row,) = src.deductees
    assert row.payment_date == "2025-12-01"
    assert src.notes == []


def test_a_month_paid_in_the_next_quarter_leaves_this_statement_and_says_where_it_belongs():
    src = _build({"2025-06": [_slip()], "2025-05": [_slip()]}, quarter="Q1", financial_year="2025-26",
                 paid_on={"2025-06": date(2025, 7, 2), "2025-05": date(2025, 6, 1)})
    assert [r.payment_date for r in src.deductees] == ["2025-06-01"]
    (note,) = src.notes
    assert "June 2025's salary was paid on 02 Jul 2025, after Q1" in note and "Q2 of FY 2025-26" in note


def test_and_joins_the_statement_of_the_quarter_it_was_paid_in():
    src = _build({"2025-06": [_slip()], "2025-07": [_slip()]}, quarter="Q2", financial_year="2025-26",
                 paid_on={"2025-06": date(2025, 7, 2), "2025-07": date(2025, 8, 1)})
    assert sorted(r.payment_date for r in src.deductees) == ["2025-07-02", "2025-08-01"]
    assert any("June 2025's salary was paid on 02 Jul 2025, so its tax is in this statement" in n for n in src.notes)


def test_march_paid_in_april_is_in_the_next_years_first_quarter_and_names_the_open_reading():
    q1 = _build({"2026-03": [_slip()], "2026-04": [_slip()]}, quarter="Q1", financial_year="2026-27",
                paid_on={"2026-03": date(2026, 4, 2), "2026-04": date(2026, 5, 1)})
    assert sorted(r.payment_date for r in q1.deductees) == ["2026-04-02", "2026-05-01"]
    assert all(r.section == "392" for r in q1.deductees)       # deducted in tax year 2026-27, under the 2025 Act
    (note,) = q1.notes
    assert "March 2026's salary was paid on 02 Apr 2026" in note and "30 April (Rule 30(2)(a)" in note
    q4 = _build({"2026-03": [_slip()]}, quarter="Q4", financial_year="2025-26", paid_on={"2026-03": date(2026, 4, 2)})
    assert q4.deductees == []
    assert "Q1 of FY 2026-27" in q4.notes[0]


def test_a_month_with_no_payment_recorded_keeps_its_own_quarter_and_last_day_and_is_named():
    src = _build({"2025-08": [_slip()], "2025-06": [_slip()]}, quarter="Q2", financial_year="2025-26")
    assert [r.payment_date for r in src.deductees] == ["2025-08-31"]      # June, undated, stays in Q1
    (note,) = src.notes
    assert "No payment is recorded for the salary of August 2025" in note and "last day" in note


def test_a_settlement_is_dated_the_day_it_was_paid():
    src = _build({"2025-11": [_slip(paid_on="2025-11-20")]}, quarter="Q3", financial_year="2025-26")
    assert [r.payment_date for r in src.deductees] == ["2025-11-20"] and src.notes == []


def test_without_a_quarter_every_slip_handed_in_is_taken_as_before():
    src = build_24q_from_payroll(slips_by_month={"2025-11": [_slip()]}, employees_by_id={"e1": {"id": "e1", "name": "A", "pan": "ABCCE1234F"}},
                                 challans=[], record_cls=TDSDeducteeRecord, financial_year="2025-26")
    assert [r.payment_date for r in src.deductees] == ["2025-11-30"]


def test_the_notes_are_in_the_working_paper():
    src = _build({"2025-06": [_slip()]}, quarter="Q1", financial_year="2025-26", paid_on={"2025-06": date(2025, 7, 2)})
    text = to_csv(src, financial_year="2025-26", quarter="Q1").decode("utf-8-sig")
    assert "# NOTE: June 2025's salary was paid on 02 Jul 2025" in text


def test_the_months_before_a_quarter_cross_the_year():
    assert form24q.months_before("2026-04", 3) == ["2026-01", "2026-02", "2026-03"]
    assert form24q.months_before("2027-01", 3) == ["2026-10", "2026-11", "2026-12"]


# ── the route reads the payment day off the books ─────────────────────────────

FIRM, CLIENT, EMP = "FIRM-A", "CLI", "EMP-1"
CALLER = {"firm_id": FIRM, "id": "u1", "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [pr])
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM})
    d.seed("payroll_employees", {"id": EMP, "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Rao", "pan": "ABCPA1234A"})
    return d


def _paid_run(db, month, paid_on, *, tds=25_000_00):
    entry = db.seed("journal_entries", {"firm_id": FIRM, "client_id": CLIENT, "entry_date": paid_on})
    run = db.seed("payroll_runs", {"firm_id": FIRM, "client_id": CLIENT, "month": month, "status": "paid",
                                   "disbursement_journal_entry_id": entry["id"]})
    db.seed("payroll_slips", {"run_id": run["id"], "employee_id": EMP, "gross_paise": 3_00_000_00, "tds_paise": tds,
                              "pf_employee_paise": 0, "esi_employee_paise": 0, "pt_paise": 0, "net_paise": 2_75_000_00})


def test_the_route_puts_december_paid_in_january_in_q4(db, monkeypatch):
    import services.salary_paid_on as spo
    monkeypatch.setattr(spo, "privileged_for", lambda d: d)
    _paid_run(db, "2026-11", "2026-12-01")
    _paid_run(db, "2026-12", "2027-01-02")
    q3, _m, _d = salary_statement._assemble_24q_source(db, CALLER, CLIENT, "2026-27", "Q3")
    assert [r.payment_date for r in q3.deductees] == ["2026-12-01"]
    assert any("December 2026's salary was paid on 02 Jan 2027" in n for n in q3.notes)
    q4, _m, _d = salary_statement._assemble_24q_source(db, CALLER, CLIENT, "2026-27", "Q4")
    assert [r.payment_date for r in q4.deductees] == ["2027-01-02"]
