"""A carried-over bill is counted once on a party's statement and in what a customer owes (POST-A-943; 27-12-2026).

THE DEFECT
    The opening balance typed on a customer and the carried-over bills that make it up are one amount said twice (migration 391: the bills post no
    journal, because the balance is what the ledger carries). A statement starts from the balance and adds every invoice, and it added those bills
    too: a customer who owed Rs 700 from the old books, broken up into two bills, was told Rs 1,400, on a document this product mails to them.

Migration 937 leaves them out of the database's opening position; `tests/test_statement_opening_parity_pg.py` holds the two routes equal."""
from __future__ import annotations

import pytest

import routers.customers as cu
from services.customer_statement_service import customer_statement_service as CS
from services.vendor_statement_service import vendor_statement_service as VS
from tests.e2e_harness import FakeDB, _apply_generated

FIRM, CLIENT = "11111111-1111-1111-1111-111111111111", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
class _NoRpc:
    """Mock mode: no database function to ask, so the whole history is replayed."""

    def __init__(self, inner):
        self._inner = inner

    def table(self, name):
        return self._inner.table(name)


def _invoice(n, day, total, *, opening, paid=0, status="issued"):
    return {"id": f"i{n}", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "c1", "invoice_no": f"OP{n}", "invoice_date": day, "total_paise": total,
            "paid_paise": paid, "credited_paise": 0, "debit_note_paise": 0, "status": status, "deleted_at": None, "is_opening": opening}


def _db():
    db = FakeDB()
    db.seed("customers", {"id": "c1", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Traders", "opening_balance_paise": 70_000, "is_active": True})
    db.seed("vendors", {"id": "v1", "firm_id": FIRM, "client_id": CLIENT, "name": "Balaji Transport", "opening_balance_paise": 70_000, "is_active": True})
    # OP1 has been paid since; OP2 is open; one ordinary invoice of this year.
    db.seed("client_sales_invoices", _invoice(1, "2025-03-01", 45_000, opening=True, paid=45_000, status="paid"))
    db.seed("client_sales_invoices", _invoice(2, "2025-03-31", 25_000, opening=True))
    db.seed("client_sales_invoices", _invoice(3, "2025-06-01", 10_000, opening=False))
    db.seed("receipts", {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "c1", "receipt_no": "R1", "receipt_date": "2025-05-01",
                         "amount_paise": 45_000, "tds_paise": 0, "unallocated_paise": 0, "is_reversed": False})
    db.seed("receipt_allocations", {"id": "a1", "receipt_id": "r1", "sales_invoice_id": "i1", "allocated_paise": 45_000})
    for n, day, total, opening in ((1, "2025-03-01", 45_000, True), (2, "2025-04-20", 25_000, True), (3, "2025-06-01", 10_000, False)):
        db.seed("purchase_bills", {"id": f"b{n}", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "v1", "bill_no": f"B{n}", "bill_date": day,
                                   "net_payable_paise": total, "total_paise": total, "paid_paise": 0, "status": "received", "deleted_at": None,
                                   "is_opening": opening})
    for table in ("client_sales_invoices", "purchase_bills"):
        _apply_generated(table, db.rows(table))
    return db


def test_a_customers_statement_starts_from_the_balance_and_does_not_add_its_bills_again():
    out = CS.generate(_NoRpc(_db()), FIRM, CLIENT, "c1", "2025-04-01", "2026-03-31")
    assert out["opening_balance_paise"] == 70_000
    assert [t["reference"] for t in out["transactions"]] == ["R1", "OP3"]
    assert out["closing_balance_paise"] == 70_000 - 45_000 + 10_000


def test_a_statement_that_begins_before_the_bills_does_not_list_them_either():
    out = CS.generate(_NoRpc(_db()), FIRM, CLIENT, "c1", "2025-01-01", "2026-03-31")
    assert out["opening_balance_paise"] == 70_000 and out["closing_balance_paise"] == 35_000


def test_a_suppliers_statement_is_the_same_rule():
    out = VS.generate(_NoRpc(_db()), FIRM, CLIENT, "v1", "2025-04-01", "2026-03-31")
    assert out["opening_balance_paise"] == 70_000 and [t["reference"] for t in out["transactions"]] == ["B3"]
    assert out["closing_balance_paise"] == 80_000


@pytest.fixture
def customers(monkeypatch):
    db = _db()
    import core.supabase_client as sc
    monkeypatch.setattr(cu, "_USE_MOCK", False)
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    monkeypatch.setattr(cu, "_load_customer_or_404", lambda _u, _id: db.rows("customers")[0])
    monkeypatch.setattr(cu, "assert_client_access", lambda *a, **k: None)
    return db
