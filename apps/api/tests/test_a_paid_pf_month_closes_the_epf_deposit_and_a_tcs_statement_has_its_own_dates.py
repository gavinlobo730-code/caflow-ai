"""A month's provident fund payment is recorded and closes the EPF deposit, and the statement of tax collected is on the calendar (POST-A-267).

WHAT WAS WRONG
    * The EPF deposit stood on the calendar every month and nothing closed it: payroll recorded the RETURN (`epfo_ecr_filings`), which holds no
      payment date and no amount. PF Payable could not be tied to the bank entry that cleared it either.
    * A Form 27EQ saved in the TDS workspace for a year up to FY 2025-26 carried the TDS statements' due date, a fortnight late (31 July for 15
      July, 31 May for 15 May), and no such statement was ever on the calendar.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

import routers.payroll as payroll
from models import payroll_requests
from tests import seams
import routers.tds_workspace as tw
from domain import compliance_engine as ce
from domain.compliance import dates_in_force
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as calendar
from services import epf_payment_closes_obligation as closes
from services import statutory_remittance_service as register
from services.epf_payment_closes_obligation import Owed, judge
from tests.e2e_harness import FakeDB
from tests import stores

FIRM, CLIENT = "firm-1", "client-1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"}
SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources"
#: Three employees: Rs 3,600 and Rs 3,600 of shares, EDLI Rs 151 and the charge Rs 500 (the establishment's minimum).
OWED = Owed(employee=3_600_00, employer=3_600_00, edli=151_00, admin=500_00, charged=3)
TOTAL = 7_851_00


@pytest.fixture
def world(monkeypatch):
    import services.audit_service as au
    import services.timeline_service as ts
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(closes, "ist_today", lambda: date(2026, 12, 1))
    yield
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _judge(**kw):
    base = dict(today=date(2026, 12, 1), due=date(2026, 7, 15), month_start=date(2026, 6, 1), what="EPF deposit obligation for June 2026",
                owed=OWED, paid_paise=TOTAL, paid_on=date(2026, 7, 10), challan_number="TRRN-1")
    base.update(kw)
    return judge(**base)


# ── the rule ─────────────────────────────────────────────────────────────────

def test_what_is_owed_is_everything_on_the_challan():
    assert OWED.total == TOTAL
    paid = _judge()
    assert (paid.filed_on, paid.reference, paid.sentence) == (date(2026, 7, 10), "TRRN-1", None)


def test_a_payment_short_by_rounding_closes_and_says_so_and_a_rupee_more_does_not():
    """Half a rupee each on two charges for three employees: at most three rupees."""
    assert OWED.rounding == 3_00
    at_the_edge = _judge(paid_paise=TOTAL - 3_00)
    assert at_the_edge.filed_on == date(2026, 7, 10) and "₹3.00 less" in at_the_edge.sentence and "rounded for each employee" in at_the_edge.sentence
    short = _judge(paid_paise=TOTAL - 3_01)
    assert short.filed_on is None and "₹7,851" in short.sentence and "EDLI ₹151" in short.sentence


def test_the_two_shares_are_given_no_room_for_rounding():
    """The shares are the file's own whole rupees. With no charge worked, a rupee short is short."""
    bare = OWED._replace(edli=0, admin=0)
    assert bare.rounding == 0 and _judge(owed=bare, paid_paise=bare.total - 1_00).filed_on is None


def test_a_late_payment_or_a_month_with_no_finalised_run_closes_nothing():
    assert "after the due date 15 Jul 2026" in _judge(paid_on=date(2026, 7, 16)).sentence
    assert "no finalised run" in _judge(owed=None).sentence


# ── from the register to the calendar ────────────────────────────────────────

def _db(month="2026-06", status="finalized"):
    db = FakeDB()
    db.seed("payroll_runs", {"id": "run-1", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": status,
                             "total_edli_paise": OWED.edli, "total_pf_admin_paise": OWED.admin})
    for i in range(3):
        db.seed("payroll_slips", {"id": f"s{i}", "run_id": "run-1", "pf_employee_paise": 1_200_00, "pf_employer_paise": 1_200_00})
    db.seed("payroll_slips", {"id": "s-none", "run_id": "run-1", "pf_employee_paise": 0, "pf_employer_paise": 0})
    return db


def _obligation(month="2026-06", otype="EPF_DEPOSIT"):
    return compliance_records_repo.create({
        "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "Payroll", "obligation_type": otype, "period_label": month,
        "period_start": f"{month}-01", "period_end": f"{month}-28", "due_date": "2026-07-15", "status": "Not Started"})


def _record(monkeypatch, db, **over):
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *a, **k: None)
    body = {"scheme": "epf", "wage_month": "2026-06", "status": "paid", "paid_on": "2026-07-10", "challan_number": "TRRN-1", "amount_paise": TOTAL}
    body.update(over)
    return payroll.record_remittance(CLIENT, payroll_requests.RemittanceIn(**body), USER)


def test_recording_the_payment_closes_its_month_and_no_other(world, monkeypatch):
    june, july, esi = _obligation(), _obligation("2026-07"), _obligation(otype="ESI_DEPOSIT")
    out = _record(monkeypatch, _db())
    row = out["data"]["remittance"]
    assert (row["scheme"], row["paid_on"], row["submitted_on"]) == ("epf", "2026-07-10", "2026-07-10"), "one day is asked for: the day it was paid"
    said = out["data"]["compliance_obligations"]
    assert [a["closed"] for a in said] == [True] and "10 Jul 2026" in said[0]["message"] and "TRRN-1" in said[0]["message"]
    now = {k: compliance_records_repo.find_by_id(r["id"]) for k, r in (("june", june), ("july", july), ("esi", esi))}
    assert now["june"]["status"] == "Filed" and str(now["june"]["filed_date"])[:10] == "2026-07-10"
    assert now["july"]["status"] == now["esi"]["status"] == "Not Started"


def test_september_2026_is_judged_by_the_date_epfo_moved_it_to(world, monkeypatch):
    _obligation("2026-09")
    out = _record(monkeypatch, _db("2026-09"), wage_month="2026-09", paid_on="2026-10-30")
    assert out["data"]["compliance_obligations"][0]["closed"] is True
    assert dates_in_force.epf_deposit(2026, 9) == date(2026, 10, 31)


def test_the_return_alone_is_not_taken_here_and_an_epf_entry_has_no_state(world, monkeypatch):
    from fastapi import HTTPException
    for over in ({"status": "submitted", "paid_on": None}, {"state": "MH"}):
        with pytest.raises(HTTPException) as refused:
            _record(monkeypatch, _db(), **over)
        assert refused.value.status_code == 422


def test_a_retraction_says_the_month_stays_closed(world, monkeypatch):
    _obligation()
    db = _db()
    _record(monkeypatch, db)
    said = closes.note_after_retraction(db=db, firm_id=FIRM, client_id=CLIENT, remittance={"scheme": "epf", "wage_month": "2026-06"})
    assert "EPF deposit obligation for June 2026" in said and "does not reopen it" in said


def test_the_payment_is_tied_to_the_account_the_accrual_credits():
    from domain.payroll import ledger_accounts
    assert register._LIABILITY_LEDGER["epf"] is ledger_accounts.PF_PAYABLE and register._ACCOUNT_SHOWN["epf"] == "PF Payable"
    assert set(register._LIABILITY_LEDGER) == set(register._ACCOUNT_SHOWN) == set(register.SCHEMES)


class _EveryAccount(dict):
    """Each account named by its own key."""
    def __missing__(self, key):
        return key


def test_what_the_closer_asks_for_is_what_the_accrual_puts_on_pf_payable():
    """The journal credits PF Payable with the run's PF, EDLI and administrative charge; the closer must ask the same figure of the challan."""
    from services.phase2_journal_service import Phase2JournalService
    run = {"total_net_paise": 0, "total_pf_paise": OWED.employee + OWED.employer, "total_esi_paise": 0, "total_pt_paise": 0, "total_tds_paise": 0,
           "total_edli_paise": OWED.edli, "total_pf_admin_paise": OWED.admin, "total_gross_paise": OWED.employee, "month": "2026-06"}
    lines = Phase2JournalService._build_payroll_lines(
        _EveryAccount(), run,
        OWED.employer + OWED.edli + OWED.admin)
    assert [ln["credit_paise"] for ln in lines if ln["account_id"] == "pf"] == [OWED.total]


# ── the hand-off shows both acts ─────────────────────────────────────────────

def test_the_panel_shows_the_total_and_the_two_records_apart():
    from tests.test_the_handoff_says_what_goes_in_which_box import _epf
    paid = {"id": "r1", "scheme": "epf", "status": "paid", "amount_paise": TOTAL}
    panel = _epf(payment_recorded=paid).to_dict()
    assert panel["payment_recorded"] == paid and panel["recorded"] is None and "TRRN" in panel["payment_record_back"]
    figures = {f["label"]: f for f in panel["confirm"]}
    money = [f for label, f in figures.items() if label in ("EPF, A/c 1 (columns 7 and 9 together)", "Employer EPS contribution (file column 8, A/c 10)")]
    charges = [figures[k]["amount_paise"] for k in ("EDLI (A/c 21)", "Administrative charges (A/c 2)")]
    assert figures["Total to pay"]["amount_paise"] == 100 * sum(f["rupees"] for f in money) + sum(charges)


# ── the statement of tax collected ───────────────────────────────────────────

def test_the_dates_are_the_two_rules_own():
    old = [ce.tcs_statement_due_date(q, 2026) for q in ("Q1", "Q2", "Q3", "Q4")]
    assert old == [date(2025, 7, 15), date(2025, 10, 15), date(2026, 1, 15), date(2026, 5, 15)]
    assert [ce.tcs_statement_due_date(q, 2027) for q in ("Q1", "Q2", "Q3", "Q4")] == [
        date(2026, 7, 31), date(2026, 10, 31), date(2027, 1, 31), date(2027, 5, 31)]
    then = re.sub(r"\s+", " ", (SOURCES / "income-tax/income-tax-rules-1962-part-4.txt").read_text(encoding="utf-8"))
    at = then.index("31AA. (1) Every collector")
    for day in ("30th June 15th July of the financial year", "30th September 15th October of the financial year",
                "31st December 15th January of the financial year", "31st March 15th May of the financial year immediately following"):
        assert day in then[at:at + 2500], day
    now = re.sub(r"\s+", " ", (SOURCES / "income-tax/income-tax-rules-2026-pages-201-300.txt").read_text(encoding="utf-8"))
    assert "4 Section 394(1). 143" in now and "(4) The statements referred to in sub-rules (1) and (2) for the quarter" in now


def test_a_list_that_names_no_form_is_still_the_tds_statements():
    assert dates_in_force.tds_return("Q1", 2026) == date(2025, 7, 31)
    assert dates_in_force.tds_return("Q1", 2026, "TDS27EQ") == date(2025, 7, 15)


@pytest.mark.parametrize("kind,due", [("27EQ", "2025-07-15"), ("26Q", "2025-07-31")])
def test_a_saved_statement_carries_its_own_forms_date(kind, due):
    assert tw._tds_return_due_date("Q1", "2025-26", kind) == due


def test_the_pack_of_an_old_27eq_names_the_rule_that_dates_it():
    from domain.tds.statement_pack import statement_pack
    pack = str(statement_pack(financial_year="2025-26", quarter="Q1", routing_key="27EQ"))
    assert "Rule 31AA" in pack and "Rule 31A of" not in pack and "2025-07-15" in pack


def test_only_a_client_that_collects_has_it_on_the_calendar(monkeypatch):
    assert not [s for s in calendar._tds_obligations("2025-26") if s["obligation_type"] == "TDS27EQ"]
    rows = [s for s in calendar._tds_obligations("2025-26", collects_tax_from=date(2025, 4, 1)) if s["obligation_type"] == "TDS27EQ"]
    assert [(s["period_label"], str(s["due_date"])[:10]) for s in rows][0] == ("TCS 27EQ Q1 FY 2025-26", "2025-07-15") and len(rows) == 4
    db = FakeDB()
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    assert calendar.collects_tax_from(CLIENT, FIRM, "2026-27") is None
    db.seed("tds_returns", {"id": "r", "firm_id": FIRM, "client_id": CLIENT, "return_type": "27EQ", "financial_year": "2025-26"})
    assert calendar.collects_tax_from(CLIENT, FIRM, "2026-27") == date(2026, 4, 1), "last year's statement is why this year's is expected"
    assert calendar.collects_tax_from("another", FIRM, "2026-27") is None and calendar.collects_tax_from(CLIENT, FIRM, "2028-29") is None
