"""A statement's lines, a firm's statements and its reconciliations come back whole, and in an order that can be paged (POST-A-889).

The database answers at most a thousand rows to one request and does not say it stopped, and each of these lists was one request. A year's
statement of an active account would have shown its first thousand lines as if they were all of it. The robot CA met it first: its check that
the bank holds every line of its company read 1,000 of 1,006 to 29 November 2026 and took the last six for missing, every night.
"""
from __future__ import annotations

import pytest

import tests.e2e_harness as harness
from services.bank_reconciliation_service import bank_reconciliation_service
from services.banking_service import banking_service

FIRM, CLIENT, OTHER = "F1", "C1", "C2"
CAP = 1000


@pytest.fixture
def capped(monkeypatch):
    """The in-memory database, answering at most a thousand rows a request as the hosted one does."""
    asked = []
    query = type(harness.FakeDB().table("bank_transactions"))
    whole = query.execute

    def execute(self):
        answer = whole(self)
        if isinstance(answer.data, list):
            asked.append(len(answer.data))
            answer.data = answer.data[:CAP]
        return answer
    monkeypatch.setattr(query, "execute", execute)
    return asked


def _fill(db, table, rows):
    for row in rows:
        db.table(table).insert(row).execute()


def test_a_statement_of_more_than_a_thousand_lines_shows_every_one(capped):
    db = harness.FakeDB()
    # Every line on one of four days, as a busy account's are: the date alone cannot say which of a day's lines come first.
    lines = [{"id": f"t{i:05d}", "firm_id": FIRM, "client_id": CLIENT, "statement_id": "S1", "transaction_date": f"2026-11-{1 + i % 4:02d}",
              "description": f"line {i}", "debit_paise": 0, "credit_paise": 100 + i, "match_status": "posted" if i % 2 else "unmatched"} for i in range(2_345)]
    _fill(db, "bank_transactions", [*reversed(lines), {**lines[0], "id": "theirs", "client_id": OTHER, "statement_id": "S2"}])
    got = banking_service.list_transactions(db, FIRM, statement_id="S1")
    assert [t["id"] for t in got] == [t["id"] for t in sorted(lines, key=lambda t: (t["transaction_date"], t["id"]))]
    # The filters are still the statement's, on every page.
    assert len(banking_service.list_transactions(db, FIRM, client_id=CLIENT, match_status="posted")) == 1_172
    assert len(banking_service.list_transactions(db, FIRM, client_id=CLIENT, date_from="2026-11-02", date_to="2026-11-02")) == 586
    assert {t["credit_paise"] for t in banking_service.list_transactions(db, FIRM, client_id=CLIENT, min_amount_paise=2_440)} == {2_440, 2_441, 2_442, 2_443, 2_444}


def test_the_statements_and_the_reconciliations_come_back_whole_newest_first(capped, monkeypatch):
    db = harness.FakeDB()
    _fill(db, "bank_statements", [{"id": f"s{i:05d}", "firm_id": FIRM, "client_id": CLIENT, "bank_name": "HDFC", "statement_from": "2026-01-01",
                                "statement_to": "2026-01-31", "created_at": f"2026-{1 + i % 12:02d}-01T00:00:00+00:00"} for i in range(1_201)])
    got = banking_service.list_statements(db, FIRM, None)
    assert len({s["id"] for s in got}) == 1_201 and got[0]["created_at"].startswith("2026-12") and got[-1]["created_at"].startswith("2026-01")

    _fill(db, "bank_reconciliations", [{"id": f"r{i:05d}", "firm_id": FIRM, "client_id": CLIENT, "period_start": "2026-01-01", "period_end": f"2026-{1 + i % 12:02d}-28"} for i in range(1_201)])
    monkeypatch.setattr(bank_reconciliation_service, "_session_view", lambda row: row)      # a session's view needs a dozen more columns
    sessions = bank_reconciliation_service.list_sessions(db, FIRM, None, None)
    assert len({r["id"] for r in sessions}) == 1_201 and sessions[0]["period_end"] == "2026-12-28"
