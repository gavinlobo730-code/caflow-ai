"""Migration 955 on a real database: an advance in a foreign currency is put against the bill or invoice recorded after it (POST-A-957).

Before it, `reallocate` refused anything foreign and said to reverse the payment and record it again, so an advance stayed idle beside a bill it had paid.

THE SERVICES THEMSELVES RUN HERE. `_Live` answers their reads from an in-memory copy of the real tables, taken afresh for every service call, and hands each
ledger call to the real function over psql, so what is asserted is what the product prepares and what the database makes of it: the payment and the receipt by the
functions that record them, the application by `foreign_advance_service.apply`, and its undoing by `reversal_service`.

THE TIE THAT MATTERS is asked after every step: the control ledger's balance for the party (`party_ledger_as_at`), the statement the product prints
(`build_statement`, replayed) and the statement's opening asked of the database (`party_opening_position`) are one figure on every day.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("955_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("955_*_rollback.sql"))
LATER = next(p for p in MIGRATIONS.glob("1006_*.sql") if not p.name.endswith("_rollback.sql"))
LATER_ROLLBACK = next(MIGRATIONS.glob("1006_*_rollback.sql"))
LAST = next(p for p in MIGRATIONS.glob("1007_*.sql") if not p.name.endswith("_rollback.sql"))
LAST_ROLLBACK = next(MIGRATIONS.glob("1007_*_rollback.sql"))
#: What was built on top of 1007 and is taken off before it, the newest first.
NEWER_ROLLBACKS = [next(MIGRATIONS.glob(f"{n}_*_rollback.sql")) for n in (1009, 1008)]
NEWER = [next(p for p in MIGRATIONS.glob(f"{n}_*.sql") if not p.name.endswith("_rollback.sql")) for n in (1008, 1009)]
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

ACTOR = {"id": book.USER, "auth_user_id": book.AUTH, "email": "p784@test.in", "firm_id": book.FIRM, "role": "Partner"}
CUSTOMER, AR_ACC, INVOICE, INVOICE_2 = (str(uuid.uuid4()) for _ in range(4))
#: what the services read; everything else they ask for is not there
COPIED = ("firms", "clients", "vendors", "customers", "chart_of_accounts", "purchase_bills", "client_sales_invoices", "purchase_payments", "receipts",
          "purchase_payment_allocations", "receipt_allocations", "journal_entries", "journal_lines", "fx_adjustments", "debit_notes", "purchase_credit_notes", "credit_notes",
          "sales_debit_notes", "credit_note_allocations", "debit_note_allocations", "sales_debit_note_allocations", "purchase_credit_note_allocations", "carried_over_voucher_parties", "party_refunds", "party_refund_lines")
ARGUMENTS = {"settle_payment_atomic": ("p_payment", "p_journal_entry", "p_journal_lines", "p_allocations"),
             "settle_receipt_atomic": ("p_receipt", "p_journal_entry", "p_journal_lines", "p_allocations"),
             "apply_foreign_advance_atomic": ("p_apply", "p_journal_entry", "p_journal_lines"), "post_journal_atomic": ("p_entry", "p_lines"),
             "issue_note_atomic": ("p_note", "p_entry", "p_lines"), "refund_party_credit_atomic": ("p_refund", "p_journal_entry", "p_journal_lines"),
             "reverse_party_refund_atomic": ("p_undo", "p_journal_entry", "p_journal_lines"), "take_back_application_atomic": ("p_undo", "p_journal_entry", "p_journal_lines"),
             "reverse_settlement_atomic": ("p_undo", "p_journal_entry", "p_journal_lines", "p_exchange"), "reallocate_settlement_atomic": ("p_move", "p_allocations")}


class Refused(Exception):
    """What the client raises for a refusal of the database: its state and its words."""

    def __init__(self, stderr: str):
        self.code = stderr.split("ERROR:", 1)[-1].split(":", 1)[0].strip()
        super().__init__(stderr)


class _Live:
    """The services' database: reads from a copy of the real tables, calls to the ledger's functions over psql, and every other write into the copy AND the
    real row where the reversal needs it (a status, a voided allocation)."""

    def __init__(self, dsn):
        self.dsn = dsn
        self.fresh()

    def fresh(self):
        from tests.e2e_harness import FakeDB
        self.twin = FakeDB()
        there = set(book._json(self.dsn, "SELECT json_agg(table_name)::text FROM information_schema.tables WHERE table_schema = 'public'"))
        for table in (t for t in COPIED if t in there):                       # a test takes a later migration off to run an older file again
            for row in book._json(self.dsn, f"SELECT COALESCE(json_agg(row_to_json(t)), '[]')::text FROM public.{table} t"):
                self.twin.seed(table, row)
        for account in self.twin.rows("chart_of_accounts"):
            account["system_key"] = account.get("system_account_key")
        self.twin.seed("currencies", {"code": "USD", "symbol": "$", "display_name": "US Dollar", "minor_unit": 2, "is_active": True})
        return self

    def call(self, fn, params):
        j = lambda x: "NULL" if x is None else "'" + json.dumps(x, default=str).replace("'", "''") + "'::jsonb"          # noqa: E731
        done = book._run(self.dsn, f"SELECT to_jsonb(public.{fn}({', '.join(j(params[a]) for a in ARGUMENTS[fn])}))::text;", scalar=True)
        if done.returncode:
            raise Refused(done.stderr)
        return json.loads(done.stdout)


@pytest.fixture
def live(db, monkeypatch):  # noqa: F811
    from core import db_provider
    from services import foreign_advance_service, party_refund_service, purchase_payment_service, receipt_service, reversal_service, settlement_door, tds_register_service
    from services import phase2_journal_service as phase2_journal
    from services.phase2_journal_service import phase2_journal_service
    from services.period_validation_service import period_validation_service
    book._run(db, f"""
      UPDATE firms SET multi_currency_entitled = true WHERE id = '{book.FIRM}';
      UPDATE clients SET multi_currency_enabled = true, functional_currency = 'INR' WHERE id = '{book.CLIENT}';
      INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, system_account_key) VALUES
        ('{AR_ACC}','{book.FIRM}','{book.CLIENT}','AR-1','Trade Receivables','Asset','ar');
      UPDATE chart_of_accounts SET system_account_key = 'ap' WHERE id = '{book.AP_ACC}';
      UPDATE chart_of_accounts SET system_account_key = 'fx_realized' WHERE id = '{book.FX_ACC}';
      INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}','{book.FIRM}','{book.CLIENT}','955 Buyer');
      INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, status, txn_currency, exchange_rate, txn_total, paid_txn) VALUES
        ('{INVOICE}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','EXP-1','2026-04-20',8200000,'issued','USD',82,100000,0),
        ('{INVOICE_2}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','EXP-2','2026-04-25',4100000,'issued','USD',82,50000,0);
    """)
    # The documents above were typed into their tables, so their own entries are too: the tie is to the ledger.
    for ref, on, dr, cr, source, sid, paise in (("USD-1", "2026-04-01", book.BANK_ACC, book.AP_ACC, "purchase_bill", book.B_USD, 80_000_00),
                                                 ("EXP-1", "2026-04-20", AR_ACC, book.BANK_ACC, "sales_invoice", INVOICE, 82_000_00),
                                                 ("EXP-2", "2026-04-25", AR_ACC, book.BANK_ACC, "sales_invoice", INVOICE_2, 41_000_00)):
        entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": on, "reference_no": ref, "narration": ref, "entry_type": "Journal", "is_posted": True,
                 "status": "posted", "source_type": source, "source_id": sid}
        lines = [{"account_id": dr, "debit_paise": paise, "credit_paise": 0}, {"account_id": cr, "debit_paise": 0, "credit_paise": paise}]
        assert book._run(db, f"SELECT public.post_journal_atomic('{json.dumps(entry)}'::jsonb, '{json.dumps(lines)}'::jsonb);").returncode == 0
    book._run(db, f"UPDATE purchase_bills SET deleted_at = now() WHERE vendor_id = '{book.VENDOR}' AND id <> '{book.B_USD}'")
    it = _Live(db)
    monkeypatch.setenv("MULTI_CURRENCY_ENABLED", "true")
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: None)

    class _Answer:
        def __init__(self, data):
            self.data = data

        def execute(self):
            return self
    rpc = lambda _db, fn, params, *, firm_id, client_id: _Answer(it.call(fn, params))          # noqa: E731
    for module in (foreign_advance_service, party_refund_service, purchase_payment_service, receipt_service, settlement_door):
        monkeypatch.setattr(module, "ledger_rpc", rpc)
    monkeypatch.setattr(purchase_payment_service, "_assert_the_clients_year_is_open", lambda *a: None)
    monkeypatch.setattr(period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(receipt_service, "_assert_open_where_a_receipt_feeds_a_return", lambda *a, **k: None)
    monkeypatch.setattr(tds_register_service, "sync_for_payment", lambda *a, **k: {})
    monkeypatch.setattr(foreign_advance_service, "ist_today", lambda: __import__("datetime").date(2026, 6, 30))
    monkeypatch.setattr(party_refund_service, "ist_today", lambda: __import__("datetime").date(2026, 6, 30))
    monkeypatch.setattr(phase2_journal, "ledger_rpc", rpc)

    def create_journal(**k):
        """The kernel's posting, as the database gets it: a note's issue through its own function, everything else through the ledger's."""
        entry = {"is_posted": True} | {x: k[x] for x in ("firm_id", "client_id", "entry_date", "reference_no", "narration", "entry_type", "is_posted", "created_by", "reversal_of",
                                                         "source_type", "source_id") if k.get(x) is not None} | {"status": "posted"}
        if k.get("issues_note"):
            return phase2_journal_service._issue_the_note(k["db"], k["issues_note"], entry, k["lines"], firm_id=k["firm_id"], client_id=k["client_id"])
        return it.call("post_journal_atomic", {"p_entry": entry, "p_lines": k["lines"]})
    monkeypatch.setattr(phase2_journal_service, "_create_journal", create_journal)
    it.reversal = reversal_service
    return it


def _pay(live, *, amount=1_000_00, rate="84", on="2026-03-20"):
    from services import purchase_payment_service as service
    return service.create_payment_core(book.FIRM, {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": on, "currency": "USD", "amount_paise": amount,
                                                   "exchange_rate": rate}, ACTOR, live.fresh().twin)


def _receive(live, *, amount=1_000_00, rate="80", on="2026-04-10"):
    from services import receipt_service as service
    return service.create_foreign_receipt(book.FIRM, {"client_id": book.CLIENT, "customer_id": CUSTOMER, "receipt_date": on, "currency": "USD", "amount_paise": amount,
                                                      "exchange_rate": rate, "payment_mode": "bank", "allocations": []}, ACTOR, live.fresh().twin)


def _apply(live, kind, paid_id, to, on=None):
    from services import foreign_advance_service as service
    return service.apply(live.fresh().twin, book.FIRM, service.SIDES[kind], paid_id, [{"document_id": d, "amount": a} for d, a in to], on, ACTOR)


def _open_on(live, kind, on) -> int:
    """The same position document by document (migration 1017): what each invoice or bill still owed that day, less what the party held against none and what a journal
    put on their account."""
    vendor = kind == "payment"
    party, named, lowers = (book.VENDOR, "vendor", "jl.debit_paise - jl.credit_paise") if vendor else (CUSTOMER, "customer", "jl.credit_paise - jl.debit_paise")
    documents, paid, noted = ("purchase_bills", "purchase_payments", "debit_notes") if vendor else ("client_sales_invoices", "receipts", "credit_notes")
    asked = f"'{book.FIRM}', '{book.CLIENT}', '{named}', '{on}'"
    from tests.open_on_a_day_twin import open_on_a_day
    today = book._scalar(live.dsn, "SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date::text")
    assert open_on_a_day(live.fresh().twin.rows, book.FIRM, book.CLIENT, named, on, today) == book._json(live.dsn, f"SELECT public.open_on_a_day({asked})::text"), (kind, on)
    return int(book._scalar(live.dsn, f"""
        SELECT (SELECT COALESCE(sum(o.owed_paise), 0) FROM public.documents_open_on({asked}) o JOIN public.{documents} d ON d.id = o.document_id WHERE d.{named}_id = '{party}')
             - (SELECT COALESCE(sum(c.left_paise), 0) FROM public.credits_open_on({asked}) c
                 WHERE EXISTS (SELECT 1 FROM public.{paid} p WHERE p.id = c.document_id AND p.{named}_id = '{party}')
                    OR EXISTS (SELECT 1 FROM public.{noted} n WHERE n.id = c.document_id AND n.{named}_id = '{party}'))
             - (SELECT COALESCE(sum({lowers}), 0) FROM public.journal_lines jl JOIN public.journal_entries je ON je.id = jl.journal_entry_id
                 WHERE jl.{named}_id = '{party}' AND jl.settles_invoice_id IS NULL AND jl.settles_bill_id IS NULL AND je.source_type IN ('manual', 'gst_tds')
                   AND je.client_id = '{book.CLIENT}' AND je.is_posted AND je.deleted_at IS NULL AND je.entry_date <= '{on}')"""))


def _owed(live, kind, on):
    """What the party owes or is owed at the end of that day, asked five ways that must agree."""
    from services.customer_statement_service import customer_statement_service
    from services.vendor_statement_service import vendor_statement_service
    party, account, service, sign = ((book.VENDOR, book.AP_ACC, vendor_statement_service, -1) if kind == "payment"
                                     else (CUSTOMER, AR_ACC, customer_statement_service, 1))
    ledger = sum(sign * (r["debit_paise"] - r["credit_paise"]) for r in book._json(
        live.dsn, f"SELECT public.party_ledger_as_at('{book.FIRM}', '{book.CLIENT}', '{account}', '{on}')::text")["rows"] if r["party_id"] == party)
    # The database's own answer through the service the related party note asks, and the same service with no database to ask (it replays the documents).
    asked = SimpleNamespace(rpc=lambda name, a: SimpleNamespace(execute=lambda: SimpleNamespace(data=book._json(
        live.dsn, f"SELECT public.{name}('{a['p_firm']}', '{a['p_client']}', '{a['p_party']}', '{a['p_kind']}', '{a['p_before']}')::text"))))
    opening, replayed = (service.owed_at(books, book.FIRM, book.CLIENT, party, date.fromisoformat(on)) for books in (asked, live.fresh().twin))
    printed = service.generate(live.fresh().twin, book.FIRM, book.CLIENT, party, "2026-03-01", on)
    assert ledger == opening == replayed == printed["closing_balance_paise"], (kind, on, ledger, opening, replayed, printed["closing_balance_paise"])
    assert _open_on(live, kind, on) == ledger, (kind, on, "document by document", _open_on(live, kind, on), "the ledger", ledger)
    return ledger


def test_an_advance_to_a_supplier_settles_the_bill_and_leaves_the_exchange_difference_on_the_day_it_was_applied(live):
    paid = _pay(live)                                                                # 1,000 USD at 84, before a bill booked at 80
    assert _owed(live, "payment", "2026-03-31") == -84_000_00 and _owed(live, "payment", "2026-04-30") == -4_000_00
    out = _apply(live, "payment", paid["id"], [(book.B_USD, 1_000_00)], "2026-05-02")
    assert (out["difference_paise"], out["left_after"], out["carried_after_paise"]) == (-4_000_00, 0, 0) and "exchange loss" in out["why"]
    assert book._bill(live.dsn, book.B_USD) == {"status": "paid", "paid_paise": 80_000_00, "paid_txn": 1_000_00}
    # March and April are as they were; the difference is May's.
    assert [_owed(live, "payment", d) for d in ("2026-03-31", "2026-04-30", "2026-05-01", "2026-05-02")] == [-84_000_00, -4_000_00, -4_000_00, 0]
    fx = book._json(live.dsn, "SELECT json_agg(json_build_object('kind', kind, 'of', document_type, 'paise', base_delta_paise, 'entry', journal_entry_id))::text FROM fx_adjustments")
    assert fx == [{"kind": "realized", "of": "purchase_payment_allocation", "paise": -4_000_00, "entry": out["journal_entry_id"]}]


def test_an_advance_from_a_customer_is_a_gain_where_it_was_carried_above_nothing_else_moves(live):
    got = _receive(live, rate="85")
    out = _apply(live, "receipt", got["id"], [(INVOICE, 600_00)], "2026-05-02")
    # 600 of 1,000 USD: carried at 51,000, booked at 49,200
    assert (out["difference_paise"], out["left_after"], out["carried_after_paise"]) == (1_800_00, 400_00, 34_000_00)
    row = book._json(live.dsn, f"SELECT row_to_json(i)::text FROM client_sales_invoices i WHERE id = '{INVOICE}'")
    assert (row["status"], row["paid_paise"], row["paid_txn"]) == ("partially_paid", 49_200_00, 600_00)
    assert _owed(live, "receipt", "2026-05-01") == 82_000_00 + 41_000_00 - 85_000_00 and _owed(live, "receipt", "2026-05-02") == 1_23_000_00 - 85_000_00 + 1_800_00
    # More of the same receipt goes to the SAME invoice on a later day, and the rest to another: the last of it takes the last of the rupees.
    again = _apply(live, "receipt", got["id"], [(INVOICE, 100_00), (INVOICE_2, 300_00)], "2026-05-09")
    assert (again["left_after"], again["carried_after_paise"], again["difference_paise"]) == (0, 0, 34_000_00 - 400_00 * 82)
    assert _owed(live, "receipt", "2026-05-09") == 1_23_000_00 - 1_000_00 * 82
    assert book._scalar(live.dsn, f"SELECT allocated_paise FROM receipts WHERE id = '{got['id']}'") == str(1_000_00 * 82)


def test_two_differences_that_cancel_are_both_recorded(live):
    book._run(live.dsn, f"UPDATE client_sales_invoices SET exchange_rate = 86, total_paise = 4300000 WHERE id = '{INVOICE_2}'")
    got = _receive(live, rate="84")
    out = _apply(live, "receipt", got["id"], [(INVOICE, 500_00), (INVOICE_2, 500_00)], "2026-05-02")
    assert out["difference_paise"] == 0 and sorted(ln["difference_paise"] for ln in out["lines"]) == [-1_000_00, 1_000_00] and out["journal_entry_id"]
    assert book._scalar(live.dsn, "SELECT count(*) FROM fx_adjustments WHERE document_type = 'receipt_allocation'") == "2"


def test_no_difference_posts_no_entry(live):
    got = _receive(live, rate="82")
    before = book._counts(live.dsn)["entries"]
    out = _apply(live, "receipt", got["id"], [(INVOICE, 1_000_00)], "2026-05-02")
    assert out["journal_entry_id"] is None and out["difference_paise"] == 0 and book._counts(live.dsn)["entries"] == before
    assert _owed(live, "receipt", "2026-05-02") == 41_000_00


@pytest.mark.parametrize("kind", ["payment", "receipt"])
def test_reversing_it_undoes_the_application_and_its_exchange_difference(live, kind):
    paid, to = (_pay(live), book.B_USD) if kind == "payment" else (_receive(live, rate="85"), INVOICE)
    _apply(live, kind, paid["id"], [(to, 700_00)], "2026-05-02")
    twin = live.fresh().twin
    undo = live.reversal.reverse_payment if kind == "payment" else live.reversal.reverse_receipt
    undo(twin, book.FIRM, paid["id"], "2026-05-20", created_by=book.USER)
    entries = book._json(live.dsn, "SELECT json_agg(json_build_object('ref', reference_no, 'on', entry_date, 'undone', is_reversed) ORDER BY entry_date, reference_no)::text "
                                   f"FROM journal_entries WHERE source_id = '{paid['id']}'")
    assert [e["on"] for e in entries] == [entries[0]["on"], "2026-05-02", "2026-05-20", "2026-05-20"] and [e["undone"] for e in entries[:2]] == [True, True]
    # The document is owed again, and the party stands where they stood without the payment.
    header = next(r for r in live.fresh().twin.rows("purchase_bills" if kind == "payment" else "client_sales_invoices") if r["id"] == to)
    assert (header["paid_paise"], header["paid_txn"]) == (0, 0)
    account, sign = (book.AP_ACC, -1) if kind == "payment" else (AR_ACC, 1)
    left = book._scalar(live.dsn, f"SELECT sum(debit_paise - credit_paise) FROM journal_lines WHERE account_id = '{account}'")
    assert sign * int(left) == (80_000_00 if kind == "payment" else 1_23_000_00)


def test_the_function_refuses_what_a_caller_got_wrong_and_writes_nothing(live):
    paid = _pay(live)
    from services import foreign_advance_service as service
    twin, side = live.fresh().twin, service.SIDES["payment"]
    row = service.paid_row(twin, book.FIRM, side, paid["id"])
    planned = service.plan(twin, book.FIRM, side, row, [{"document_id": book.B_USD, "amount": 500_00}], "2026-05-02")
    entry, lines = service._entry(twin, book.FIRM, side, row, planned, book.USER)
    right = service._payload(book.FIRM, side, row, planned, book.USER)
    before = book._counts(live.dsn)

    def refused(change=None, one=None, entry_=entry, lines_=lines):
        payload = right | (change or {})
        if one:
            payload = payload | {"allocations": [payload["allocations"][0] | one]}
        with pytest.raises(Refused) as e:
            live.call("apply_foreign_advance_atomic", {"p_apply": payload, "p_journal_entry": entry_, "p_journal_lines": lines_})
        assert book._counts(live.dsn) == before and book._bill(live.dsn, book.B_USD)["paid_txn"] == 0
        return e.value
    assert refused({"expect_left_txn": 1}).code == refused({"expect_unallocated_paise": 1}).code == refused(one={"expect_paid_txn": 5}).code == "VP001"
    assert "client" in str(refused({"client_id": book.OTHER_CLIENT}))
    assert "not a client of firm" in str(refused({"firm_id": book.OTHER_FIRM}))
    assert "is not an advance in EUR" in str(refused({"txn_currency": "EUR"}))
    assert "cannot be applied on" in str(refused({"applied_on": "2026-03-01"}))
    assert "cannot take this advance" in str(refused({"applied_on": "2026-03-25"}, entry_=entry | {"entry_date": "2026-03-25"}))
    assert "belongs to another party" in str(refused(one={"document_id": book.B_OTHER_VENDOR}))
    assert "is left of it" in str(refused(one={"txn": 1_000_01}))
    assert "is carried at" in str(refused(one={"advance_paise": 84_000_01}))
    assert "is carried at" in str(refused(one={"txn": 1_000_00}))                 # all the dollars and half the rupees
    assert "has no entry" in str(refused(entry_=None))
    assert "not of this client, this day" in str(refused(entry_=entry | {"entry_date": "2026-05-03"}))
    # The planner's own refusals are in a person's words, before the database is asked.
    for to, on, words in ([(book.B_USD, 1_000_01)], None, "is left of this payment"), ([(book.B_USD, 5)], "2026-03-01", "was made on"), ([(book.B_USD, 5)], "2026-03-25", "is dated"), \
            ([(book.B_USD, 5)], "2026-07-01", "has not come yet"), ([], None, "Say which of the bills"):
        with pytest.raises(HTTPException) as e:
            _apply(live, "payment", paid["id"], to, on)
        assert words in e.value.detail and "Nothing was changed" in e.value.detail, e.value.detail


def test_a_closed_year_takes_no_application_even_one_with_no_entry(live):
    got = _receive(live, rate="82")
    closed = book._run(live.dsn, f"INSERT INTO client_year_locks (firm_id, client_id, financial_year, reason) VALUES ('{book.FIRM}','{book.CLIENT}','2026-27','finalised');")
    assert closed.returncode == 0, closed.stderr
    with pytest.raises(HTTPException) as e:
        _apply(live, "receipt", got["id"], [(INVOICE, 1_000_00)], "2026-05-02")
    assert e.value.status_code == 422 and "FY 2026-27 is closed for this client" in e.value.detail and book._bill(live.dsn, book.B_USD)["paid_txn"] == 0


def test_trade_payables_at_a_date_take_the_bill_off_on_the_day_it_was_applied(live):
    paid = _pay(live)
    _apply(live, "payment", paid["id"], [(book.B_USD, 1_000_00)], "2026-05-02")
    asked = "ARRAY['2026-04-30','2026-05-02']::date[]"
    said = book._json(live.dsn, f"SELECT public.trade_payables_by_supplier_class('{book.FIRM}', '{book.CLIENT}', {asked})::text")
    assert [sum(said[d][k] for k in ("msme_paise", "others_paise", "unclassified_paise")) for d in ("2026-04-30", "2026-05-02")] == [81_000_00, 1_000_00]   # and one other supplier's 1,000


def test_who_may_call_it_and_the_two_files(live):
    who = book._json(live.dsn, "SELECT json_object_agg(r, has_function_privilege(r, 'public.apply_foreign_advance_atomic(jsonb, jsonb, jsonb)', 'EXECUTE'))::text "
                               "FROM unnest(ARRAY['anon','authenticated','service_role']) r")
    assert who == {"anon": False, "authenticated": False, "service_role": True}
    paid = _pay(live)
    # Migration 1006 widened this function to what is left of a note and put the same three columns on the notes' own tables, and 1007 to what was paid back, so both are
    # taken off first and put back last.
    assert all(book._file(live.dsn, f).returncode == 0 for f in (*NEWER_ROLLBACKS, LAST_ROLLBACK))
    assert book._file(live.dsn, LATER_ROLLBACK).returncode == 0
    assert book._file(live.dsn, MIGRATION).returncode == 0
    _apply(live, "payment", paid["id"], [(book.B_USD, 100_00)], "2026-05-02")
    kept = book._file(live.dsn, ROLLBACK)
    assert kept.returncode != 0 and "has been applied to a bill" in kept.stderr
    book._run(live.dsn, "DELETE FROM purchase_payment_allocations")
    assert book._file(live.dsn, ROLLBACK).returncode == 0
    assert book._scalar(live.dsn, "SELECT count(*) FROM information_schema.columns WHERE column_name IN ('applied_on','advance_paise','fx_entry_id') AND table_schema = 'public' "
                                  "AND table_name LIKE '%_allocations'") == "0"
    assert all(book._file(live.dsn, f).returncode == 0 for f in (MIGRATION, LATER, LAST, *NEWER))
