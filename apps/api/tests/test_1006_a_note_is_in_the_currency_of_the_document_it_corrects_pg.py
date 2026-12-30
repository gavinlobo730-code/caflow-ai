"""Migration 1006 on a real database: a credit or a debit note in a foreign currency, and what is left of any note put against another document (POST-A-585).

THE SERVICES THEMSELVES RUN HERE, on the bench migration 955's test built: they read a copy of the real tables taken afresh for each call, and every ledger call goes to the real
function over psql. A note is issued by `note_settlement_service.issue`, whose one write is `issue_note_atomic`.

THE TIE IS ASKED AFTER EVERY STEP, three ways that must agree on every day: the control ledger's balance for the party, the statement the product prints, and the statement's
opening as `party_opening_position` answers it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import logging
import os
import shutil
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import (
    ACTOR, CUSTOMER, INVOICE, INVOICE_2, Refused, _apply, _owed, _receive, live)  # noqa: F401  (live is the bench)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("1006_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("1006_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

SALES, PURCHASES = str(uuid.uuid4()), str(uuid.uuid4())
#: kind -> (the document a note of it corrects, that document's rate, what the statement helper calls its side, +1 where the note raises what is owed)
AGAINST = {"credit_note": (INVOICE, 82, "receipt", -1), "sales_debit_note": (INVOICE, 82, "receipt", 1),
           "debit_note": (book.B_USD, 80, "payment", -1), "purchase_credit_note": (book.B_USD, 80, "payment", 1)}


@pytest.fixture
def notes(live, monkeypatch):  # noqa: F811
    from core import supabase_client
    from services import phase2_journal_service as kernel
    monkeypatch.setattr(kernel, "_USE_MOCK", False)
    monkeypatch.setattr(supabase_client, "get_supabase", lambda: live.twin)
    done = book._run(live.dsn, f"""
      INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, system_account_key) VALUES
        ('{SALES}','{book.FIRM}','{book.CLIENT}','S-1','Sales','Revenue','revenue'), ('{PURCHASES}','{book.FIRM}','{book.CLIENT}','P-1','Purchases','Expense',NULL);
      UPDATE purchase_bills SET txn_total = txn_net_payable WHERE txn_currency = 'USD';""")
    assert done.returncode == 0, done.stderr
    return live


def _sql(value):
    return "NULL" if value is None else str(value) if isinstance(value, (int, Decimal)) else "'" + str(value).replace("'", "''") + "'"


def _store(live, table, row_id, values):  # noqa: F811
    done = book._run(live.dsn, f"UPDATE {table} SET {', '.join(f'{c} = {_sql(v)}' for c, v in values.items())} WHERE id = '{row_id}'")
    assert done.returncode == 0, done.stderr


def _draft(live, kind_name, minor, on, *, basis="document_rate", books_rate=None, against=None, rate=None, no=None):  # noqa: F811
    """A draft note on record, as the router stores it: its header in rupees at the document's rate. No `rate` at all is a note in rupees."""
    from services.note_kinds import KINDS
    kind, note_id = KINDS[kind_name], str(uuid.uuid4())
    party_col, party = ("vendor_id", book.VENDOR) if kind.is_bill else ("customer_id", CUSTOMER)
    row = {"id": note_id, "firm_id": book.FIRM, "client_id": book.CLIENT, party_col: party, kind.number: no or f"N-{note_id[:6]}", kind.dated: on, "status": "draft",
           kind.document_fk: against, "taxable_amount_paise": minor * (rate or 1), "total_paise": minor * (rate or 1)}
    if rate:
        row |= {"txn_currency": "USD", "exchange_rate": rate, "txn_taxable": minor, "txn_total_gst": 0, "txn_total": minor, "rate_basis": basis, "books_rate": books_rate,
                "books_rate_source": "manual-override" if books_rate else None}
    done = book._run(live.dsn, f"INSERT INTO {kind.table} ({', '.join(row)}) VALUES ({', '.join(_sql(v) for v in row.values())})")
    assert done.returncode == 0, done.stderr
    return kind, note_id


def _issue_draft(live, kind, note_id, note=None):  # noqa: F811
    """The service, the kernel's own lines and the real function over the real rows. `note` is the draft as a request read it a moment before."""
    from services import note_settlement_service
    from services.phase2_journal_service import phase2_journal_service as kernel
    twin = live.fresh().twin
    note = note or next(dict(r) for r in twin.rows(kind.table) if r["id"] == note_id)
    _entry, settled = note_settlement_service.issue(
        twin, kind, note, lambda moves, issues: kernel._journal_for_a_note(kind, note, book.FIRM, book.CLIENT, created_by=book.USER, moves=moves, issues=issues),
        firm_id=book.FIRM, client_id=book.CLIENT, logger=logging.getLogger("1006"))
    return settled.moves


def _issue(live, kind_name, minor, on, **more):  # noqa: F811
    kind, note_id = _draft(live, kind_name, minor, on, **more)
    return note_id, _issue_draft(live, kind, note_id)


def _row(live, table, row_id):  # noqa: F811
    return book._json(live.dsn, f"SELECT row_to_json(t)::text FROM {table} t WHERE id = '{row_id}'")


@pytest.mark.parametrize("kind", list(AGAINST))
@pytest.mark.parametrize("basis, books_rate", [("document_rate", None), ("own_day_rate", 85)])
def test_the_party_stands_where_the_ledger_and_the_statement_say_on_every_day(notes, kind, basis, books_rate):
    document, rate, side, sign = AGAINST[kind]
    was = _owed(notes, side, "2026-05-31")
    note_id, moves = _issue(notes, kind, 200_00, "2026-05-10", basis=basis, books_rate=books_rate, against=document, rate=rate)
    now = _owed(notes, side, "2026-05-31")
    assert now - was == sign * moves.party_paise and _owed(notes, side, "2026-05-09") == was
    table = "purchase_bills" if side == "payment" else "client_sales_invoices"
    header = _row(notes, table, document)
    lowers = kind in ("credit_note", "debit_note")
    assert header["txn_outstanding"] == 1_000_00 + (-200_00 if lowers else 200_00)
    # A note that lowers takes off what the document carries, whatever the books' rate; one that raises adds at the rate the books took it at.
    assert header["outstanding_paise"] == 1_000_00 * rate + (-200_00 * rate if lowers else 200_00 * (books_rate or rate))
    assert moves.exchange_paise == 0 if basis == "document_rate" else True


def test_what_is_left_of_a_dollar_credit_note_is_put_against_another_invoice_with_its_exchange_difference(notes):
    """Goods sent back after most of the invoice was paid: USD 100 is still owed, the note is for USD 300, and the USD 200 left is carried at the day's 85."""
    _receive_against(notes, INVOICE, 900_00)
    note_id, moves = _issue(notes, "credit_note", 300_00, "2026-05-10", basis="own_day_rate", books_rate=85, against=INVOICE, rate=82)
    assert (moves.applied_minor, moves.left_minor, moves.left_paise) == (100_00, 200_00, 200_00 * 85)
    assert _row(notes, "credit_notes", note_id)["left_paise"] == 200_00 * 85 and _row(notes, "client_sales_invoices", INVOICE)["status"] == "paid"
    before = _owed(notes, "receipt", "2026-05-19")
    out = _apply(notes, "credit_note", note_id, [(INVOICE_2, 150_00)], "2026-05-20")
    assert (out["difference_paise"], out["left_after"], out["carried_after_paise"]) == (150_00 * 3, 50_00, 50_00 * 85)
    assert _owed(notes, "receipt", "2026-05-19") == before and _owed(notes, "receipt", "2026-05-20") == before + 150_00 * 3
    note, second = _row(notes, "credit_notes", note_id), _row(notes, "client_sales_invoices", INVOICE_2)
    assert (note["applied_txn"], note["left_paise"], second["txn_outstanding"], second["paid_txn"]) == (250_00, 50_00 * 85, 350_00, 150_00)
    fx = book._json(notes.dsn, "SELECT json_build_object('of', document_type, 'paise', base_delta_paise, 'from', rate_source)::text FROM fx_adjustments WHERE document_type = 'credit_note_allocation'")
    assert fx == {"of": "credit_note_allocation", "paise": 150_00 * 3, "from": "note"}
    # The rest, against the same invoice again on a later day: the last of it takes the last of the rupees.
    again = _apply(notes, "credit_note", note_id, [(INVOICE_2, 50_00)], "2026-05-25")
    assert (again["left_after"], again["carried_after_paise"]) == (0, 0) and _row(notes, "credit_notes", note_id)["left_paise"] == 0
    assert _owed(notes, "receipt", "2026-05-25") == before + 200_00 * 3


def _receive_against(live, invoice, minor):  # noqa: F811
    from services import receipt_service as service
    return service.create_foreign_receipt(book.FIRM, {"client_id": book.CLIENT, "customer_id": CUSTOMER, "receipt_date": "2026-05-01", "currency": "USD", "amount_paise": minor,
                                                      "exchange_rate": "82", "payment_mode": "bank", "allocations": [{"sales_invoice_id": invoice, "allocated_paise": minor}]},
                                          ACTOR, live.fresh().twin)


def test_what_is_left_of_a_debit_note_on_a_supplier_goes_to_another_of_their_bills(notes):
    book._run(notes.dsn, f"UPDATE purchase_bills SET deleted_at = NULL, exchange_rate = 81, total_paise = 8100000, net_payable_paise = 8100000 WHERE id = '{book.B_USD_2}'")
    entry = ('{"firm_id":"%s","client_id":"%s","entry_date":"2026-04-01","reference_no":"USD-2","narration":"USD-2","entry_type":"Journal","is_posted":true,"status":"posted",'
             '"source_type":"purchase_bill","source_id":"%s"}') % (book.FIRM, book.CLIENT, book.B_USD_2)
    lines = '[{"account_id":"%s","debit_paise":8100000,"credit_paise":0},{"account_id":"%s","debit_paise":0,"credit_paise":8100000}]' % (book.BANK_ACC, book.AP_ACC)
    assert book._run(notes.dsn, f"SELECT public.post_journal_atomic('{entry}'::jsonb, '{lines}'::jsonb)").returncode == 0
    note_id, moves = _issue(notes, "debit_note", 400_00, "2026-05-10", basis="own_day_rate", books_rate=84, rate=80, against=book.B_USD)
    assert moves.left_minor == 0                                                       # the bill owed it all: nothing is left
    from services import purchase_payment_service as pay
    pay.create_payment_core(book.FIRM, {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": "2026-05-11", "currency": "USD", "amount_paise": 500_00, "exchange_rate": "80",
                                        "payment_mode": "bank", "allocations": [{"purchase_bill_id": book.B_USD, "allocated_paise": 500_00}]}, ACTOR, notes.fresh().twin)
    alone, moves = _issue(notes, "debit_note", 200_00, "2026-05-12", basis="document_rate", rate=80, against=book.B_USD)
    assert (moves.applied_minor, moves.left_minor, moves.left_paise) == (100_00, 100_00, 100_00 * 80)
    out = _apply(notes, "debit_note", alone, [(book.B_USD_2, 100_00)], "2026-05-20")
    assert out["difference_paise"] == 100_00 * 1                                       # booked at 81, carried at 80: a gain on what is owed
    assert _row(notes, "purchase_bills", book.B_USD_2)["txn_outstanding"] == 900_00
    _owed(notes, "payment", "2026-05-20")
    asked = "ARRAY['2026-05-19','2026-05-20']::date[]"
    said = book._json(notes.dsn, f"SELECT public.trade_payables_by_supplier_class('{book.FIRM}', '{book.CLIENT}', {asked})::text")
    owed = [sum(said[d][k] for k in ("msme_paise", "others_paise", "unclassified_paise")) for d in ("2026-05-19", "2026-05-20")]
    assert owed[0] - owed[1] == 100_00 * 81                                            # the bill comes off on the day the note was put against it


def test_a_note_in_rupees_keeps_what_is_left_and_it_is_worth_itself(notes):
    invoice, other = str(uuid.uuid4()), str(uuid.uuid4())
    book._run(notes.dsn, f"""INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, paid_paise, status) VALUES
        ('{invoice}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','R-1','2026-04-02',100000,90000,'partially_paid'),
        ('{other}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','R-2','2026-04-03',50000,0,'issued')""")
    note_id, moves = _issue(notes, "credit_note", 300_00, "2026-05-10", against=invoice)
    assert (moves.applied_paise, moves.left_paise) == (100_00, 200_00)
    out = _apply(notes, "credit_note", note_id, [(other, 200_00)], "2026-05-12")
    assert out["journal_entry_id"] is None and out["difference_paise"] == 0 and out["left_after"] == 0
    row = _row(notes, "client_sales_invoices", other)
    assert (row["paid_paise"], row["paid_txn"], row["outstanding_paise"], row["status"]) == (200_00, 0, 300_00, "partially_paid")
    kept = _row(notes, "credit_notes", note_id)
    assert (kept["applied_paise"], kept["applied_txn"], kept["left_paise"], kept["party_paise"]) == (300_00, 0, 0, None)


def test_a_receipt_planned_before_a_note_was_issued_is_planned_again(notes):
    """The functions compare what is open in both amounts: a note moves it and leaves what was paid as it was, so what was paid alone did not see it (migration 1006)."""
    from services import foreign_advance_service as service
    got = _receive(notes, rate="85")
    twin, side = notes.fresh().twin, service.SIDES["receipt"]
    row = service.paid_row(twin, book.FIRM, side, got["id"])
    planned = service.plan(twin, book.FIRM, side, row, [{"document_id": INVOICE, "amount": 500_00}], "2026-05-20")
    entry, lines = service._entry(twin, book.FIRM, side, row, planned, book.USER)
    _issue(notes, "credit_note", 700_00, "2026-05-10", against=INVOICE, rate=82)
    with pytest.raises(Refused) as e:
        notes.call("apply_foreign_advance_atomic", {"p_apply": service._payload(book.FIRM, side, row, planned, book.USER), "p_journal_entry": entry, "p_journal_lines": lines})
    assert e.value.code == "VP001" and _row(notes, "client_sales_invoices", INVOICE)["paid_txn"] == 0


@pytest.mark.parametrize("change", [
    {"txn_total": None}, {"status": "issued"}, {"status": "issued", "rate_basis": "own_day_rate", "party_paise": 1}, {"txn_currency": "INR"}])
def test_a_note_abroad_is_whole_or_is_not_stored(notes, change):
    kind, note_id = _draft(notes, "credit_note", 100_00, "2026-05-10", basis=None, against=INVOICE, rate=82)
    done = book._run(notes.dsn, f"UPDATE {kind.table} SET {', '.join(f'{c} = {_sql(v)}' for c, v in ({'rate_basis': 'document_rate'} | change if 'txn_currency' in change else change).items())} "
                                f"WHERE id = '{note_id}'")
    assert done.returncode != 0 and "a_note_abroad_is_whole" in done.stderr


def test_the_function_refuses_a_note_that_was_not_issued_and_one_of_another_party(notes):
    _, note_id = _draft(notes, "credit_note", 100_00, "2026-05-10", against=INVOICE, rate=82)
    payload = {"kind": "credit_note", "firm_id": book.FIRM, "client_id": book.CLIENT, "paid_id": note_id, "applied_on": "2026-05-12", "txn_currency": "USD", "expect_left_txn": 100_00,
               "expect_unallocated_paise": 100_00 * 82, "allocations": []}
    with pytest.raises(Refused) as e:
        notes.call("apply_foreign_advance_atomic", {"p_apply": payload, "p_journal_entry": None, "p_journal_lines": None})
    assert "was never issued" in str(e.value)


def test_the_annual_return_reads_a_foreign_debit_notes_lines_in_rupees(notes):
    note_id, _ = _issue(notes, "debit_note", 100_00, "2026-05-10", against=book.B_USD, rate=80)
    done = book._run(notes.dsn, f"INSERT INTO debit_note_lines (debit_note_id, description, hsn_sac, unit, quantity, rate_paise, gst_rate_bps, taxable_amount_paise, line_total_paise) "
                                f"VALUES ('{note_id}', 'Steel', '7213', 'KGS', 1, 10000, 0, 10000, 10000)")
    assert done.returncode == 0, done.stderr
    said = book._scalar(notes.dsn, f"SELECT public.gstr9_inward_by_code('{book.FIRM}', '{book.CLIENT}', '2026-04-01', '2027-03-31', NULL, true)::text")
    assert "-800000" in said.replace(" ", ""), said[:600]


def test_the_two_files_run_twice_and_the_way_back_refuses_once_a_note_abroad_is_on_record(notes):
    # Migrations 1007, 1008 and 1009 stand on this one, so they are taken off first, the newest first, and put back last.
    def later(number, way):
        return next(p for p in MIGRATIONS.glob(f"{number}_*.sql") if p.name.endswith("_rollback.sql") is way)

    def run(*paths):
        for path in paths:
            done = book._file(notes.dsn, path)
            assert done.returncode == 0, done.stderr[:400]
    off, back = [later(n, True) for n in (1009, 1008, 1007)], [later(n, False) for n in (1007, 1008, 1009)]
    run(*off, MIGRATION, *back)
    _issue(notes, "credit_note", 100_00, "2026-05-10", against=INVOICE, rate=82)
    kept = book._file(notes.dsn, ROLLBACK)
    assert kept.returncode != 0 and "foreign currency" in kept.stderr
    book._run(notes.dsn, "DELETE FROM credit_note_allocations; UPDATE client_sales_invoices SET credited_paise = 0, credited_txn = 0, status = 'issued'")
    book._run(notes.dsn, "ALTER TABLE credit_notes DISABLE TRIGGER USER; DELETE FROM credit_notes; ALTER TABLE credit_notes ENABLE TRIGGER USER")
    run(*off, ROLLBACK, ROLLBACK, MIGRATION, MIGRATION, *back)
    assert _receive(notes) and _owed(notes, "receipt", "2026-05-31") is not None


# ── issuing: one transaction, once, and never more than was charged ────────────────────────────────

def _untouched(live, note_id, invoice=INVOICE):  # noqa: F811
    """The three things an issue writes, in one row: the document's figures, the entries of the note, the applications of it."""
    return book._json(live.dsn, f"""SELECT json_build_object('credited', i.credited_paise, 'credited_txn', i.credited_txn, 'status', i.status,
        'entries', (SELECT count(*) FROM journal_entries e WHERE e.source_id = '{note_id}'), 'applied', (SELECT count(*) FROM credit_note_allocations a WHERE a.credit_note_id = '{note_id}'),
        'note', (SELECT n.status FROM credit_notes n WHERE n.id = '{note_id}'), 'fx', (SELECT count(*) FROM fx_adjustments f WHERE f.document_id = '{note_id}'))::text
        FROM client_sales_invoices i WHERE i.id = '{invoice}'""")


def test_a_note_is_issued_once_however_often_it_is_asked_for(notes):
    """Two clicks, two tabs, or a request sent again: the second reads a draft too, waits for the first, and finds it issued. Nothing is counted twice."""
    from fastapi import HTTPException
    kind, note_id = _draft(notes, "credit_note", 200_00, "2026-05-10", basis="own_day_rate", books_rate=85, against=INVOICE, rate=82)
    as_read = next(dict(r) for r in notes.fresh().twin.rows("credit_notes") if r["id"] == note_id)
    _issue_draft(notes, kind, note_id, as_read)
    once = _untouched(notes, note_id)
    assert once == {"credited": 200_00 * 82, "credited_txn": 200_00, "status": "partially_paid", "entries": 1, "applied": 1, "note": "issued", "fx": 1}
    with pytest.raises(HTTPException) as again:
        _issue_draft(notes, kind, note_id, as_read)
    assert again.value.status_code == 409 and "not a draft any more" in again.value.detail and _untouched(notes, note_id) == once


def test_two_notes_cannot_together_take_back_more_than_was_charged(notes, monkeypatch):
    """The second was worked out before the first was issued. The function counts the notes on the invoice under its lock, so it is worked out again and refused in words."""
    from fastapi import HTTPException
    from services import note_settlement_service
    first, second = (_draft(notes, "credit_note", 600_00, "2026-05-10", against=INVOICE, rate=82) for _ in range(2))
    real, done = note_settlement_service.work_out, []

    def overtaken(db, kind, note, **scope):  # noqa: F811
        out = real(notes.fresh().twin, kind, note, **scope)
        if note["id"] == second[1] and not done:
            done.append(True)
            _issue_draft(notes, *first)
        return out
    monkeypatch.setattr(note_settlement_service, "work_out", overtaken)
    with pytest.raises(HTTPException) as refused:
        _issue_draft(notes, *second)
    assert refused.value.status_code == 422, refused.value.detail
    assert _untouched(notes, second[1]) == {"credited": 600_00 * 82, "credited_txn": 600_00, "status": "partially_paid", "entries": 0, "applied": 0, "note": "draft", "fx": 0}


def test_the_cap_holds_in_the_function_itself(notes):
    """What the service would refuse in words is refused by the database too, whoever calls it: here the caller says exactly what the invoice shows."""
    from services import note_kinds, note_settlement_service
    paid = _issue(notes, "credit_note", 600_00, "2026-05-10", against=INVOICE, rate=82)
    kind, note_id = _draft(notes, "credit_note", 600_00, "2026-05-11", against=INVOICE, rate=82)
    twin = notes.fresh().twin
    note = next(r for r in twin.rows("credit_notes") if r["id"] == note_id)
    document = next(r for r in twin.rows("client_sales_invoices") if r["id"] == INVOICE)
    from services.note_settlement_service import of_a_note
    moves = of_a_note(note, document, lowers=True, is_bill=False)
    settled = note_settlement_service.Settled(note_kinds.CREDIT_NOTE, moves, document, {})
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-05-11", "reference_no": note["credit_note_no"], "is_posted": True, "source_type": "credit_note",
             "source_id": note_id, "entry_type": "Journal"}
    with pytest.raises(Refused) as refused:
        notes.call("issue_note_atomic", {"p_note": note_settlement_service._payload(kind, note, settled), "p_entry": entry, "p_lines": []})
    assert "come to more than it charged" in str(refused.value) and paid[0] != note_id
    assert _untouched(notes, note_id)["note"] == "draft"


def test_a_year_that_is_closed_refuses_the_whole_issue(notes):
    """The ledger's own refusal, raised after the invoice was moved inside the transaction: the invoice, the application and the note are as they were."""
    from fastapi import HTTPException
    kind, note_id = _draft(notes, "credit_note", 200_00, "2026-05-10", against=INVOICE, rate=82)
    was = _untouched(notes, note_id)
    done = book._run(notes.dsn, f"INSERT INTO client_year_locks (firm_id, client_id, financial_year, locked_by) VALUES ('{book.FIRM}', '{book.CLIENT}', '2026-27', '{book.USER}')")
    assert done.returncode == 0, done.stderr
    with pytest.raises(HTTPException):
        _issue_draft(notes, kind, note_id)
    assert _untouched(notes, note_id) == was and was["note"] == "draft"


@pytest.mark.parametrize("change", [{"entry_date": "2026-05-11"}, {"reference_no": "SOMETHING-ELSE"}, {"source_type": "debit_note"}, {"is_posted": False}])
def test_the_entry_is_the_notes_own(notes, change):
    from services import note_kinds, note_settlement_service
    kind, note_id = _draft(notes, "credit_note", 200_00, "2026-05-10", against=INVOICE, rate=82)
    twin = notes.fresh().twin
    note = next(r for r in twin.rows("credit_notes") if r["id"] == note_id)
    settled = note_settlement_service.work_out(twin, note_kinds.CREDIT_NOTE, note, firm_id=book.FIRM, client_id=book.CLIENT)
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-05-10", "reference_no": note["credit_note_no"], "is_posted": True, "source_type": "credit_note",
             "source_id": note_id, "entry_type": "Journal"} | change
    with pytest.raises(Refused) as refused:
        notes.call("issue_note_atomic", {"p_note": note_settlement_service._payload(kind, note, settled), "p_entry": entry, "p_lines": []})
    assert "not the posted entry of this note" in str(refused.value) and _untouched(notes, note_id)["note"] == "draft"


@pytest.mark.parametrize("kind_name", list(AGAINST))
def test_a_note_in_rupees_is_issued_by_the_same_function(notes, kind_name):
    """All four, against a document in rupees: the document moves by the note's own total, the note keeps no figure of another currency, and the person is on the record."""
    from services.note_kinds import KINDS
    kind, document = KINDS[kind_name], str(uuid.uuid4())
    party_col, party = ("vendor_id", book.VENDOR) if kind.is_bill else ("customer_id", CUSTOMER)
    total = {"total_paise": 1_000_00} | ({"net_payable_paise": 1_000_00} if kind.is_bill else {})
    row = {"id": document, "firm_id": book.FIRM, "client_id": book.CLIENT, party_col: party, kind.document_no: "DOC-R", ("bill_date" if kind.is_bill else "invoice_date"): "2026-05-01",
           "status": "received" if kind.is_bill else "issued"} | total
    done = book._run(notes.dsn, f"INSERT INTO {kind.document_table} ({', '.join(row)}) VALUES ({', '.join(_sql(v) for v in row.values())})")
    assert done.returncode == 0, done.stderr
    note_id, moves = _issue(notes, kind_name, 300_00, "2026-05-10", against=document)
    note, moved = _row(notes, kind.table, note_id), _row(notes, kind.document_table, document)
    assert (note["status"], note["applied_paise"], note["applied_txn"], note["party_paise"]) == ("issued", 300_00, 0, None) and note["journal_entry_id"]
    assert moved[kind.moves_paise] == 300_00 and moved["outstanding_paise"] == (700_00 if kind.lowers else 1_300_00) and moves.exchange_paise == 0
    seen = book._json(notes.dsn, "SELECT COALESCE(json_agg(json_build_object('id', entity_id, 'email', actor_email)), '[]')::text FROM audit_log WHERE action = 'update' "
                                 f"AND entity_id IN ('{note_id}', '{document}')")
    # Three of the four note tables have no audit trigger (`tests/fixtures/tables_without_an_audit_trigger.txt`): the route's own record is theirs.
    assert {row["id"] for row in seen} == ({note_id, document} if kind_name == "credit_note" else {document}) and all(row["email"] for row in seen), seen


def test_only_the_server_may_issue_a_note(notes):
    who = book._json(notes.dsn, "SELECT json_object_agg(r, has_function_privilege(r, 'public.issue_note_atomic(jsonb, jsonb, jsonb)', 'EXECUTE'))::text "
                                "FROM unnest(ARRAY['anon','authenticated','service_role']) r")
    assert who == {"anon": False, "authenticated": False, "service_role": True}


# ── the two older locks on an issued document, which 1006 widened ─────────────────────────────────

def test_the_settlement_lock_names_the_new_amounts_beside_every_old_one(notes):
    """Migration 544's triggers refuse a signed-in change of a settlement column. Each still names what it named, and the amounts in the document's own currency."""
    from tests import test_544_the_settlement_status_and_journal_link_of_a_document_are_written_by_the_api_only_and_a_signed_in_session_cannot_change_them_pg as older
    new = {"client_sales_invoices": {"credited_txn", "debit_note_txn"}, "purchase_bills": {"debited_txn", "credit_note_txn"}}
    for table, watched in older.WATCHED.items():
        says = book._scalar(notes.dsn, f"SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid = 'public.{table}'::regclass AND tgname = '{older.TRIGGER}'")
        listed = set(says.split("UPDATE OF ")[1].split(" ON ")[0].split(", "))
        told = set(says.split("settlement('")[1].split("'")[0].split(","))
        assert listed == told == set(watched) | new.get(table, {"applied_txn", "party_paise"}), (table, says)


@pytest.mark.parametrize("table, kind", [("credit_notes", "credit_note"), ("debit_notes", "debit_note")])
def test_what_is_left_of_a_note_is_not_read_as_an_edit_of_it(notes, table, kind):
    """`left_paise` is generated, so it is empty in a BEFORE trigger, and migration 541's lock on an issued document read that as a change: no signed-in correction of the
    note's own words would have passed it. The write itself is given back here (migration 563 took it), because this is the second lock."""
    from tests._signed_in_document_writes import give_the_signed_in_writes_back
    note_id, _ = _issue(notes, kind, 100_00, "2026-05-10", against=AGAINST[kind][0], rate=AGAINST[kind][1])
    give_the_signed_in_writes_back(notes.dsn)
    member = book._scalar(notes.dsn, f"SELECT auth_user_id FROM users WHERE id = '{book.USER}'")

    def signed_in(change):
        return book._run(notes.dsn, f"""BEGIN; SET LOCAL ROLE authenticated; SELECT set_config('request.jwt.claims', '{{"sub": "{member}", "role": "authenticated"}}', true);
                                        UPDATE {table} SET {change} WHERE id = '{note_id}'; COMMIT;""")
    soft = signed_in("notes = 'as agreed on the telephone'")
    assert soft.returncode == 0, soft.stderr
    for hard in ("total_paise = 1", "exchange_rate = 1"):
        refused = signed_in(hard)
        assert refused.returncode != 0 and "can no longer be edited" in refused.stderr, refused.stderr
