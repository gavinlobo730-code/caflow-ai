"""A statement is held to the ledger on every day between a receipt and its undoing (POST-A-975, migration 1016).

Run over a real Postgres on the bench of migration 955, whose `_owed` asks three ways on a day and has them agree: the control account's balance for the party, the opening
position of the day after, and the closing balance of the statement the service prints. Until this migration a receipt undone on 20 May was missing from all of them but the
ledger on every day before it.
"""
from __future__ import annotations

import os
import shutil
from datetime import date

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import (
    ACTOR, CUSTOMER, INVOICE, INVOICE_2, _apply, _owed, _pay, _receive, live)  # noqa: F401  (live is the bench)

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

ITS_CLIENTS = {book.FIRM: [book.CLIENT]}
DAYS = ("2026-03-31", "2026-04-10", "2026-04-30", "2026-05-08", "2026-05-09", "2026-05-19", "2026-05-20")


def _statement(live, kind, start, end):  # noqa: F811
    from services.customer_statement_service import customer_statement_service
    from services.vendor_statement_service import vendor_statement_service
    if kind == "payment":
        return vendor_statement_service.generate(live.fresh().twin, book.FIRM, book.CLIENT, book.VENDOR, start, end)
    return customer_statement_service.generate(live.fresh().twin, book.FIRM, book.CLIENT, CUSTOMER, start, end)


def _one(live, kind):  # noqa: F811
    """A foreign receipt of 10 April or payment of 20 March, carried at a rate that is not its documents'."""
    return (_pay(live) if kind == "payment" else _receive(live, rate="85"))["id"]


@pytest.mark.parametrize("kind", ["receipt", "payment"])
def test_one_that_was_undone_is_on_the_books_until_the_day_it_was(live, kind):  # noqa: F811
    before = {day: _owed(live, kind, day) for day in DAYS}
    row_id = _one(live, kind)
    settled = {day: _owed(live, kind, day) for day in DAYS}
    getattr(live.reversal, f"reverse_{kind}")(live.fresh().twin, book.FIRM, row_id, "2026-05-20", created_by=book.USER)
    after = {day: _owed(live, kind, day) for day in DAYS}
    assert {d: after[d] for d in DAYS if d < "2026-05-20"} == {d: settled[d] for d in DAYS if d < "2026-05-20"} != {d: before[d] for d in DAYS if d < "2026-05-20"}
    assert {d: after[d] for d in DAYS if d >= "2026-05-20"} == {d: before[d] for d in DAYS if d >= "2026-05-20"}


def test_and_so_is_the_exchange_difference_of_the_bill_an_advance_was_put_against(live):  # noqa: F811
    row_id = _one(live, "payment")
    _apply(live, "payment", row_id, [(book.B_USD, 700_00)], "2026-05-02")
    stood = {day: _owed(live, "payment", day) for day in ("2026-04-30", "2026-05-02", "2026-05-19")}
    live.reversal.reverse_payment(live.fresh().twin, book.FIRM, row_id, "2026-05-20", created_by=book.USER)
    assert {d: _owed(live, "payment", d) for d in stood} == stood and _owed(live, "payment", "2026-05-20") == 80_000_00


@pytest.mark.parametrize("taken_back", [date(2026, 5, 9), date(2026, 6, 30)])
def test_and_so_is_that_of_a_part_taken_back_before_the_receipt_was_undone_or_on_a_later_day_than_its(live, monkeypatch, taken_back):  # noqa: F811
    """One entry recognised the exchange difference of two parts. One part was taken back, and the entry is undone for both with the receipt."""
    from services import party_refund_service as refunds
    row_id = _one(live, "receipt")
    _apply(live, "receipt", row_id, [(INVOICE, 500_00), (INVOICE_2, 400_00)], "2026-05-02")
    held = refunds.held(live.fresh().twin, book.FIRM, book.CLIENT, "customer", CUSTOMER)
    first = next(a for a in held["applications"] if a["document_id"] == INVOICE)
    monkeypatch.setattr(refunds, "ist_today", lambda: taken_back)
    refunds.take_back(live.fresh().twin, book.FIRM, "receipt", first["allocation_id"], ACTOR)
    stood = {day: _owed(live, "receipt", day) for day in ("2026-04-30", "2026-05-02", "2026-05-09", "2026-05-19")}
    live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, row_id, "2026-05-20", created_by=book.USER)
    assert {d: _owed(live, "receipt", d) for d in stood} == stood
    _owed(live, "receipt", "2026-05-20")                                   # the three agree here, whatever is still to be undone
    assert _owed(live, "receipt", "2026-06-30") == 82_000_00 + 41_000_00


def test_the_statement_says_the_bank_returned_the_cheque_and_the_next_one_opens_where_it_closed(live):  # noqa: F811
    row_id = _receive(live)["id"]
    live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, row_id, "2026-05-05", created_by=book.USER, cheque_returned={"narration": "Returned", "reason": "Funds insufficient"})
    april, may = _statement(live, "receipt", "2026-04-01", "2026-04-30"), _statement(live, "receipt", "2026-05-01", "2026-05-31")
    assert april["closing_balance_paise"] == may["opening_balance_paise"] == 82_000_00 + 41_000_00 - 80_000_00
    assert (april["totals"]["received_paise"], may["totals"]["received_paise"]) == (80_000_00, -80_000_00)
    [line] = may["transactions"]
    assert (line["date"], line["type"], line["debit_paise"], line["credit_paise"]) == ("2026-05-05", "receipt_undone", 80_000_00, 0)
    assert line["particulars"] == f"Receipt {line['reference']}, undone: the bank returned the cheque"
    assert {r["currency"]: r["outstanding_foreign_minor"] for r in may["outstanding_by_currency"] if r["currency"] == "USD"} == {"USD": 1_500_00}


@pytest.mark.parametrize("kind,ref,table,document", [("receipt", "EXP-1", "client_sales_invoices", INVOICE), ("payment", "USD-1", "purchase_bills", book.B_USD)],
                         ids=["an invoice", "a bill"])      # the ids of the documents are made afresh in each worker, and a test is known by one name in all of them
def test_a_cancelled_document_is_on_the_books_until_the_day_it_was_cancelled(live, kind, ref, table, document):  # noqa: F811
    from services.phase2_journal_service import phase2_journal_service
    stood = {day: _owed(live, kind, day) for day in DAYS}
    entry = book._scalar(live.dsn, f"SELECT id FROM journal_entries WHERE reference_no = '{ref}'")
    book._run(live.dsn, f"UPDATE {table} SET journal_entry_id = '{entry}' WHERE id = '{document}'")
    phase2_journal_service.reverse_entry(live.fresh().twin, book.FIRM, entry, "2026-05-09", narration="Cancelled", created_by=book.USER)
    assert book._run(live.dsn, f"UPDATE {table} SET status = 'cancelled' WHERE id = '{document}'").returncode == 0
    after = {day: _owed(live, kind, day) for day in DAYS}
    assert {d: after[d] for d in DAYS if d < "2026-05-09"} == {d: stood[d] for d in DAYS if d < "2026-05-09"}
    worth = 82_000_00 if kind == "receipt" else 80_000_00
    assert {d: stood[d] - after[d] for d in DAYS if d >= "2026-05-09"} == {d: worth for d in DAYS if d >= "2026-05-09"}
    [line] = [t for t in _statement(live, kind, "2026-05-01", "2026-05-31")["transactions"]]
    assert line["type"] in ("invoice_undone", "bill_undone") and line["particulars"].endswith(", cancelled") and line["date"] == "2026-05-09"


def test_a_signed_in_session_does_not_run_the_function_that_reads_a_reversal(live):  # noqa: F811
    for role in ("anon", "authenticated"):
        assert book._scalar(live.dsn, f"SELECT has_function_privilege('{role}', 'public.entry_undone_on(uuid)', 'EXECUTE')") == "f"
