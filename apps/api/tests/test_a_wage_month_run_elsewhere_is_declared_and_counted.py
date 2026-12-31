"""POST-B-165: a wage month run on paper or with another provider, or one with no employees, is declared by the CA and counted in EPFO's order.

EPFO's FAQs of 08-10-2025: question 25 (months are filed one after another, "without skipping any month") and question 21 (a month with no
employees has no return; its administrative charge goes through "Direct Challan Entry"). Migration 861 holds the declaration.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.payroll as pr
from models import payroll_requests
from services.payroll import attendance_sheet
from tests import seams
from domain.payroll import ecr_sequence as seq
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "FIRM-165"
CALLER = {"firm_id": FIRM, "id": "u-1", "auth_user_id": "auth-1", "email": "ca@f.test", "role": "Partner"}


def _declared(month, kind=seq.RUN_ELSEWHERE, status=seq.APPROVED):
    return seq.RecordedFiling(wage_month=month, return_type=seq.REGULAR, status=status, declared=kind)


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_declared_month_that_is_filed_clears_and_one_that_is_not_blocks():
    done = seq.sequence_for("2026-06", finalised_months=["2026-06"], filings=[_declared("2026-05")])
    assert done.blocking == () and done.outstanding == ("2026-06",) and done.months_known_from == "2026-05"
    waiting = seq.sequence_for("2026-06", finalised_months=["2026-06"], filings=[_declared("2026-05", status=seq.PENDING)])
    assert waiting.blocking == ("2026-05",)


@pytest.mark.parametrize("status, blocking", [(seq.APPROVED, ()), (seq.PENDING, ("2026-05",))])
def test_a_month_with_no_employees_counts_until_its_charge_is_paid(status, blocking):
    s = seq.sequence_for("2026-06", finalised_months=["2026-06"], filings=[_declared("2026-05", seq.NO_EMPLOYEES, status)])
    assert s.blocking == blocking


def test_a_gap_between_two_known_months_is_named_even_over_a_year_end():
    known = dict(finalised_months=["2026-11", "2027-02"], filings=[_declared("2026-12")])
    assert seq.unknown_between(**known) == ("2027-01",)
    note = seq.sequence_for("2027-02", **known).note
    assert "Nothing is recorded for 2027-01" in note and "declare that" in note
    assert "2027-01" in seq.outstanding_note(("2026-11",), "2026-11", None, ("2027-01",))
    assert seq.unknown_between(finalised_months=["2026-11"], filings=[]) == ()


def test_a_declared_month_is_never_described_as_a_return_filed_here():
    row = {"wage_month": "2026-05", "return_type": "regular", "status": "approved", "declared_kind": seq.RUN_ELSEWHERE}
    assert seq.describe(row) == "2026-05 declared: run on paper or with another provider, return filed and approved"
    assert seq.describe({**row, "declared_kind": None}) == "2026-05 regular (approved)"
    assert seq.describe({**row, "declared_kind": seq.NO_EMPLOYEES, "status": "pending"}).endswith("no employees that month, administrative charge not paid yet")


def test_a_declaration_covers_no_member_of_a_run_made_here():
    decision = seq.decide_returns("2026-05", members=[seq.FiledMember("1", 15000, 1800, 1250)], filings=[_declared("2026-05")])
    assert decision.required_returns == (seq.REGULAR,) and "withdraw the declaration" in decision.reason


# ── the server ───────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [pr])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": "CLI", "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    d.seed("payroll_runs", {"id": "R8", "firm_id": FIRM, "client_id": "CLI", "month": "2026-08", "status": "finalized"})
    return d


def _declare(**over):
    body = dict(wage_month="2026-07", kind="run_elsewhere", done=True, done_on="2026-08-12", return_file_id="25010", trrn=" ")
    body.update(over)
    return pr.declare_ecr_month("CLI", payroll_requests.DeclaredMonthIn(**body), CALLER)["data"]


def _order():
    return pr.client_ecr_sequence(client_id="CLI", current_user=CALLER)["data"]


def test_the_declaration_is_stored_with_no_run_and_no_members_and_the_order_counts_it(db):
    assert _order()["months_known_from"] == "2026-08"
    out = _declare()
    row = db.rows("epfo_ecr_filings")[0]
    assert (row["declared_kind"], row["status"], row["submitted_on"], row["members"], row.get("run_id"), row["trrn"]) == (
        "run_elsewhere", "approved", "2026-08-12", [], None, None)
    assert out["recorded"] and out["description"].startswith("2026-07 declared: ")
    order = _order()
    assert order["months_known_from"] == "2026-07" and order["outstanding"] == ["2026-08"] and order["unknown_between"] == []
    assert [f["description"] for f in order["filings"]] == [out["description"]]
    assert {k["value"] for k in order["declared_kinds"]} == {"run_elsewhere", "no_employees"}


def test_a_pending_month_becomes_done_by_declaring_it_again(db):
    _declare(done=False, done_on=None)
    assert _order()["outstanding"] == ["2026-07", "2026-08"]
    assert db.rows("epfo_ecr_filings")[0]["submitted_on"] is None
    _declare()
    assert len(db.rows("epfo_ecr_filings")) == 1 and _order()["outstanding"] == ["2026-08"]


def test_the_file_id_belongs_to_a_return_and_a_month_with_no_employees_has_none(db):
    _declare(kind="no_employees", trrn="250113000000438")
    row = db.rows("epfo_ecr_filings")[0]
    assert (row["return_file_id"], row["trrn"]) == (None, "250113000000438")


@pytest.mark.parametrize("over, says", [
    ({"wage_month": "2026-08"}, "was run and finalised here"), ({"wage_month": "2099-01", "done_on": None, "done": False}, "has not begun"),
    ({"done_on": None}, "date the portal shows"), ({"kind": "holiday"}, "run elsewhere or had no employees")])
def test_what_cannot_be_declared_is_refused_in_words(db, over, says):
    with pytest.raises(HTTPException) as refused:
        _declare(**over)
    assert refused.value.status_code == 422 and says in refused.value.detail
    assert db.rows("epfo_ecr_filings") == []


def test_a_month_that_is_not_one_is_refused_before_anything_is_read(db):
    """The request itself is refused, so nothing after it meets a month it cannot read (POST-A-958)."""
    with pytest.raises(ValueError, match="written YYYY-MM"):
        _declare(wage_month="July")
    assert db.rows("epfo_ecr_filings") == []


def test_a_day_that_has_not_come_is_refused():
    with pytest.raises(ValidationError):
        payroll_requests.DeclaredMonthIn(wage_month="2026-07", kind="run_elsewhere", done=True, done_on="2099-01-01")


def test_withdrawing_it_takes_it_out_of_the_order(db):
    _declare()
    filing_id = db.rows("epfo_ecr_filings")[0]["id"]
    assert pr.retract_ecr_filing(filing_id, CALLER)["success"]
    assert _order()["months_known_from"] == "2026-08" and _order()["filings"] == []


def test_a_return_prepared_here_is_not_recorded_over_a_declaration(db):
    from services import epfo_ecr_filing_service as svc
    _declare(wage_month="2026-06")
    with pytest.raises(svc.ECRFilingError, match="Withdraw that declaration"):
        svc.record_filing(attendance_sheet._db(), firm_id=FIRM, client_id="CLI", wage_month="2026-06", return_type="regular", status="approved",
                          submitted_on="2026-07-10", approved_on="2026-07-11", members=[], run_id="R6", recorded_by=None)


def test_another_clients_order_is_not_reached(db, monkeypatch):
    def refuse(_user, client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    seams.put(monkeypatch, "payroll", "assert_client_access", refuse)
    with pytest.raises(HTTPException) as refused:
        _declare()
    assert refused.value.status_code == 404 and db.rows("epfo_ecr_filings") == []
