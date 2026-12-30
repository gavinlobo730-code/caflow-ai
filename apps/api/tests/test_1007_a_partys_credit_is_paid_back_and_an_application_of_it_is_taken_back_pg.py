"""Migration 1007 on a real database: a customer's or a supplier's credit is paid back, and an application of it is taken back (POST-A-969).

THE SERVICES THEMSELVES RUN HERE, on the bench migration 955's test built and migration 1006's added notes to: they read a copy of the real tables taken afresh for each call,
and every ledger call goes to the real function over psql.

THE TIE IS ASKED AFTER EVERY STEP, three ways that must agree on every day: the control ledger's balance for the party, the statement the product prints, and the statement's
opening as `party_opening_position` answers it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import (
    ACTOR, AR_ACC, CUSTOMER, INVOICE, INVOICE_2, Refused, _apply, _owed, _pay, _receive, live)  # noqa: F401  (live is the bench)
from tests.test_1006_a_note_is_in_the_currency_of_the_document_it_corrects_pg import _issue, _row, notes  # noqa: F401  (notes is the bench)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("1007_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("1007_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

#: kind of credit -> (whose, the party, the table, what `_owed` calls that side)
OF = {"receipt": ("customer", CUSTOMER, "receipts", "receipt"), "credit_note": ("customer", CUSTOMER, "credit_notes", "receipt"),
      "payment": ("supplier", book.VENDOR, "purchase_payments", "payment"), "debit_note": ("supplier", book.VENDOR, "debit_notes", "payment")}


def _refund(live, credits, *, rupees=None, on="2026-05-20", mode="bank"):  # noqa: F811
    from services import party_refund_service as service
    party, party_id, _table, _side = OF[credits[0][0]]
    return service.refund(live.fresh().twin, book.FIRM, book.CLIENT, party, party_id, [{"kind": k, "credit_id": i, "amount": a} for k, i, a in credits], refund_date=on,
                          rupees_paise=rupees, payment_mode=mode, bank_account_id=None, reference_no="UTR-9", notes=None, actor=ACTOR)


def _held(live, kind):  # noqa: F811
    from services import party_refund_service as service
    party, party_id, _table, _side = OF[kind]
    return service.held(live.fresh().twin, book.FIRM, book.CLIENT, party, party_id)


def _take_back(live, kind, allocation_id):  # noqa: F811
    from services import party_refund_service as service
    return service.take_back(live.fresh().twin, book.FIRM, kind, allocation_id, ACTOR)


def _undo(live, refund_id):  # noqa: F811
    from services import party_refund_service as service
    return service.undo_refund(live.fresh().twin, book.FIRM, refund_id, ACTOR)


def _credit(live, kind, *, minor=1_000_00):  # noqa: F811
    """One of each kind in USD, given in April or before with 1,000 left at 85 (84 for the payment). A note is against an invoice, or a bill, that was paid in full."""
    if kind == "receipt":
        return _receive(live, amount=minor, rate="85")["id"], 85
    if kind == "payment":
        return _pay(live, amount=minor)["id"], 84
    settled = str(uuid.uuid4())
    if kind == "credit_note":
        put, ends = (f"INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, status, txn_currency, exchange_rate, txn_total, paid_txn) "
                     f"VALUES ('{settled}','{book.FIRM}','{book.CLIENT}','{CUSTOMER}','EXP-3','2026-04-02',{minor * 85},'issued','USD',85,{minor},0)"), (AR_ACC, book.BANK_ACC)
    else:
        put, ends = (f"INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, total_paise, net_payable_paise, status, txn_currency, exchange_rate, txn_total, "
                     f"txn_net_payable, paid_txn) VALUES ('{settled}','{book.FIRM}','{book.CLIENT}','{book.VENDOR}','USD-3','2026-04-02',{minor * 85},{minor * 85},'received','USD',85,{minor},"
                     f"{minor},0)"), (book.BANK_ACC, book.AP_ACC)
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-04-02", "reference_no": "THIRD", "narration": "THIRD", "entry_type": "Journal", "is_posted": True,
             "status": "posted", "source_type": "sales_invoice" if kind == "credit_note" else "purchase_bill", "source_id": settled}
    lines = [{"account_id": a, "debit_paise": minor * 85 * d, "credit_paise": minor * 85 * (1 - d)} for a, d in zip(ends, (1, 0), strict=True)]
    done = book._run(live.dsn, f"{put}; SELECT public.post_journal_atomic('{json.dumps(entry)}'::jsonb, '{json.dumps(lines)}'::jsonb);")
    assert done.returncode == 0, done.stderr
    money, by = ("receipt", _receive(live, amount=minor, rate="85", on="2026-04-05")) if kind == "credit_note" else ("payment", _pay(live, amount=minor, rate="85", on="2026-04-03"))
    _apply(live, money, by["id"], [(settled, minor)], "2026-04-06")
    note_id, _moves = _issue(live, kind, minor, "2026-04-12", against=settled, rate=85)
    return note_id, 85


# ── paid back ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", list(OF))
def test_paying_it_back_moves_the_credit_the_bank_and_the_partys_account_and_the_gap_is_an_exchange_difference(notes, kind):  # noqa: F811
    credit, carried = _credit(notes, kind)
    party, _party_id, table, side = OF[kind]
    before, counted = _owed(notes, side, "2026-05-19"), book._counts(notes.dsn)["entries"]
    out = _refund(notes, [(kind, credit, 400_00)], rupees=33_600_00)                              # 400 of it, for Rs 33,600: at 84
    gain = (400 * carried - 33_600) * 100 * (1 if party == "customer" else -1)
    assert (out["amount"], out["carried_paise"], out["rupees_paise"], out["exchange_rate"], out["difference_paise"]) == (400_00, 400_00 * carried, 33_600_00, "84.00", gain)
    # What the customer owes goes up by what the credit was carried at, and so does what the supplier is owed.
    assert _owed(notes, side, "2026-05-19") == before and _owed(notes, side, "2026-05-20") - before == 400_00 * carried
    row = _row(notes, table, credit)
    if kind in ("receipt", "payment"):
        assert (row["refunded_paise"], row["refunded_txn"], row["unallocated_paise"]) == (400_00 * carried, 400_00, 600_00 * carried)
    else:
        assert (row["applied_paise"], row["applied_txn"], row["left_paise"]) == (400_00 * carried, 400_00, 600_00 * carried)
    kept = _row(notes, "party_refunds", out["id"])
    assert (kept["refund_no"], kept["amount_paise"], kept["carried_paise"], kept["txn_amount"], kept["is_reversed"]) == ("RFND-2627-0001", 33_600_00, 400_00 * carried, 400_00, False)
    lines = book._json(notes.dsn, "SELECT json_agg(json_build_object('account', account_id, 'paise', debit_paise - credit_paise, 'usd', COALESCE(txn_debit, 0) - COALESCE(txn_credit, 0), "
                                  f"'names', COALESCE(customer_id, vendor_id)) ORDER BY line_order)::text FROM journal_lines WHERE journal_entry_id = '{out['journal_entry_id']}'")
    way = 1 if party == "customer" else -1
    account = AR_ACC if party == "customer" else book.AP_ACC
    assert lines[0] == {"account": account, "paise": way * 400_00 * carried, "usd": way * 400_00, "names": OF[kind][1]}
    assert (lines[1]["paise"], lines[1]["usd"], lines[1]["names"]) == (-way * 33_600_00, -way * 400_00, None)
    assert [(ln["account"], ln["paise"]) for ln in lines[2:]] == ([(book.FX_ACC, -gain)] if gain else [])
    fx = book._json(notes.dsn, f"SELECT COALESCE(json_agg(base_delta_paise), '[]')::text FROM fx_adjustments WHERE document_type = 'party_refund' AND document_id = '{out['id']}'")
    assert fx == ([gain] if gain else []) and book._counts(notes.dsn)["entries"] == counted + 1
    # What is left says so, and the last of the money takes the last of the rupees.
    left, = [c for c in _held(notes, kind)["credits"] if c["id"] == credit]
    assert (left["left"], left["carried_paise"]) == (600_00, 600_00 * carried)
    _refund(notes, [(kind, credit, 600_00)], rupees=50_000_00, on="2026-05-21")
    assert credit not in [c["id"] for c in _held(notes, kind)["credits"]] and _owed(notes, side, "2026-05-21") - before == 1_000_00 * carried


def test_the_statement_shows_the_refund_in_its_own_currency_whichever_way_it_is_asked(live):  # noqa: F811
    from services.customer_statement_service import customer_statement_service as service
    got = _receive(live, rate="85")
    _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    twin = live.fresh().twin
    printed = service.generate(twin, book.FIRM, book.CLIENT, CUSTOMER, "2026-05-01", "2026-05-31")
    line, = printed["transactions"]
    assert (line["date"], line["debit_paise"], line["txn_currency"], line["txn_amount"]) == ("2026-05-20", 34_000_00, "USD", 400_00)
    assert "Refund of receipt" in line["particulars"]
    replayed = {c["currency"]: (c.get("outstanding_foreign_minor"), c["outstanding_base_paise"]) for c in printed["outstanding_by_currency"]}
    asked = {c["currency"]: (c["foreign_minor"], c["base_paise"]) for c in book._json(
        live.dsn, f"SELECT public.party_opening_position('{book.FIRM}', '{book.CLIENT}', '{CUSTOMER}', 'customer', '2026-06-01')::text")["by_currency"]}
    assert replayed["USD"] == asked["USD"] == (1_500_00 - 1_000_00 + 400_00, 1_23_000_00 - 85_000_00 + 34_000_00), "two invoices, less the receipt, and what went back"


def test_several_credits_go_back_in_one_payment_and_rupees_are_worth_themselves(notes):  # noqa: F811
    first, _m = _issue(notes, "credit_note", 10_000_00, "2026-04-12")
    second, _m = _issue(notes, "credit_note", 5_000_00, "2026-04-14")
    before = _owed(notes, "receipt", "2026-05-20")
    out = _refund(notes, [("credit_note", first, 10_000_00), ("credit_note", second, 2_000_00)], mode="upi")
    assert (out["rupees_paise"], out["difference_paise"], out["exchange_rate"], out["currency"]) == (12_000_00, 0, "1", "INR")
    assert _owed(notes, "receipt", "2026-05-20") - before == 12_000_00
    assert (_row(notes, "credit_notes", first)["left_paise"], _row(notes, "credit_notes", second)["left_paise"]) == (0, 3_000_00)
    assert _row(notes, "credit_notes", first)["applied_txn"] == 0, "a note in rupees has no second figure"
    assert book._scalar(notes.dsn, "SELECT count(*) FROM party_refund_lines") == "2"
    assert book._scalar(notes.dsn, "SELECT count(*) FROM fx_adjustments WHERE document_type = 'party_refund'") == "0"


def test_undoing_a_refund_puts_everything_back_and_only_once(live):  # noqa: F811
    got = _receive(live, rate="85")
    before = [_owed(live, "receipt", d) for d in ("2026-05-19", "2026-05-20", "2026-05-31")]
    out = _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    undone = _undo(live, out["id"])
    assert undone["reversed_on"] == "2026-05-20", "the year is open, so the books read as if it had not been made"
    row = _row(live, "receipts", got["id"])
    assert (row["refunded_paise"], row["refunded_txn"], row["unallocated_paise"]) == (0, 0, 85_000_00)
    assert [_owed(live, "receipt", d) for d in ("2026-05-19", "2026-05-20", "2026-05-31")] == before
    kept = _row(live, "party_refunds", out["id"])
    assert (kept["is_reversed"], kept["reversed_on"], kept["reversal_entry_id"]) == (True, "2026-05-20", undone["reversal_journal_id"])
    assert book._scalar(live.dsn, "SELECT sum(base_delta_paise) FROM fx_adjustments WHERE document_type = 'party_refund'") == "0"
    assert _held(live, "receipt")["refunds"] == []
    with pytest.raises(HTTPException) as e:
        _undo(live, out["id"])
    assert e.value.status_code == 409 and "undone already" in e.value.detail
    # The function's own answer to a second request that read the refund before the first one undid it.
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-05-20", "reversal_of": out["journal_entry_id"], "source_id": out["id"]}
    with pytest.raises(Refused) as e:
        live.call("reverse_party_refund_atomic", {"p_undo": {"id": out["id"], "firm_id": book.FIRM, "client_id": book.CLIENT, "reversed_on": "2026-05-20"},
                                                  "p_journal_entry": entry, "p_journal_lines": []})
    assert e.value.code == "55000"
    # And the number is not given out again.
    assert _refund(live, [("receipt", got["id"], 100_00)], rupees=8_400_00)["refund_no"] == "RFND-2627-0002"


def test_what_was_paid_back_cannot_be_applied_as_well(live):  # noqa: F811
    got = _receive(live, rate="85")
    _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    with pytest.raises(HTTPException) as e:
        _apply(live, "receipt", got["id"], [(INVOICE, 600_01)], "2026-05-22")
    assert "600.00 USD is left" in e.value.detail
    out = _apply(live, "receipt", got["id"], [(INVOICE, 600_00)], "2026-05-22")
    assert (out["left_after"], out["carried_after_paise"]) == (0, 0) and _row(live, "receipts", got["id"])["unallocated_paise"] == 0
    _owed(live, "receipt", "2026-05-31")


# ── taken back ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", list(OF))
def test_taking_an_application_back_opens_the_document_gives_the_credit_its_money_and_undoes_the_difference(notes, kind):  # noqa: F811
    credit, carried = _credit(notes, kind)
    _party, _party_id, table, side = OF[kind]
    to, rate, documents = (book.B_USD, 80, "purchase_bills") if side == "payment" else (INVOICE, 82, "client_sales_invoices")
    days = ("2026-05-01", "2026-05-02", "2026-05-31")
    was, doc_was, credit_was = [_owed(notes, side, d) for d in days], _row(notes, documents, to), _row(notes, table, credit)
    _apply(notes, kind, credit, [(to, 700_00)], "2026-05-02")
    assert _owed(notes, side, "2026-05-02") != was[1] and _row(notes, documents, to)["paid_paise"] == 700_00 * rate
    applied, = [a for a in _held(notes, kind)["applications"] if a["kind"] == kind and a["applied_on"] == "2026-05-02"]
    assert (applied["amount"], applied["currency"], applied["applied_on"], applied["document_id"]) == (700_00, "USD", "2026-05-02", to)
    out = _take_back(notes, kind, applied["allocation_id"])
    assert out["taken_back_on"] == "2026-05-02" and out["journal_entry_id"], "the year is open, so it is as if it had not been made"
    assert [_owed(notes, side, d) for d in days] == was
    now, credit_now = _row(notes, documents, to), _row(notes, table, credit)
    assert {k: now[k] for k in ("paid_paise", "paid_txn", "outstanding_paise", "txn_outstanding", "status")} == {
        k: doc_was[k] for k in ("paid_paise", "paid_txn", "outstanding_paise", "txn_outstanding", "status")}
    for column in ("unallocated_paise", "refunded_paise", "applied_paise", "applied_txn", "left_paise"):
        assert credit_now.get(column) == credit_was.get(column), column
    held = _held(notes, kind)
    assert applied["allocation_id"] not in [a["allocation_id"] for a in held["applications"]] and [(c["left"], c["carried_paise"]) for c in held["credits"] if c["id"] == credit] == [(1_000_00, 1_000_00 * carried)]
    assert book._scalar(notes.dsn, "SELECT count(*) || ':' || sum(base_delta_paise) FROM fx_adjustments WHERE document_type LIKE '%_allocation'") == "2:0"
    with pytest.raises(HTTPException) as e:
        _take_back(notes, kind, applied["allocation_id"])
    assert e.value.status_code == 409 and "undone already" in e.value.detail
    # It can go somewhere else now, all of it.
    again = _apply(notes, kind, credit, [(to, 1_000_00)], "2026-05-09")
    assert (again["left_after"], again["carried_after_paise"]) == (0, 0)
    _owed(notes, side, "2026-05-31")


def test_one_taken_back_in_a_later_year_stood_until_that_day(live, monkeypatch):  # noqa: F811
    """The year it was applied in is closed: it is taken back today, and what was owed on a day between is what it was."""
    from services import party_refund_service
    paid = _pay(live)
    _apply(live, "payment", paid["id"], [(book.B_USD, 1_000_00)], "2026-05-02")
    monkeypatch.setattr(party_refund_service, "reversal_day", lambda firm, day: "2026-06-30")
    applied, = _held(live, "payment")["applications"]
    assert _take_back(live, "payment", applied["allocation_id"])["taken_back_on"] == "2026-06-30"
    assert [_owed(live, "payment", d) for d in ("2026-05-01", "2026-05-02", "2026-06-29", "2026-06-30")] == [-4_000_00, 0, 0, -4_000_00]
    asked = "ARRAY['2026-05-01','2026-05-02','2026-06-29','2026-06-30']::date[]"
    said = book._json(live.dsn, f"SELECT public.trade_payables_by_supplier_class('{book.FIRM}', '{book.CLIENT}', {asked})::text")
    owed = [sum(said[d][k] for k in ("msme_paise", "others_paise", "unclassified_paise")) for d in ("2026-05-01", "2026-05-02", "2026-06-29", "2026-06-30")]
    assert owed == [81_000_00, 1_000_00, 1_000_00, 81_000_00]                                        # Rs 1,000 is another supplier's


def test_reversing_the_receipt_after_one_of_two_applications_was_taken_back_leaves_nothing_behind(live):  # noqa: F811
    """One entry held both exchange differences. One was undone by an entry of its own, so reversing the whole of the first undoes it twice unless that entry goes too."""
    got = _receive(live, rate="85")
    _apply(live, "receipt", got["id"], [(INVOICE, 500_00), (INVOICE_2, 400_00)], "2026-05-02")
    first = next(a for a in _held(live, "receipt")["applications"] if a["document_id"] == INVOICE)
    _take_back(live, "receipt", first["allocation_id"])
    _owed(live, "receipt", "2026-05-31")
    live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, got["id"], "2026-05-20", created_by=book.USER)
    assert int(book._scalar(live.dsn, f"SELECT sum(debit_paise - credit_paise) FROM journal_lines WHERE account_id = '{AR_ACC}'")) == 1_23_000_00
    assert int(book._scalar(live.dsn, f"SELECT sum(debit_paise - credit_paise) FROM journal_lines WHERE account_id = '{book.FX_ACC}'")) == 0


def test_a_receipt_part_of_which_was_paid_back_is_not_reversed_over_the_refund(live):  # noqa: F811
    got = _receive(live, rate="85")
    out = _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    with pytest.raises(HTTPException) as e:
        live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, got["id"], "2026-05-25", created_by=book.USER)
    assert e.value.status_code == 409 and "Undo the refund first" in e.value.detail and "34,000" in e.value.detail
    _undo(live, out["id"])
    live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, got["id"], "2026-05-25", created_by=book.USER)


# ── what is refused ─────────────────────────────────────────────────────────

def test_the_refund_function_refuses_what_a_caller_got_wrong_and_writes_nothing(live):  # noqa: F811
    from services import party_refund_service as service
    got = _receive(live, rate="85")
    twin = live.fresh().twin
    planned = service.plan(twin, book.FIRM, book.CLIENT, "customer", CUSTOMER, [{"kind": "receipt", "credit_id": got["id"], "amount": 400_00}], refund_date="2026-05-20",
                           rupees_paise=33_600_00)
    right = {"id": "00000000-0000-4000-8000-000000001007", "refund_no": "RFND-2627-0001", "firm_id": book.FIRM, "client_id": book.CLIENT, "customer_id": CUSTOMER,
             "refund_date": "2026-05-20", "txn_currency": "USD", "exchange_rate": "84", "txn_amount": 400_00, "amount_paise": 33_600_00, "created_by": book.USER,
             "credits": [{"kind": "receipt", "id": got["id"], "txn": 400_00, "carried_paise": 34_000_00, "expect_left_txn": 1_000_00, "expect_carried_paise": 85_000_00}]}
    entry, lines = service._entry(twin, book.FIRM, book.CLIENT, CUSTOMER, planned, right, book.USER)
    before = book._counts(live.dsn)

    def refused(change=None, one=None, entry_=entry, lines_=lines):
        payload = right | (change or {})
        if one:
            payload |= {"credits": [right["credits"][0] | one]}
        with pytest.raises(Refused) as e:
            live.call("refund_party_credit_atomic", {"p_refund": payload, "p_journal_entry": entry_, "p_journal_lines": lines_})
        assert book._counts(live.dsn) == before and _row(live, "receipts", got["id"])["unallocated_paise"] == 85_000_00
        assert book._scalar(live.dsn, "SELECT count(*) FROM party_refunds") == "0"
        return e.value
    assert refused(one={"expect_left_txn": 5}).code == refused(one={"expect_carried_paise": 5}).code == "VP001"
    assert "not a client of firm" in str(refused({"firm_id": book.OTHER_FIRM}))
    assert "is not this party's" in str(refused({"client_id": book.OTHER_CLIENT}))
    assert "say which refund, which day and whose" in str(refused({"vendor_id": book.VENDOR}))
    assert "not a credit of this kind of party" in str(refused(one={"kind": "payment"}))
    assert "each once" in str(refused({"credits": []})) and "each once" in str(refused({"credits": right["credits"] * 2}))
    assert "cannot be paid back in EUR" in str(refused({"txn_currency": "EUR"}))
    assert "cannot be paid back in USD on 2026-04-01" in str(refused({"refund_date": "2026-04-01"}, entry_=entry | {"entry_date": "2026-04-01"}))
    assert "is left of it" in str(refused(one={"txn": 1_000_01})) and "is left of it" in str(refused(one={"carried_paise": 85_000_01}))
    assert "is left of it" in str(refused(one={"txn": 1_000_00}))                                   # all the dollars and part of the rupees
    assert "add up to" in str(refused({"txn_amount": 1})) and "add up to" in str(refused({"amount_paise": 0}))
    assert "not of this client, this day and this refund" in str(refused(entry_=entry | {"source_type": "manual"}))
    assert "moves the party by" in str(refused(lines_=[lines[0] | {"customer_id": None}, *lines[1:]]))
    assert "moves the party by" in str(refused(one={"carried_paise": 33_999_99}))
    # And right, it is recorded.
    assert live.call("refund_party_credit_atomic", {"p_refund": right, "p_journal_entry": entry, "p_journal_lines": lines})["refund_id"] == right["id"]


def test_the_take_back_function_refuses_what_a_caller_got_wrong_and_writes_nothing(live):  # noqa: F811
    got = _receive(live, rate="85")
    _apply(live, "receipt", got["id"], [(INVOICE, 700_00)], "2026-05-02")
    applied, = _held(live, "receipt")["applications"]
    right = {"kind": "receipt", "allocation_id": applied["allocation_id"], "firm_id": book.FIRM, "client_id": book.CLIENT, "taken_back_on": "2026-05-02", "created_by": book.USER}
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-05-02", "reference_no": "X/FXU", "narration": "x", "entry_type": "Journal", "is_posted": True,
             "status": "posted", "source_type": "receipt", "source_id": got["id"]}
    lines = [{"account_id": book.FX_ACC, "debit_paise": 2_100_00, "credit_paise": 0}, {"account_id": AR_ACC, "debit_paise": 0, "credit_paise": 2_100_00}]
    before = book._counts(live.dsn)

    def refused(change=None, entry_=entry, lines_=lines):
        with pytest.raises(Refused) as e:
            live.call("take_back_application_atomic", {"p_undo": right | (change or {}), "p_journal_entry": entry_, "p_journal_lines": lines_})
        assert book._counts(live.dsn) == before and _row(live, "client_sales_invoices", INVOICE)["paid_txn"] == 700_00
        return e.value
    assert "not a client of firm" in str(refused({"firm_id": book.OTHER_FIRM}))
    assert "not part of this client's books" in str(refused({"client_id": book.OTHER_CLIENT}))
    assert "not part of this client's books" in str(refused({"allocation_id": book.VENDOR}))
    assert "not part of this client's books" in str(refused({"kind": "payment"}))
    assert "say which application" in str(refused({"kind": "refund"}))
    assert "cannot be taken back on 2026-05-01" in str(refused({"taken_back_on": "2026-05-01"}))
    assert "does not undo the exchange difference" in str(refused(entry_=None))
    assert "does not undo the exchange difference" in str(refused(lines_=[ln | {"debit_paise": ln["debit_paise"] // 2, "credit_paise": ln["credit_paise"] // 2} for ln in lines]))
    book._run(live.dsn, f"UPDATE client_sales_invoices SET paid_txn = 5 WHERE id = '{INVOICE}'")
    with pytest.raises(Refused) as e:
        live.call("take_back_application_atomic", {"p_undo": right, "p_journal_entry": entry, "p_journal_lines": lines})
    assert e.value.code == "55000" and "no longer holds what was applied to it" in str(e.value)


def test_a_closed_year_takes_no_refund(live):  # noqa: F811
    got = _receive(live, rate="85")
    closed = book._run(live.dsn, f"INSERT INTO client_year_locks (firm_id, client_id, financial_year, reason) VALUES ('{book.FIRM}','{book.CLIENT}','2026-27','finalised');")
    assert closed.returncode == 0, closed.stderr
    with pytest.raises(HTTPException) as e:
        _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    assert e.value.status_code == 422 and "FY 2026-27 is closed for this client" in e.value.detail


# ── who may, and the two files ──────────────────────────────────────────────

def test_only_the_server_may_call_them_or_write_the_tables(live):  # noqa: F811
    asked = ("lock_a_partys_credit(text, uuid, uuid, uuid)", "move_a_partys_credit(text, uuid, text, bigint, bigint, boolean)", "refund_party_credit_atomic(jsonb, jsonb, jsonb)",
             "reverse_party_refund_atomic(jsonb, jsonb, jsonb)", "take_back_application_atomic(jsonb, jsonb, jsonb)")
    for fn in asked:
        who = book._json(live.dsn, f"SELECT json_object_agg(r, has_function_privilege(r, 'public.{fn}', 'EXECUTE'))::text FROM unnest(ARRAY['anon','authenticated','service_role']) r")
        assert who == {"anon": False, "authenticated": False, "service_role": True}, fn
    for table in ("party_refunds", "party_refund_lines"):
        for right in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert book._scalar(live.dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{right}')") == "f", (table, right)


def test_the_two_files_run_twice_and_the_rollback_keeps_what_was_recorded(live):  # noqa: F811
    # Migrations 1008 and 1009 stand on this one, so they are taken off first, the newest first.
    assert all(book._file(live.dsn, next(MIGRATIONS.glob(f"{n}_*_rollback.sql"))).returncode == 0 for n in (1009, 1008))
    assert book._file(live.dsn, ROLLBACK).returncode == 0 and book._file(live.dsn, ROLLBACK).returncode == 0
    assert book._scalar(live.dsn, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name IN ('refunded_paise', 'refunded_txn', 'taken_back_on')") == "0"
    assert book._file(live.dsn, MIGRATION).returncode == 0 and book._file(live.dsn, MIGRATION).returncode == 0
    got = _receive(live, rate="85")
    _apply(live, "receipt", got["id"], [(INVOICE, 100_00)], "2026-05-02")
    _take_back(live, "receipt", _held(live, "receipt")["applications"][0]["allocation_id"])
    kept = book._file(live.dsn, ROLLBACK)
    assert kept.returncode != 0 and "an application has been taken back" in kept.stderr
    _refund(live, [("receipt", got["id"], 400_00)], rupees=33_600_00)
    kept = book._file(live.dsn, ROLLBACK)
    assert kept.returncode != 0 and "refunds have been recorded" in kept.stderr
