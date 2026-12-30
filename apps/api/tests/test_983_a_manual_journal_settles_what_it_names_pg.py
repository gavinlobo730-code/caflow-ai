"""Migration 983 on a real database: a manual journal's line names its customer or supplier and the document it settles (POST-B-180, POST-B-186).

Before it a bad debt written off by journal left its invoice open, aged and chased for ever, the customer's statement did not show it, and Trade Receivables'
breakdown could only call it "manual".

What only a database can prove: that the invoice moves in the entry's own transaction whichever way the entry comes to count or stops counting (posted at once, a
draft posted later, corrected, reversed, deleted alone, deleted with its reversal), that it is never settled past what is open on it even by two entries at once,
that nobody else's names can be put on a line, and that the control account's breakdown, the statement and its opening position stay one figure.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from services import journal_party_service as service
from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.pg_race import wait_until_a_session_sleeps
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("983_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("983_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

CUSTOMER, OTHER_CUSTOMER, AR, BAD_DEBTS, INV, INV_2, INV_USD, INV_DRAFT, INV_OTHER = (str(uuid.uuid4()) for _ in range(9))


@pytest.fixture
def books(db):  # noqa: F811
    made = book._run(db, f"""
      UPDATE chart_of_accounts SET system_account_key = 'ap' WHERE id = '{book.AP_ACC}';
      INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, system_account_key) VALUES
        ('{AR}','{book.FIRM}','{book.CLIENT}','AR-1','Trade Receivables','Asset','ar'),
        ('{BAD_DEBTS}','{book.FIRM}','{book.CLIENT}','BD-1','Bad Debts','Expense',NULL);
      INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}','{book.FIRM}','{book.CLIENT}','983 Buyer'), ('{OTHER_CUSTOMER}','{book.FIRM}','{book.CLIENT}','983 Other');
      INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, status, txn_currency, exchange_rate, txn_total, paid_txn) VALUES
        ('{INV}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','S-1','2026-04-05',100000,'issued','INR',1,NULL,0),
        ('{INV_2}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','S-2','2026-04-06',40000,'issued','INR',1,NULL,0),
        ('{INV_USD}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','S-3','2026-04-07',8000000,'issued','USD',80,100000,0),
        ('{INV_DRAFT}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','S-4','2026-04-08',50000,'draft','INR',1,NULL,0),
        ('{INV_OTHER}','{book.FIRM}','{book.CLIENT}','{OTHER_CUSTOMER}','S-5','2026-04-09',50000,'issued','INR',1,NULL,0);""")
    assert made.returncode == 0, made.stderr
    return db


def _line(account, debit=0, credit=0, **named):
    return {"account_id": account, "debit_paise": debit, "credit_paise": credit, **named}


def _written_off(paise, **named):
    return [_line(BAD_DEBTS, debit=paise), _line(AR, credit=paise, **{"customer_id": CUSTOMER, **named})]


def _try(dsn, lines, *, on="2026-06-30", posted=True, source="manual", reversal_of=None, ref=None):
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": on, "reference_no": ref or uuid.uuid4().hex[:10], "narration": "Written off", "entry_type": "Journal",
             "is_posted": posted, "status": "posted" if posted else "draft", "source_type": source} | ({"reversal_of": reversal_of} if reversal_of else {})
    return book._run(dsn, f"SELECT public.post_journal_atomic('{json.dumps(entry)}'::jsonb, '{json.dumps(lines)}'::jsonb);", scalar=True)


def _post(dsn, lines, **k) -> str:
    done = _try(dsn, lines, **k)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _reverse(dsn, entry_id, lines) -> str:
    return _post(dsn, [{**ln, "debit_paise": ln["credit_paise"], "credit_paise": ln["debit_paise"]} for ln in lines], reversal_of=entry_id, on="2026-07-01")


def _invoice(dsn, which=INV) -> tuple:
    r = book._json(dsn, f"SELECT json_build_array(paid_paise, outstanding_paise, status)::text FROM client_sales_invoices WHERE id = '{which}'")
    return tuple(r)


def _bill(dsn, which=book.B_INR) -> tuple:
    return tuple(book._json(dsn, f"SELECT json_build_array(paid_paise, outstanding_paise, status)::text FROM purchase_bills WHERE id = '{which}'"))


# ── the settlement ───────────────────────────────────────────────────────────

def test_an_amount_written_off_against_an_invoice_settles_it(books):
    _post(books, _written_off(30_000, settles_invoice_id=INV))
    assert _invoice(books) == (30_000, 70_000, "partially_paid")
    _post(books, _written_off(70_000, settles_invoice_id=INV))
    assert _invoice(books) == (100_000, 0, "paid")


def test_a_bill_set_off_by_journal_is_settled_by_the_debit(books):
    _post(books, [_line(book.AP_ACC, debit=40_000, vendor_id=book.VENDOR, settles_bill_id=book.B_INR), _line(AR, credit=40_000, customer_id=CUSTOMER, settles_invoice_id=INV)])
    assert _bill(books) == (40_000, 60_000, "partially_paid") and _invoice(books) == (40_000, 60_000, "partially_paid")


def test_an_amount_with_no_document_moves_no_document(books):
    _post(books, _written_off(30_000))
    assert _invoice(books) == (0, 100_000, "issued")


def test_a_draft_settles_nothing_until_it_is_posted(books):
    entry = _post(books, _written_off(100_000, settles_invoice_id=INV), posted=False)
    assert _invoice(books) == (0, 100_000, "issued")
    done = book._run(books, f"UPDATE journal_entries SET is_posted = true, status = 'posted' WHERE id = '{entry}'")
    assert done.returncode == 0, done.stderr
    assert _invoice(books) == (100_000, 0, "paid")


def test_a_draft_naming_an_invoice_paid_since_cannot_be_posted(books):
    entry = _post(books, _written_off(100_000, settles_invoice_id=INV), posted=False)
    _post(books, _written_off(1, settles_invoice_id=INV))
    done = book._run(books, f"UPDATE journal_entries SET is_posted = true, status = 'posted' WHERE id = '{entry}'")
    assert "JOURNAL_SETTLES_TOO_MUCH|invoice|S-1|99999" in done.stderr
    assert "Invoice S-1 has ₹999.99 left to settle" in service.refused(RuntimeError(done.stderr)).detail
    assert _invoice(books) == (1, 99_999, "partially_paid")


def test_a_correction_gives_back_what_the_old_lines_settled(books):
    entry = _post(books, _written_off(30_000, settles_invoice_id=INV))
    lines = _written_off(25_000, settles_invoice_id=INV_2)
    done = book._run(books, f"SELECT public.edit_posted_journal__unguarded('{book.FIRM}','{book.CLIENT}','{entry}','{json.dumps(lines)}'::jsonb,'Corrected',NULL,'2026-06-30','{book.USER}')")
    assert done.returncode == 0, done.stderr
    assert _invoice(books) == (0, 100_000, "issued") and _invoice(books, INV_2) == (25_000, 15_000, "partially_paid")


def test_a_correction_that_asks_too_much_changes_nothing(books):
    entry = _post(books, _written_off(30_000, settles_invoice_id=INV))
    lines = _written_off(100_001, settles_invoice_id=INV)
    done = book._run(books, f"SELECT public.edit_posted_journal__unguarded('{book.FIRM}','{book.CLIENT}','{entry}','{json.dumps(lines)}'::jsonb,'Corrected',NULL,'2026-06-30','{book.USER}')")
    assert "JOURNAL_SETTLES_TOO_MUCH" in done.stderr and _invoice(books) == (30_000, 70_000, "partially_paid")


def test_a_reversal_gives_the_settlement_back_and_deleting_both_changes_nothing_more(books):
    lines = _written_off(100_000, settles_invoice_id=INV)
    entry = _post(books, lines)
    _reverse(books, entry, lines)
    assert _invoice(books) == (0, 100_000, "issued")
    # Paid in full since: the pair can still go, because an entry and its reversal come to nothing together.
    _post(books, _written_off(100_000, settles_invoice_id=INV))
    done = book._run(books, f"SELECT public.discard_posted_journal__unguarded('{book.FIRM}','{book.CLIENT}','{entry}','{book.USER}',true)")
    assert done.returncode == 0, done.stderr
    assert _invoice(books) == (100_000, 0, "paid")


def test_deleting_an_entry_reopens_what_it_settled(books):
    entry = _post(books, _written_off(100_000, settles_invoice_id=INV))
    done = book._run(books, f"SELECT public.discard_posted_journal__unguarded('{book.FIRM}','{book.CLIENT}','{entry}','{book.USER}',false)")
    assert done.returncode == 0, done.stderr
    assert _invoice(books) == (0, 100_000, "issued")


# ── what is refused ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("named, said", [
    ({"settles_invoice_id": INV_OTHER}, "the invoice is not one of that customer's"),
    ({"settles_invoice_id": INV_USD}, "JOURNAL_SETTLES_FOREIGN|invoice|S-3"),
    ({"settles_invoice_id": INV_DRAFT}, "JOURNAL_SETTLES_NOT_LIVE|invoice|S-4"),
    ({"customer_id": str(uuid.uuid4())}, ""),
    ({"vendor_id": book.VENDOR}, "journal_lines_names_one_party"),
])
def test_a_name_that_cannot_be_right_is_refused_with_nothing_written(books, named, said):
    before = book._scalar(books, "SELECT count(*) FROM journal_entries")
    done = _try(books, _written_off(1_000, **named))
    assert done.returncode != 0 and said in done.stderr, done.stderr
    assert book._scalar(books, "SELECT count(*) FROM journal_entries") == before


def test_another_clients_customer_is_refused(books):
    other = str(uuid.uuid4())
    assert book._run(books, f"INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{other}','{book.FIRM}','{book.OTHER_CLIENT}','Elsewhere')").returncode == 0
    assert "the customer is not one of this client" in _try(books, _written_off(1_000, customer_id=other)).stderr


def test_an_invoice_is_settled_by_a_credit_and_a_bill_by_a_debit(books):
    assert "an invoice is settled by a credit" in _try(books, [_line(AR, debit=500, customer_id=CUSTOMER, settles_invoice_id=INV), _line(BAD_DEBTS, credit=500)]).stderr
    assert "a bill is settled by a debit" in _try(books, [_line(BAD_DEBTS, debit=500), _line(book.AP_ACC, credit=500, vendor_id=book.VENDOR, settles_bill_id=book.B_INR)]).stderr


def test_only_a_manual_journal_names_a_party_on_its_lines(books):
    assert "only a manual journal, tax deducted under GST or a refund names a party" in _try(books, _written_off(1_000), source="bank_transaction").stderr


def test_two_entries_at_once_cannot_settle_one_invoice_twice(books):
    first = subprocess.Popen(["psql", books, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", f"""BEGIN;
        SELECT public.post_journal_atomic('{json.dumps({"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-06-30", "reference_no": "RACE-1", "narration": "n",
                                                        "entry_type": "Journal", "is_posted": True, "status": "posted", "source_type": "manual"})}'::jsonb,
                                          '{json.dumps(_written_off(100_000, settles_invoice_id=INV))}'::jsonb);
        SELECT pg_sleep(4); COMMIT;"""], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_until_a_session_sleeps(books)
    second = _try(books, _written_off(100_000, settles_invoice_id=INV), ref="RACE-2")
    out = first.communicate(timeout=60)
    assert first.returncode == 0, out
    assert "JOURNAL_SETTLES_TOO_MUCH|invoice|S-1|0" in second.stderr
    assert _invoice(books) == (100_000, 0, "paid")


# ── whoever adds up a party ──────────────────────────────────────────────────

def test_the_breakdown_the_statement_and_its_opening_are_one_figure(books):
    from tests.e2e_harness import FakeDB
    lines = _written_off(30_000, settles_invoice_id=INV)
    entry = _post(books, lines, on="2026-05-10")
    _post(books, _written_off(5_000), on="2026-05-11")
    _post(books, [_line(AR, debit=2_000, customer_id=CUSTOMER), _line(BAD_DEBTS, credit=2_000)], on="2026-06-02")
    _post(books, [_line(BAD_DEBTS, debit=9_000), _line(AR, credit=9_000)], on="2026-06-02")
    _reverse(books, entry, lines)

    twin = FakeDB()
    for table in ("journal_entries", "journal_lines"):
        for row in book._json(books, f"SELECT COALESCE(json_agg(row_to_json(t)), '[]')::text FROM public.{table} t"):
            twin.seed(table, row)
    for before in ("2026-05-10", "2026-05-11", "2026-06-01", "2026-07-02"):
        ledger = book._json(books, f"SELECT public.party_ledger_as_at('{book.FIRM}','{book.CLIENT}','{AR}','{before}'::date - 1)::text")
        row = next((r for r in ledger["rows"] if r.get("party_id") == CUSTOMER), {"debit_paise": 0, "credit_paise": 0})
        moved = int(row["debit_paise"]) - int(row["credit_paise"])
        # What the invoices themselves put on the statement is not in the ledger here (they were typed into their table), so it comes off.
        opening = book._json(books, f"SELECT public.party_opening_position('{book.FIRM}','{book.CLIENT}','{CUSTOMER}','customer','{before}')::text")
        invoices = int(book._scalar(books, f"SELECT COALESCE(sum(total_paise),0) FROM client_sales_invoices WHERE customer_id = '{CUSTOMER}' AND status <> 'draft' AND invoice_date < '{before}'"))
        assert int(opening["opening_balance_paise"]) - invoices == moved, before
        events = [e for e in service.statement_events(twin, book.FIRM, book.CLIENT, "customer", CUSTOMER, None, None) if e["date"] < before]
        assert sum(e["debit_paise"] - e["credit_paise"] for e in events) == moved, before
    unnamed = book._json(books, f"SELECT public.party_ledger_as_at('{book.FIRM}','{book.CLIENT}','{AR}','2026-12-31')::text")
    assert [int(r["credit_paise"]) for r in unnamed["rows"] if r.get("unattributed_source") == "manual"] == [9_000]


# ── the files ────────────────────────────────────────────────────────────────

def test_the_functions_are_nobodys_to_call_and_the_files_run_twice(books):
    for fn in ("move_documents_a_journal_settles(jsonb)", "journal_lines_settle_what_they_name()", "journal_entries_settle_what_their_lines_name()"):
        for role in ("anon", "authenticated"):
            assert book._scalar(books, f"SELECT has_function_privilege('{role}','public.{fn}','EXECUTE')") == "f"
    assert book._file(books, MIGRATION).returncode == 0
    _post(books, _written_off(10_000, settles_invoice_id=INV))
    assert book._file(books, ROLLBACK).returncode == 0 and book._file(books, ROLLBACK).returncode == 0
    assert _post(books, [_line(BAD_DEBTS, debit=5), _line(AR, credit=5)])
    assert book._file(books, MIGRATION).returncode == 0
