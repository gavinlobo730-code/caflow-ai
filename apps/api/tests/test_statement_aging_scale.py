"""
Task #221 — AR/AP aging at scale.

customer_statement_service.ar_aging() / vendor_statement_service.ap_aging()
read a client's ENTIRE invoice/bill history unfiltered by date, aggregated
across every customer/vendor — the audit's highest-severity remaining finding
after the reporting engine itself (domain/reporting/sources.py, fixed in
test_scale_ledger_pagination.py). A DB double that reproduces PostgREST's
~1000-row hard cap on un-ranged selects proves both now return EVERY open
invoice/bill (so the aging total a CA sees is correct) for a client with far
more than 1000 open documents, where the old un-paged fetch silently
truncated to 1000.
"""
from services.customer_statement_service import customer_statement_service
from services.vendor_statement_service import vendor_statement_service
from tests.e2e_harness import FakeDB as SharedDB

FIRM = "FIRM-A"
CLIENT = "CLI"
CAP = 1000


class _CapDB:
    def __init__(self, store): self.store = store
    def table(self, n): return SharedDB.over(self.store).table(n)
    def rpc(self, fn, params=None): return SharedDB.over(self.store).rpc(fn, params)


def _invoice_row(i: int) -> dict:
    return {
        "id": f"inv{i:06d}", "customer_id": f"cust{i % 50:04d}", "invoice_no": f"INV-{i:06d}",
        "invoice_date": "2025-06-01", "due_date": "2025-06-15",
        "total_paise": 10_000, "paid_paise": 0, "credited_paise": 0, "debit_note_paise": 0,
        # Generated in Postgres (migration 278); the double carries it because
        # AR aging filters on it rather than subtracting in Python.
        "outstanding_paise": 10_000,
        "status": "issued", "txn_currency": "INR", "exchange_rate": "1", "txn_total": 10_000,
        "paid_txn": 0, "firm_id": FIRM, "client_id": CLIENT, "deleted_at": None,
    }


def _bill_row(i: int) -> dict:
    return {
        "id": f"bill{i:06d}", "vendor_id": f"vend{i % 50:04d}", "bill_no": f"BILL-{i:06d}",
        "bill_date": "2025-06-01", "due_date": "2025-06-15",
        "net_payable_paise": 10_000, "paid_paise": 0, "debited_paise": 0, "credit_note_paise": 0,
        "outstanding_paise": 10_000,
        "status": "received", "txn_currency": "INR", "exchange_rate": "1", "txn_net_payable": 10_000,
        "paid_txn": 0, "firm_id": FIRM, "client_id": CLIENT, "deleted_at": None,
    }


def test_ar_aging_returns_all_open_invoices_beyond_cap():
    n = 2500
    store = {
        "client_sales_invoices": [_invoice_row(i) for i in range(n)],
        "customers": [{"id": f"cust{i:04d}", "name": f"Customer {i}", "firm_id": FIRM, "client_id": CLIENT}
                     for i in range(50)],
    }
    db = _CapDB(store)
    result = customer_statement_service.ar_aging(db, FIRM, CLIENT, as_of="2026-01-01")
    assert len(result["invoices"]) == n              # not silently capped at 1000
    assert result["total_outstanding_paise"] == n * 10_000


def test_ap_aging_returns_all_open_bills_beyond_cap():
    n = 2500
    store = {
        "purchase_bills": [_bill_row(i) for i in range(n)],
        "vendors": [{"id": f"vend{i:04d}", "name": f"Vendor {i}", "firm_id": FIRM, "client_id": CLIENT}
                   for i in range(50)],
    }
    db = _CapDB(store)
    result = vendor_statement_service.ap_aging(db, FIRM, CLIENT, as_of="2026-01-01")
    assert len(result["bills"]) == n                 # not silently capped at 1000
    assert result["total_outstanding_paise"] == n * 10_000
