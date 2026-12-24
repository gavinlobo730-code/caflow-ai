"""A bank line can be tied to the ledger entry that already moved the bank for it, and untied, and neither posts anything
(POST-A-660).

Found while building the robot CA (POST-A-648): a payroll run's salary payment is posted from the payroll screen (Dr Net
Salary Payable / Cr Bank), and when the bank statement brings the same money the line could only be posted again, a second
journal for one payment, or left out of the bank reconciliation, which takes posted lines only. These tests hold the rule
(`domain/banking/tie.py`) and the service (`services/bank_tie_service.py`) over an in-memory database:
  * a tie writes no journal and marks the line posted against the entry that is there;
  * each refusal: a line already in the books, an entry that is not live, one that moves another amount or the other way or
    not this bank at all, one dated more than a week after the line or longer before it than a payment takes to clear, one that is
    already another line's, one of another client;
  * the list of candidates is exactly the entries a tie would accept, and it is read in the same requests whatever the window
    holds;
  * undoing a tied line unties it and reverses nothing, while undoing a line the bank posted still reverses its own journal.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain.banking import tie as rule
from services import bank_tie_service as svc
from services.bank_posting_service import bank_posting_service as posting
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "firm-1", "client-1", "client-2"
ACTOR = {"id": "user-1", "auth_user_id": "auth-1"}


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: None, raising=False)
    import services.bank_posting_service as bps
    monkeypatch.setattr(bps.timeline_service, "log", lambda *a, **k: None)


def _db() -> FakeDB:
    db = FakeDB()
    db.seed("bank_accounts", {"id": "ba-1", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": "acc-bank",
                              "currency": "INR", "bank_name": "Demo Bank"})
    db.seed("bank_statements", {"id": "st-1", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": "ba-1"})
    db.seed("bank_transactions", {"id": "t1", "firm_id": FIRM, "client_id": CLIENT, "statement_id": "st-1",
                                  "transaction_date": "2025-11-01", "description": "SALARY NOV", "debit_paise": 4_10_000_00,
                                  "credit_paise": 0, "match_status": "unmatched", "posted_journal_id": None,
                                  "matched_entity_type": None, "matched_entity_id": None})
    return db


def _entry(db, eid="je-sal", *, day="2025-11-01", bank_credit=4_10_000_00, client=CLIENT, **state):
    """A salary payment as payroll posts it: Dr Net Salary Payable, Cr the bank's ledger."""
    db.seed("journal_entries", {"id": eid, "firm_id": FIRM, "client_id": client, "entry_date": day,
                                "reference_no": "PAY-2025-10-DISB", "narration": "Salaries paid", "source_type": "payroll_disbursement",
                                "source_id": "run-1", "deleted_at": None, "is_posted": True, "is_reversed": False,
                                "reversal_of": None, **state})
    db.seed("journal_lines", {"id": f"{eid}-1", "journal_entry_id": eid, "account_id": "acc-salary-payable",
                              "debit_paise": bank_credit, "credit_paise": 0})
    db.seed("journal_lines", {"id": f"{eid}-2", "journal_entry_id": eid, "account_id": "acc-bank",
                              "debit_paise": 0, "credit_paise": bank_credit})


def test_a_tie_posts_nothing_and_marks_the_line_in_the_books_against_the_entry():
    db = _db()
    _entry(db)
    before = len(db.rows("journal_entries")), len(db.rows("journal_lines"))
    out = svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert out == {"id": "t1", "match_status": "posted", "posted_journal_id": "je-sal", "tied": True}
    assert (len(db.rows("journal_entries")), len(db.rows("journal_lines"))) == before, "a tie wrote to the ledger"
    line = db.rows("bank_transactions")[0]
    assert line["match_status"] == "posted" and line["posted_journal_id"] == "je-sal"
    assert line["matched_entity_type"] == "journal_entry" and line["posted_by"] == "user-1"


@pytest.mark.parametrize("change, words", [
    (dict(bank_credit=4_00_000_00), "not the same money"),
    (dict(day="2025-11-20"), "more than the 7 days"),
    (dict(is_reversed=True), "was reversed"),
    (dict(is_posted=False), "still a draft"),
    (dict(deleted_at="2025-11-02T00:00:00Z"), "was deleted"),
])
def test_an_entry_that_is_not_this_money_is_refused_in_its_own_words(change, words):
    db = _db()
    _entry(db, **change)
    with pytest.raises(HTTPException) as e:
        svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert words in e.value.detail
    assert db.rows("bank_transactions")[0]["match_status"] == "unmatched"


def test_money_in_the_wrong_direction_is_not_this_line():
    db = _db()
    _entry(db, bank_credit=0)
    db.seed("journal_lines", {"id": "x", "journal_entry_id": "je-sal", "account_id": "acc-bank", "debit_paise": 4_10_000_00,
                              "credit_paise": 0})
    with pytest.raises(HTTPException) as e:
        svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert "in, and the bank line is ₹4,10,000.00 out" in e.value.detail


def test_an_entry_of_another_client_is_not_found_and_one_already_tied_is_refused():
    db = _db()
    _entry(db, client=OTHER)
    with pytest.raises(HTTPException) as e:
        svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert e.value.status_code == 404
    db = _db()
    _entry(db)
    db.seed("bank_transactions", {"id": "t0", "firm_id": FIRM, "client_id": CLIENT, "statement_id": "st-1",
                                  "transaction_date": "2025-11-01", "description": "SALARY", "debit_paise": 4_10_000_00,
                                  "credit_paise": 0, "match_status": "posted", "posted_journal_id": "je-sal"})
    with pytest.raises(HTTPException) as e:
        svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert e.value.status_code == 409 and "another bank line" in e.value.detail


def test_a_line_already_in_the_books_is_not_tied_again():
    db = _db()
    _entry(db)
    svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    with pytest.raises(HTTPException) as e:
        svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    assert e.value.status_code == 409 and "already in the books" in e.value.detail


def test_the_candidates_are_exactly_what_a_tie_would_accept():
    db = _db()
    _entry(db, "je-sal")
    _entry(db, "je-other-amount", bank_credit=1_00_000_00)
    _entry(db, "je-too-far", day="2025-04-01")
    _entry(db, "je-recorded-much-later", day="2025-11-20")
    _entry(db, "je-reversed", is_reversed=True)
    db.seed("journal_entries", {"id": "je-bank-own", "firm_id": FIRM, "client_id": CLIENT, "entry_date": "2025-11-01",
                                "source_type": "bank_transaction", "is_posted": True, "is_reversed": False,
                                "reversal_of": None, "deleted_at": None})
    out = svc.candidates(db, FIRM, "t1")
    assert [e["journal_entry_id"] for e in out["entries"]] == ["je-sal"]
    assert out["amount_paise"] == 4_10_000_00 and out["direction"] == "out" and out["has_more"] is False


def test_the_candidates_are_three_reads_whatever_the_window_holds(monkeypatch):
    db = _db()
    for n in range(30):
        _entry(db, f"je-{n:02d}")
    calls = []
    real = db.table
    monkeypatch.setattr(db, "table", lambda name: calls.append(name) or real(name))
    svc.candidates(db, FIRM, "t1")
    assert calls.count("journal_lines") == 1 and calls.count("journal_entries") == 1


def test_undoing_a_tied_line_unties_it_and_reverses_nothing():
    db = _db()
    _entry(db)
    svc.tie(db, FIRM, "t1", "je-sal", ACTOR)
    entries_before = len(db.rows("journal_entries"))
    out = posting.undo(db, FIRM, "t1", actor_id="user-1", actor_auth_id="auth-1")
    assert out["reversal_journal_id"] is None and out["untied_from"] == "je-sal"
    assert len(db.rows("journal_entries")) == entries_before, "undo reversed an entry the line did not write"
    line = db.rows("bank_transactions")[0]
    assert line["match_status"] == "unmatched" and line["posted_journal_id"] is None


def test_a_tie_is_told_apart_from_the_lines_own_posting():
    txn = {"id": "t1", "matched_entity_type": "journal_entry"}
    assert svc.is_a_tie(txn, {"source_type": "payroll_disbursement", "source_id": "run-1"})
    assert not svc.is_a_tie(txn, {"source_type": "bank_transaction", "source_id": "t1"})
    assert not svc.is_a_tie({"id": "t1", "matched_entity_type": "sales_invoice"}, {"source_type": "receipt"})


def test_the_rule_reads_a_line_and_an_entry_the_same_way_round():
    assert rule.line_movement_paise({"credit_paise": 500, "debit_paise": 0}) == 500
    assert rule.line_movement_paise({"credit_paise": 0, "debit_paise": 500}) == -500
    assert rule.entry_movement_paise([{"debit_paise": 500, "credit_paise": 0}]) == 500
    assert rule.refusal(line_status="unmatched", entry_state=rule.ENTRY_LIVE, line_paise=-500, entry_paise=-500,
                        line_day=date(2025, 11, 1), entry_day=date(2025, 11, 8), tied_elsewhere=False) is None


def test_each_read_of_an_entry_asks_the_columns_its_state_is_judged_on():
    """The entry reads are spelled out so the column check can read them; they must still carry every column the entry's
    state is judged on (`remittance_match.entry_state`)."""
    import ast
    from pathlib import Path
    from domain.payroll import remittance_match
    tree = ast.parse((Path(svc.__file__)).read_text(encoding="utf-8"))
    selects = [n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "select"
               and n.args and isinstance(n.args[0], ast.Constant) and "entry_date" in n.args[0].value]
    assert len(selects) == 2
    for cols in selects:
        assert set(remittance_match.ENTRY_STATE_COLUMNS) <= {c.strip() for c in cols.split(",")}
