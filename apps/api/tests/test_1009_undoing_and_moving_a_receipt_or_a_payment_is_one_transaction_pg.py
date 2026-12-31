"""Undoing a receipt or a payment, and moving a rupee one to other documents, is one transaction each (POST-A-971, migration 1009).

Run over a real Postgres, on the bench of migrations 955, 1006 and 1007: the services read a copy of the real rows and the two functions run in the database, so what is asked here is
what the tables, the ledger and the statements say afterwards.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import (
    ACTOR, AR_ACC, CUSTOMER, INVOICE, INVOICE_2, Refused, _apply, _owed, _pay, _receive, live)  # noqa: F401  (live is the bench)

ITS_CLIENTS = {book.FIRM: [book.CLIENT]}
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("1009_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("1009_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

RUPEE_1, RUPEE_2, DRAFT, OTHERS = (str(uuid.uuid4()) for _ in range(4))
#: kind -> the document's table, its allocations, what names the document there, what names the receipt or payment, two documents of 1,000.00 and 500.00 in rupees
SHAPES = {"receipt": ("client_sales_invoices", "receipt_allocations", "sales_invoice_id", "receipt_id", (RUPEE_1, RUPEE_2)),
          "payment": ("purchase_bills", "purchase_payment_allocations", "purchase_bill_id", "purchase_payment_id", (book.B_INR, book.B_INR_2))}
TABLE = {"receipt": "receipts", "payment": "purchase_payments"}


@pytest.fixture
def rupees(live):  # noqa: F811
    """The same bench with two rupee invoices (1,000.00 and 500.00), a draft, and one of another customer; and the two rupee bills back on the books."""
    other = str(uuid.uuid4())
    done = book._run(live.dsn, f"""
      INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{other}','{book.FIRM}','{book.CLIENT}','Another Buyer');
      INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, status) VALUES
        ('{RUPEE_1}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','RS-1','2026-04-05',100000,'issued'),
        ('{RUPEE_2}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','RS-2','2026-04-05',50000,'issued'),
        ('{DRAFT}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','RS-3','2026-04-05',50000,'draft'),
        ('{OTHERS}','{book.FIRM}','{book.CLIENT}','{other}','RS-4','2026-04-05',50000,'issued');
      UPDATE purchase_bills SET deleted_at = NULL WHERE vendor_id = '{book.VENDOR}';""")
    assert done.returncode == 0, done.stderr
    return live


def _row(live, table, row_id):  # noqa: F811
    return book._json(live.dsn, f"SELECT row_to_json(t)::text FROM public.{table} t WHERE id = '{row_id}'")


def _record(live, kind, amount, to, *, on="2026-05-05", single=None):  # noqa: F811
    """A rupee receipt or payment, put against {document: paise} when it was recorded."""
    from services import purchase_payment_service, receipt_service
    documents = [{"allocated_paise": paise, ("sales_invoice_id" if kind == "receipt" else "purchase_bill_id"): d} for d, paise in to.items()]
    if kind == "receipt":
        return receipt_service.create_receipt_core(book.FIRM, {"client_id": book.CLIENT, "customer_id": CUSTOMER, "receipt_date": on, "amount_paise": amount, "payment_mode": "bank",
                                                               "allocations": documents}, ACTOR, live.fresh().twin)["id"]
    of = {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": on, "amount_paise": amount}
    if single:
        return purchase_payment_service.create_single_bill_payment(book.FIRM, book.CLIENT, of | {"purchase_bill_id": single}, ACTOR, live.fresh().twin, _row(live, "vendors", book.VENDOR))[0]["id"]
    return purchase_payment_service.create_payment_core(book.FIRM, of | {"allocations": documents}, ACTOR, live.fresh().twin)["id"]


def _move(live, kind, row_id, to):  # noqa: F811
    from services import purchase_payment_service, receipt_service
    core = (receipt_service if kind == "receipt" else purchase_payment_service).update_allocations_core
    return core(book.FIRM, row_id, [{SHAPES[kind][2]: d, "allocated_paise": paise} for d, paise in to.items()], ACTOR, live.fresh().twin)


def _reverse(live, kind, row_id, on="2026-05-20", **more):  # noqa: F811
    return getattr(live.reversal, f"reverse_{kind}")(live.fresh().twin, book.FIRM, row_id, on, created_by=book.USER, **more)


def _paid(live, kind, *documents):  # noqa: F811
    return [(r["paid_paise"], r["status"]) for r in (_row(live, SHAPES[kind][0], d) for d in documents)]


def _allocations(live, kind, row_id):  # noqa: F811
    _table, allocations, document, parent, _two = SHAPES[kind]
    return book._json(live.dsn, f"SELECT COALESCE(json_agg(json_build_object('id', id, 'of', {document}, 'paise', allocated_paise, 'made', created_at, 'voided', is_voided) "
                                f"ORDER BY created_at, id), '[]')::text FROM {allocations} WHERE {parent} = '{row_id}'")


def _ledger(live, account):  # noqa: F811
    return int(book._scalar(live.dsn, f"SELECT COALESCE(sum(debit_paise - credit_paise), 0) FROM journal_lines WHERE account_id = '{account}'"))


def _everything(live):  # noqa: F811
    """What any of the two could write, as one text: the same before and after is nothing written."""
    tables = ("receipts", "purchase_payments", "client_sales_invoices", "purchase_bills", "receipt_allocations", "purchase_payment_allocations", "journal_entries", "journal_lines", "fx_adjustments")
    return book._scalar(live.dsn, "SELECT md5(" + " || ".join(f"(SELECT COALESCE(string_agg(t::text, '|' ORDER BY t.id), '') FROM public.{t} t)" for t in tables) + ")")


# ── undone, in each shape ───────────────────────────────────────────────────

@pytest.mark.parametrize("kind", list(SHAPES))
def test_a_rupee_one_across_two_documents_is_undone_whole(rupees, kind):
    one, two = SHAPES[kind][4]
    control = AR_ACC if kind == "receipt" else book.AP_ACC
    before = _ledger(rupees, control), _ledger(rupees, book.BANK_ACC)
    row_id = _record(rupees, kind, 130000, {one: 100000, two: 30000})
    assert _paid(rupees, kind, one, two) == [(100000, "paid"), (30000, "partially_paid")] and _ledger(rupees, control) != before[0]
    out = _reverse(rupees, kind, row_id)
    owed = "issued" if kind == "receipt" else "received"
    assert _paid(rupees, kind, one, two) == [(0, owed), (0, owed)] and (_ledger(rupees, control), _ledger(rupees, book.BANK_ACC)) == before
    row = _row(rupees, TABLE[kind], row_id)
    assert row["is_reversed"] is True and (row["cheque_returned_on"], row["cheque_return_reason"]) == (None, None)
    assert [(a["paise"], a["voided"]) for a in _allocations(rupees, kind, row_id)] == [(100000, True), (30000, True)] or {
        (a["paise"], a["voided"]) for a in _allocations(rupees, kind, row_id)} == {(100000, True), (30000, True)}
    assert out["reversed"] is True and (out["journal_reversed"], out["reversal_journal_id"]) == (row["journal_entry_id"], _row(rupees, "journal_entries", out["reversal_journal_id"])["id"])
    undoing = _row(rupees, "journal_entries", out["reversal_journal_id"])
    assert (undoing["entry_date"], undoing["reversal_of"], undoing["source_id"]) == ("2026-05-20", row["journal_entry_id"], row_id)
    assert _row(rupees, "journal_entries", row["journal_entry_id"])["is_reversed"] is True
    # A second time is refused, and writes nothing.
    then = _everything(rupees)
    with pytest.raises(HTTPException) as e:
        _reverse(rupees, kind, row_id)
    assert e.value.status_code == 422 and "already been reversed" in e.value.detail and _everything(rupees) == then


def test_a_payment_that_names_its_bill_gives_that_bill_back_what_it_settled(rupees):
    row_id = _record(rupees, "payment", 40000, {}, single=book.B_INR)
    assert _paid(rupees, "payment", book.B_INR) == [(40000, "partially_paid")] and _allocations(rupees, "payment", row_id) == []
    out = _reverse(rupees, "payment", row_id)
    assert (out["bill_adjusted"], out["bills_adjusted"]) == (book.B_INR, [book.B_INR]) and _paid(rupees, "payment", book.B_INR) == [(0, "received")]


def test_a_foreign_payment_that_names_its_bill_gives_back_the_booked_rupees_and_the_dollars(live):  # noqa: F811
    """The bill is booked at 80 and was paid at 84: what it was relieved of is 80 a dollar, and the 4 is an exchange loss that is undone with it."""
    from services import purchase_payment_service as service
    paid = service.create_foreign_bill_payment(book.FIRM, book.CLIENT, {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": "2026-05-05", "currency": "USD",
                                                                        "amount_paise": 400_00, "exchange_rate": "84", "purchase_bill_id": book.B_USD}, ACTOR, live.fresh().twin)
    bill = _row(live, "purchase_bills", book.B_USD)
    assert (bill["paid_paise"], bill["paid_txn"], bill["status"]) == (32_000_00, 400_00, "partially_paid") and _ledger(live, book.FX_ACC) == 1_600_00
    _reverse(live, "payment", paid["id"])
    bill = _row(live, "purchase_bills", book.B_USD)
    assert (bill["paid_paise"], bill["paid_txn"], bill["status"]) == (0, 0, "received") and _ledger(live, book.FX_ACC) == 0
    rows = book._json(live.dsn, "SELECT json_agg(json_build_object('of', document_type, 'paise', base_delta_paise, 'entry', journal_entry_id) ORDER BY document_type)::text FROM fx_adjustments")
    assert [(r["of"], r["paise"]) for r in rows] == [("purchase_payment", -1_600_00), ("purchase_payment_reversal", 1_600_00)] and len({r["entry"] for r in rows}) == 2


@pytest.mark.parametrize("kind", list(SHAPES))
def test_a_foreign_one_applied_later_is_undone_with_its_exchange_differences_and_the_report_says_so(live, kind):  # noqa: F811
    """The exchange report reads its own rows and not the ledger: until this it kept the gain of a receipt that had been undone."""
    paid, to = (_pay(live)["id"], book.B_USD) if kind == "payment" else (_receive(live, rate="85")["id"], INVOICE)
    was = _owed(live, kind, "2026-05-31")
    _apply(live, kind, paid, [(to, 700_00)], "2026-05-02")
    assert _ledger(live, book.FX_ACC) != 0
    reversal = _reverse(live, kind, paid)
    assert _ledger(live, book.FX_ACC) == 0 and book._scalar(live.dsn, "SELECT count(*) || ':' || sum(base_delta_paise) FROM fx_adjustments") == "2:0"
    document = _row(live, SHAPES[kind][0], to)
    assert (document["paid_paise"], document["paid_txn"]) == (0, 0) and reversal["reversal_journal_id"]
    # From then the party stands as if it had never been paid.
    assert _owed(live, kind, "2026-05-31") == was + (84_000_00 if kind == "payment" else 85_000_00)


def test_after_one_of_two_applications_was_taken_back_the_report_and_the_ledger_both_come_to_nil(live):  # noqa: F811
    from services import party_refund_service as refunds
    got = _receive(live, rate="85")["id"]
    _apply(live, "receipt", got, [(INVOICE, 500_00), (INVOICE_2, 400_00)], "2026-05-02")
    held = refunds.held(live.fresh().twin, book.FIRM, book.CLIENT, "customer", CUSTOMER)
    first = next(a for a in held["applications"] if a["document_id"] == INVOICE)
    refunds.take_back(live.fresh().twin, book.FIRM, "receipt", first["allocation_id"], ACTOR)
    _reverse(live, "receipt", got)
    assert _ledger(live, book.FX_ACC) == 0
    assert int(book._scalar(live.dsn, "SELECT sum(base_delta_paise) FROM fx_adjustments")) == 0
    assert book._scalar(live.dsn, "SELECT count(*) FROM journal_entries e WHERE NOT e.is_reversed AND e.reversal_of IS NULL AND e.source_type = 'receipt'") == "0"


def test_a_cheque_the_bank_returned_says_so_in_the_same_write(rupees):
    row_id = _record(rupees, "receipt", 100000, {RUPEE_1: 100000})
    _reverse(rupees, "receipt", row_id, on="2026-05-09", cheque_returned={"narration": "Cheque 001 returned", "reason": "Funds insufficient"})
    row = _row(rupees, "receipts", row_id)
    assert (row["is_reversed"], row["cheque_returned_on"], row["cheque_return_reason"]) == (True, "2026-05-09", "Funds insufficient")
    assert book._scalar(rupees.dsn, f"SELECT narration FROM journal_entries WHERE reversal_of = '{row['journal_entry_id']}'") == "Cheque 001 returned"


# ── all of it or none ───────────────────────────────────────────────────────

def _undoing(live, kind, row_id, on="2026-05-20"):  # noqa: F811
    """What the service asks the function for, without asking it."""
    asked = {}
    real, live.call = live.call, lambda fn, params: asked.update(fn=fn, params=params) or {}
    try:
        _reverse(live, kind, row_id, on)
    finally:
        live.call = real
    return asked["params"]


@pytest.mark.parametrize("dies_at", ["client_sales_invoices", "receipt_allocations", "journal_lines", "receipts"])
def test_a_failure_at_any_step_leaves_the_books_as_they_were(rupees, dies_at):
    """The point of it: a write that fails, wherever it is, takes the ones before it with it."""
    row_id = _record(rupees, "receipt", 130000, {RUPEE_1: 100000, RUPEE_2: 30000})
    before = _everything(rupees)
    book._run(rupees.dsn, f"""CREATE FUNCTION public.dies() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'the server went away'; END $$;
                              CREATE TRIGGER zz_dies BEFORE INSERT OR UPDATE ON public.{dies_at} FOR EACH ROW EXECUTE FUNCTION public.dies();""")
    with pytest.raises(Refused) as e:
        _reverse(rupees, "receipt", row_id)
    assert "the server went away" in str(e.value) and _everything(rupees) == before
    book._run(rupees.dsn, f"DROP TRIGGER zz_dies ON public.{dies_at}")
    _reverse(rupees, "receipt", row_id)
    assert _paid(rupees, "receipt", RUPEE_1, RUPEE_2) == [(0, "issued"), (0, "issued")]


@pytest.mark.parametrize("dies_at", ["receipt_allocations", "receipts"])
def test_a_move_that_fails_leaves_the_invoices_as_they_were(rupees, dies_at):
    row_id = _record(rupees, "receipt", 50000, {RUPEE_1: 50000})
    before = _everything(rupees)
    book._run(rupees.dsn, f"""CREATE FUNCTION public.dies() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'the server went away'; END $$;
                              CREATE TRIGGER zz_dies BEFORE INSERT OR UPDATE ON public.{dies_at} FOR EACH ROW EXECUTE FUNCTION public.dies();""")
    with pytest.raises(Refused):
        _move(rupees, "receipt", row_id, {RUPEE_2: 50000})
    assert _everything(rupees) == before


# ── what is refused ─────────────────────────────────────────────────────────

def test_the_undoing_function_refuses_what_a_caller_got_wrong_and_writes_nothing(live):  # noqa: F811
    got = _receive(live, rate="85")["id"]
    _apply(live, "receipt", got, [(INVOICE, 700_00)], "2026-05-02")
    right = _undoing(live, "receipt", got)
    before = _everything(live)

    def refused(change=None, **more):
        with pytest.raises(Refused) as e:
            live.call("reverse_settlement_atomic", right | {"p_undo": right["p_undo"] | (change or {})} | more)
        assert _everything(live) == before
        return e.value
    entry = right["p_journal_entry"]
    assert "say which receipt or payment" in str(refused({"kind": "refund"})) and "on which day" in str(refused({"reversed_on": None}))
    assert "not a client of firm" in str(refused({"firm_id": book.OTHER_FIRM})) and "not part of this client's books" in str(refused({"client_id": book.OTHER_CLIENT}))
    assert "not part of this client's books" in str(refused({"kind": "payment"})) and "not part of this client's books" in str(refused({"id": INVOICE}))
    assert "cannot be reversed on 2026-04-09" in str(refused({"reversed_on": "2026-04-09"}, p_journal_entry=entry | {"entry_date": "2026-04-09"}))
    for wrong in ({"entry_date": "2026-05-21"}, {"client_id": book.OTHER_CLIENT}, {"reversal_of": right["p_exchange"][0]["entry"]["reversal_of"]}, {"reversal_of": None}):
        assert refused(p_journal_entry=entry | wrong).code == "42501", wrong
    # The exchange differences are all undone, and no other entry is.
    assert refused(p_exchange=[]).code == refused(p_exchange=None).code == refused(p_exchange=right["p_exchange"] * 2).code == "VP001"
    assert refused(p_exchange=[{"entry": right["p_exchange"][0]["entry"] | {"entry_date": "2026-05-19"}, "lines": right["p_exchange"][0]["lines"]}]).code == "42501"
    # A line that does not balance is the ledger's own refusal, and takes everything before it with it.
    refused(p_journal_lines=right["p_journal_lines"][:1])
    book._run(live.dsn, f"INSERT INTO client_year_locks (firm_id, client_id, financial_year, reason) VALUES ('{book.FIRM}','{book.CLIENT}','2026-27','finalised');")
    assert "FY 2026-27 is closed for this client" in str(refused())
    with pytest.raises(HTTPException) as e:
        _reverse(live, "receipt", got)
    assert e.value.status_code == 422 and "FY 2026-27 is closed for this client" in e.value.detail


def test_a_day_before_the_receipt_is_refused_in_words(rupees):
    row_id = _record(rupees, "receipt", 100000, {RUPEE_1: 100000})
    with pytest.raises(HTTPException) as e:
        _reverse(rupees, "receipt", row_id, on="2026-05-04")
    assert e.value.status_code == 422 and "is dated 05 May 2026, so it cannot be reversed on 04 May 2026" in e.value.detail and "Nothing was changed." in e.value.detail


# ── moved ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", list(SHAPES))
def test_a_move_touches_only_what_changes(rupees, kind):
    """What was adjusted against an advance by the end of a month is read off the day its allocation was made (GSTR-1 Table 11), so one that is not changing keeps its row and its day."""
    one, two = SHAPES[kind][4]
    owed = "issued" if kind == "receipt" else "received"
    row_id = _record(rupees, kind, 120000, {one: 60000})
    book._run(rupees.dsn, f"UPDATE {SHAPES[kind][1]} SET created_at = '2026-05-05T06:00:00Z' WHERE {SHAPES[kind][3]} = '{row_id}'")
    first, = _allocations(rupees, kind, row_id)
    entries = book._counts(rupees.dsn)["entries"]
    out = _move(rupees, kind, row_id, {one: 60000, two: 50000})
    assert out["unallocated_paise"] == _row(rupees, TABLE[kind], row_id)["unallocated_paise"] == 10000
    assert _paid(rupees, kind, one, two) == [(60000, "partially_paid"), (50000, "paid")]
    kept, added = _allocations(rupees, kind, row_id)
    assert kept == first and (added["of"], added["paise"]) == (two, 50000)
    # More on the first: what was there keeps its day, and what is added is a row of today's.
    _move(rupees, kind, row_id, {one: 70000, two: 50000})
    rows = _allocations(rupees, kind, row_id)
    assert rows[0] == first and sorted(a["paise"] for a in rows if a["of"] == one) == [10000, 60000] and _paid(rupees, kind, one, two)[0] == (70000, "partially_paid")
    # Less: the newest goes first, then part of the older one, which keeps its day.
    _move(rupees, kind, row_id, {one: 45000})
    left, = _allocations(rupees, kind, row_id)
    assert (left["id"], left["made"], left["paise"]) == (first["id"], first["made"], 45000) and _paid(rupees, kind, one, two) == [(45000, "partially_paid"), (0, owed)]
    # The same again changes nothing at all but the row's own stamp, and off everything leaves it whole.
    assert _move(rupees, kind, row_id, {one: 45000})["unallocated_paise"] == 75000 and _allocations(rupees, kind, row_id) == [left]
    assert _move(rupees, kind, row_id, {})["unallocated_paise"] == 120000 and _allocations(rupees, kind, row_id) == [] and _paid(rupees, kind, one, two) == [(0, owed), (0, owed)]
    assert book._counts(rupees.dsn)["entries"] == entries, "moving it posts nothing: the party's account is the same account"


def test_a_receipt_net_of_tax_withheld_settles_the_cash_and_the_tax(rupees):
    from services import receipt_service
    row_id = _record(rupees, "receipt", 90000, {})
    book._run(rupees.dsn, f"UPDATE receipts SET tds_paise = 10000, unallocated_paise = 100000 WHERE id = '{row_id}'")
    assert _move(rupees, "receipt", row_id, {RUPEE_1: 100000})["unallocated_paise"] == 0 and _paid(rupees, "receipt", RUPEE_1) == [(100000, "paid")]
    with pytest.raises(HTTPException) as e:
        receipt_service.update_allocations_core(book.FIRM, row_id, [{"sales_invoice_id": RUPEE_1, "allocated_paise": 100000}, {"sales_invoice_id": RUPEE_2, "allocated_paise": 1}], ACTOR,
                                                rupees.fresh().twin)
    assert e.value.status_code == 422


@pytest.mark.parametrize("kind", list(SHAPES))
def test_one_that_was_undone_is_not_put_against_anything(rupees, kind):
    """A payment was refused and a receipt was not: an invoice then read as paid with money that had gone back."""
    one, _two = SHAPES[kind][4]
    row_id = _record(rupees, kind, 60000, {one: 60000})
    _reverse(rupees, kind, row_id)
    before = _everything(rupees)
    with pytest.raises(HTTPException) as e:
        _move(rupees, kind, row_id, {one: 60000})
    assert e.value.status_code == 409 and "reversed" in e.value.detail and _everything(rupees) == before
    with pytest.raises(Refused) as e:
        rupees.call("reallocate_settlement_atomic", {"p_move": {"kind": kind, "id": row_id, "firm_id": book.FIRM, "client_id": book.CLIENT, "created_by": book.USER},
                                                     "p_allocations": [{"document_id": one, "allocated_paise": 60000}]})
    assert e.value.code == "VP001" and _everything(rupees) == before


def test_the_moving_function_refuses_what_a_caller_got_wrong_and_writes_nothing(rupees):
    row_id = _record(rupees, "receipt", 60000, {RUPEE_1: 60000})
    paid = _record(rupees, "payment", 60000, {book.B_INR: 60000})
    right = {"kind": "receipt", "id": row_id, "firm_id": book.FIRM, "client_id": book.CLIENT, "created_by": book.USER}
    before = _everything(rupees)

    def refused(to, change=None):
        with pytest.raises(Refused) as e:
            rupees.call("reallocate_settlement_atomic", {"p_move": right | (change or {}), "p_allocations": [{"document_id": d, "allocated_paise": p} for d, p in to]})
        assert _everything(rupees) == before
        return e.value
    assert "say which receipt or payment" in str(refused([], {"kind": "refund"})) and "above nil" in str(refused([(RUPEE_1, 0)])) and "above nil" in str(refused([(None, 5)]))
    assert "not a client of firm" in str(refused([], {"firm_id": book.OTHER_FIRM})) and "not part of this client's books" in str(refused([], {"client_id": book.OTHER_CLIENT}))
    assert "not part of this client's books" in str(refused([(book.B_INR, 100)])), "a bill is no invoice"
    moved = [refused([(RUPEE_1, 60001)]), refused([(RUPEE_2, 50001)]), refused([(DRAFT, 100)]), refused([(OTHERS, 100)]), refused([(INVOICE, 100)])]
    assert {m.code for m in moved} == {"VP001"}, "more than it is, more than is owed, a draft, another customer's, one in dollars"
    supplier = {"kind": "payment", "id": paid}
    assert {refused([(d, 100)], supplier).code for d in (book.B_DRAFT, book.B_CANCELLED, book.B_OTHER_VENDOR, book.B_USD)} == {"VP001"}
    assert refused([(book.B_OTHER_CLIENT, 100)], supplier).code == "42501"


def test_what_a_note_settled_of_the_document_is_not_settled_twice(rupees):
    book._run(rupees.dsn, f"UPDATE client_sales_invoices SET credited_paise = 30000 WHERE id = '{RUPEE_1}'; UPDATE purchase_bills SET debited_paise = 30000 WHERE id = '{book.B_INR}'")
    for kind in SHAPES:
        one, _two = SHAPES[kind][4]
        row_id = _record(rupees, kind, 100000, {})
        with pytest.raises(HTTPException) as e:
            _move(rupees, kind, row_id, {one: 70001})
        assert e.value.status_code == 422
        _move(rupees, kind, row_id, {one: 70000})
        assert _paid(rupees, kind, one) == [(70000, "paid")]
        _reverse(rupees, kind, row_id)
        assert _paid(rupees, kind, one) == [(0, "issued" if kind == "receipt" else "received")]


# ── two at once ─────────────────────────────────────────────────────────────

def _connection():
    return dict(p.split("=", 1) for p in os.environ["HARNESS_PG"].split())


def _holding(dsn, sql):
    """A session that has written and not yet committed; `.commit()` lets it go."""
    proc = subprocess.Popen(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-At"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={**os.environ, "PGPASSWORD": _connection().get("password", "")})
    proc.stdin.write(f"BEGIN; {sql}; SELECT 'held';\n")
    proc.stdin.flush()
    while "held" not in proc.stdout.readline():
        assert proc.poll() is None, proc.stderr.read()
    return proc


def test_two_people_moving_two_receipts_to_one_invoice_settle_it_once(rupees):
    """The second waits for the first, then finds that the invoice has no room, and is told so from a fresh read rather than over-settling it."""
    first, second = (_record(rupees, "receipt", 50000, {}) for _ in range(2))
    j = lambda x: "'" + json.dumps(x).replace("'", "''") + "'::jsonb"                                                       # noqa: E731
    asks = lambda r: (f"SELECT public.reallocate_settlement_atomic({j({'kind': 'receipt', 'id': r, 'firm_id': book.FIRM, 'client_id': book.CLIENT, 'created_by': book.USER})}, "    # noqa: E731
                      f"{j([{'document_id': RUPEE_2, 'allocated_paise': 50000}])})")
    held = _holding(rupees.dsn, asks(first))
    other = subprocess.Popen(["psql", rupees.dsn, "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose", "-X", "-q", "-At", "-c", asks(second)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env={**os.environ, "PGPASSWORD": _connection().get("password", "")})
    time.sleep(1.0)
    assert other.poll() is None, "it does not go past the row the first is holding"
    held.communicate("COMMIT;\n", timeout=20)
    _out, err = other.communicate(timeout=20)
    assert other.returncode != 0 and "VP001" in err
    assert _paid(rupees, "receipt", RUPEE_2) == [(50000, "paid")] and [len(_allocations(rupees, "receipt", r)) for r in (first, second)] == [1, 0]
    with pytest.raises(HTTPException) as e:
        _move(rupees, "receipt", second, {RUPEE_2: 50000})
    assert e.value.status_code == 422 and "outstanding" in e.value.detail


def test_a_figure_that_moved_between_the_read_and_the_lock_is_read_again(rupees, monkeypatch):
    """The first answer is VP001, the read is made again, and it goes through; one that never settles is told to the person."""
    from services import receipt_service, settlement_door
    row_id = _record(rupees, "receipt", 60000, {})
    asked, real = [], rupees.call

    def moved_once(fn, params):
        asked.append(fn)
        if len(asked) == 1:
            raise Refused("ERROR:  VP001: it moved")
        return real(fn, params)
    monkeypatch.setattr(rupees, "call", moved_once)
    monkeypatch.setattr(settlement_door, "_sqlstate", lambda e: getattr(e, "code", None))
    assert _move(rupees, "receipt", row_id, {RUPEE_1: 60000})["unallocated_paise"] == 0 and asked == ["reallocate_settlement_atomic"] * 2

    def always(fn, params):
        asked.append(fn)
        raise Refused("ERROR:  VP001: it moved")
    asked.clear()
    monkeypatch.setattr(rupees, "call", always)
    with pytest.raises(HTTPException) as e:
        receipt_service.update_allocations_core(book.FIRM, row_id, [], ACTOR, rupees.fresh().twin)
    assert e.value.status_code == 409 and "changed by somebody else just now" in e.value.detail and len(asked) == settlement_door.ATTEMPTS


# ── who may, and the two files ──────────────────────────────────────────────

def test_only_the_server_may_call_them(live):  # noqa: F811
    for fn in ("reverse_settlement_atomic(jsonb, jsonb, jsonb, jsonb)", "reallocate_settlement_atomic(jsonb, jsonb)", "settlement_status_of(boolean, bigint, bigint, bigint, text)"):
        who = book._json(live.dsn, f"SELECT json_object_agg(r, has_function_privilege(r, 'public.{fn}', 'EXECUTE'))::text FROM unnest(ARRAY['anon','authenticated','service_role']) r")
        assert who == {"anon": False, "authenticated": False, "service_role": True}, fn


@pytest.mark.parametrize("kind", list(SHAPES))
def test_a_document_reads_as_the_functions_that_record_a_settlement_leave_it(rupees, kind):
    """One rule of status, asked of the functions that record one: the helper gives what `settle_receipt_atomic` and `settle_payment_atomic` left on the document."""
    one, _two = SHAPES[kind][4]
    for amount in (1, 99_999, 100_000):
        row_id = _record(rupees, kind, amount, {one: amount})
        document = _row(rupees, SHAPES[kind][0], one)
        worth, notes = ((document["net_payable_paise"] + document["credit_note_paise"], document["debited_paise"]) if kind == "payment"
                        else (document["total_paise"] + document["debit_note_paise"], document["credited_paise"]))
        assert document["status"] == book._scalar(rupees.dsn, f"SELECT public.settlement_status_of({kind == 'payment'}, {worth}, {notes}, {document['paid_paise']}, 'issued')"), amount
        _reverse(rupees, kind, row_id)


def test_who_undid_it_is_on_the_edit_log_for_every_row_it_moved(rupees):
    """The rows are written by the database, for the person who asked: the log of edits (Companies (Accounts) Rules 2014, rule 3(1)) names them and not the server."""
    row_id = _record(rupees, "receipt", 130000, {RUPEE_1: 100000, RUPEE_2: 30000})
    who = lambda entity: book._scalar(rupees.dsn, f"SELECT string_agg(DISTINCT COALESCE(actor_id::text, 'nobody'), ',') FROM audit_log WHERE entity_id = '{entity}' AND created_at > now() - interval '1 hour'")     # noqa: E731
    book._run(rupees.dsn, "DELETE FROM audit_log")
    _reverse(rupees, "receipt", row_id)
    assert [who(e) for e in (RUPEE_1, RUPEE_2, row_id)] == [book.AUTH] * 3


def test_the_two_files_run_twice_and_the_rollback_keeps_what_was_recorded(rupees):
    for path in (ROLLBACK, ROLLBACK, MIGRATION, MIGRATION):
        done = book._file(rupees.dsn, path)
        assert done.returncode == 0, done.stderr
    row_id = _record(rupees, "receipt", 100000, {RUPEE_1: 40000})
    _move(rupees, "receipt", row_id, {RUPEE_1: 60000})
    kept = book._file(rupees.dsn, ROLLBACK)
    assert kept.returncode != 0 and "on two days" in kept.stderr
    assert book._scalar(rupees.dsn, "SELECT count(*) FROM pg_proc WHERE proname IN ('reverse_settlement_atomic', 'reallocate_settlement_atomic', 'settlement_status_of')") == "3"
