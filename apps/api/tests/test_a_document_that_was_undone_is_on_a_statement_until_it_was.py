"""An undone receipt, payment, invoice or bill on a statement: a line on its own day, the other way on the day it was undone, and each total net of it (POST-A-975).

That the days and the amounts are the ledger's is asked of a real database (`test_1016_..._pg.py`, `test_statement_opening_parity_pg.py`). Here is what a statement SAYS, and
what it leaves out where no day can be found.
"""
from __future__ import annotations

import pytest

from services import undone_documents
from services.customer_statement_service import build_statement, customer_statement_service
from services.vendor_statement_service import vendor_statement_service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, PARTY = "f", "c", "p"
WHO = dict(firm_id=FIRM, client_id=CLIENT)
APRIL, MAY = ("2026-04-01", "2026-04-30"), ("2026-05-01", "2026-05-31")


def _entry(n: str, on: str, undone: str | None) -> list[dict]:
    rows = [{"id": n, **WHO, "entry_date": on, "is_posted": True, "deleted_at": None}]
    return rows + ([{"id": f"{n}-undone", **WHO, "entry_date": undone, "is_posted": True, "deleted_at": None, "reversal_of": n}] if undone else [])


def _db(**tables) -> FakeDB:
    db = FakeDB()
    db.seed("customers", {"id": PARTY, **WHO, "name": "Buyer", "opening_balance_paise": 0})
    db.seed("vendors", {"id": PARTY, **WHO, "name": "Supplier", "opening_balance_paise": 0})
    for table, rows in tables.items():
        for row in rows:
            db.seed(table, row)
    return db


def _customer(db, days):
    return customer_statement_service.generate(db, FIRM, CLIENT, PARTY, *days)


def _supplier(db, days):
    return vendor_statement_service.generate(db, FIRM, CLIENT, PARTY, *days)


def _invoice(n, on, paise, status="issued", entry=None):
    return {"id": n, **WHO, "customer_id": PARTY, "invoice_no": n, "invoice_date": on, "total_paise": paise, "status": status, "deleted_at": None, "is_opening": False,
            "journal_entry_id": entry}


def _receipt(n, on, paise, entry, returned=None):
    return {"id": n, **WHO, "customer_id": PARTY, "receipt_no": n, "receipt_date": on, "amount_paise": paise, "tds_paise": 0, "unallocated_paise": paise, "refunded_paise": 0,
            "is_reversed": True, "journal_entry_id": entry, "cheque_returned_on": returned}


def test_the_two_lines_say_what_happened_and_the_totals_lead_from_the_opening_to_the_closing():
    db = _db(client_sales_invoices=[_invoice("I-1", "2026-04-05", 100_00), _invoice("I-2", "2026-04-06", 40_00, "cancelled", "e2")],
             receipts=[_receipt("R-1", "2026-04-28", 100_00, "e1", "2026-05-05"), _receipt("R-2", "2026-05-08", 30_00, "e3")],
             journal_entries=[*_entry("e1", "2026-04-28", "2026-05-05"), *_entry("e2", "2026-04-06", "2026-05-07"), *_entry("e3", "2026-05-08", "2026-05-08")])
    april, may = _customer(db, APRIL), _customer(db, MAY)
    assert [t["particulars"] for t in april["transactions"]] == ["Invoice I-1", "Invoice I-2", "Receipt R-1"] and april["closing_balance_paise"] == 40_00
    assert may["opening_balance_paise"] == 40_00 and [(t["date"], t["particulars"], t["debit_paise"] - t["credit_paise"]) for t in may["transactions"]] == [
        ("2026-05-05", "Receipt R-1, undone: the bank returned the cheque", 100_00), ("2026-05-07", "Invoice I-2, cancelled", -40_00),
        ("2026-05-08", "Receipt R-2", -30_00), ("2026-05-08", "Receipt R-2, undone", 30_00)]
    for s in (april, may):
        t = s["totals"]
        assert s["opening_balance_paise"] + t["invoiced_paise"] + t["debited_paise"] - t["received_paise"] - t["credited_paise"] == s["closing_balance_paise"]
    assert (may["totals"]["invoiced_paise"], may["totals"]["received_paise"], may["closing_balance_paise"]) == (-40_00, -100_00, 100_00)


def test_a_suppliers_says_the_same_and_a_bill_that_came_late_says_its_own_date():
    bill = {"id": "B", **WHO, "vendor_id": PARTY, "bill_no": "B-1", "bill_date": "2026-04-10", "supplier_invoice_date": "2026-03-28", "net_payable_paise": 90_00,
            "status": "cancelled", "deleted_at": None, "is_opening": False, "journal_entry_id": "e1"}
    paid = {"id": "P", **WHO, "vendor_id": PARTY, "payment_no": "P-1", "payment_date": "2026-04-12", "amount_paise": 25_00, "is_reversed": True, "journal_entry_id": "e2"}
    db = _db(purchase_bills=[bill, {**bill, "id": "B2", "bill_no": "B-2", "status": "received", "journal_entry_id": None}], purchase_payments=[paid],
             journal_entries=[*_entry("e1", "2026-04-10", "2026-05-02"), *_entry("e2", "2026-04-12", "2026-05-01")])
    april, may = _supplier(db, APRIL), _supplier(db, MAY)
    assert {t["particulars"] for t in april["transactions"]} == {"Bill B-1, dated 28 Mar 2026", "Bill B-2, dated 28 Mar 2026", "Payment P-1"}
    assert april["closing_balance_paise"] == may["opening_balance_paise"] == 180_00 - 25_00
    assert [(t["date"], t["particulars"], t["credit_paise"] - t["debit_paise"]) for t in may["transactions"]] == [
        ("2026-05-01", "Payment P-1, undone", 25_00), ("2026-05-02", "Bill B-1, dated 28 Mar 2026, cancelled", -90_00)]
    assert (may["totals"]["paid_paise"], may["totals"]["billed_paise"], may["closing_balance_paise"]) == (-25_00, -90_00, 90_00)


@pytest.mark.parametrize("reversal", [None, {"is_posted": False}, {"deleted_at": "2026-05-06"}, {"firm_id": "another"}])
def test_one_whose_reversal_cannot_be_found_is_left_out_whole(reversal):
    """It was on the books and is not, and no day says from when: neither line is drawn, as neither was before."""
    entries = _entry("e1", "2026-04-28", "2026-05-05" if reversal else None)
    if reversal:
        entries[1].update(reversal)
    statement = _customer(_db(receipts=[_receipt("R-1", "2026-04-28", 100_00, "e1")], journal_entries=entries), ("2026-04-01", "2026-05-31"))
    assert statement["transactions"] == [] and statement["closing_balance_paise"] == 0


def test_no_reversal_is_looked_for_where_nothing_was_undone():
    asked = []

    class _Db:
        def table(self, name):
            asked.append(name)
            raise AssertionError(name)
    assert undone_documents.undone_on(_Db(), FIRM, [None, ""]) == {} and undone_documents.with_the_day(_Db(), FIRM, []) == [] and asked == []


def test_a_window_that_opens_at_a_position_counts_nothing_before_it_twice():
    """The builder is given the receipt whole, and the position it opens at has the receipt in it already."""
    receipt = {"receipt_no": "R-1", "receipt_date": "2026-04-28", "ar_relief_paise": 100_00, "undone_on": "2026-05-05", "txn_currency": "USD", "txn_amount": 1_00}
    said = build_statement({"id": PARTY, "name": "Buyer"}, *MAY, [], [receipt], [],
                           opening_position={"opening_balance_paise": -100_00, "by_currency": [{"currency": "USD", "base_paise": -100_00, "foreign_minor": -1_00}]})
    assert said["closing_balance_paise"] == 0 and len(said["transactions"]) == 1
    assert {r["currency"]: r.get("outstanding_foreign_minor") for r in said["outstanding_by_currency"]} == {"USD": 0, "INR": None}
