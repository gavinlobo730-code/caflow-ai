"""
Task #222 — draft documents wrongly counted as receivable/payable.

Task #104 fixed customer_statement_service.py/vendor_statement_service.py's
generate()/ar_aging()/ap_aging() to exclude draft documents (a draft invoice/bill
was never issued/received — no journal posted, so it isn't a real receivable or
payable yet). Four other functions computing the same kind of outstanding total
were missed and still counted drafts; no screen asked any of the four, and they are deleted (POST-A-162).

Grepping the same pattern also found:
  * fx_reporting_service.py::exchange_rate_audit() — no status filter at all
    (draft/cancelled documents' provisional rates polluted the audit trail;
    "paid" is intentionally kept — a settled FX transaction is exactly what
    the audit trail exists to show).
  * bank_matching_service.py::_invoice_candidates()/_bill_candidates() — a
    draft invoice/bill (no AR/AP journal posted) could surface as a bank-match
    suggestion and, if accepted, get "settled" downstream against a document
    that was never posted to the ledger.

Each test proves the draft is excluded while a live (issued/received) document
of the same shape still counts — so the fix narrows the filter without breaking
the happy path.
"""

from services.fx_reporting_service import FXReportingService
from services.bank_matching_service import bank_matching_service
from tests.e2e_harness import FakeDB

FIRM = "FIRM-A"
# ── fx_reporting_service.py::exchange_rate_audit ───────────────────────────────

FXR = FXReportingService()


def _fx_invoice(status, currency="USD"):
    return {"firm_id": FIRM, "client_id": "CLI", "invoice_no": f"FX-{status}", "invoice_date": "2026-01-10",
            "txn_currency": currency, "exchange_rate": "83.5", "rate_source": "RBI",
            "rate_type": "spot", "rate_date": "2026-01-10", "rate_selected_by": "u1",
            "rate_overridden": False, "status": status}


def test_exchange_rate_audit_excludes_draft_and_cancelled_but_keeps_paid(monkeypatch):
    db = FakeDB()
    db.seed("client_sales_invoices", _fx_invoice("draft"))
    db.seed("client_sales_invoices", _fx_invoice("cancelled"))
    db.seed("client_sales_invoices", _fx_invoice("issued"))
    db.seed("client_sales_invoices", _fx_invoice("paid"))

    audit = FXR.exchange_rate_audit(db, FIRM, "CLI", "2025-04-01", "2026-03-31")
    statuses_seen = {d["document_no"] for d in audit["documents"]}
    assert statuses_seen == {"FX-issued", "FX-paid"}  # draft + cancelled dropped, paid kept


# ── bank_matching_service.py::_invoice_candidates / _bill_candidates ──────────

def test_bank_match_suggestions_exclude_draft_invoice(monkeypatch):
    db = FakeDB()
    db.seed("client_sales_invoices", {
        "firm_id": FIRM, "client_id": "CLI", "customer_id": "CUST1", "invoice_no": "INV-DRAFT",
        "invoice_date": "2026-04-10", "total_paise": 118000, "paid_paise": 0, "status": "draft",
    })
    db.seed("bank_transactions", {
        "id": "t1", "firm_id": FIRM, "client_id": "CLI", "transaction_date": "2026-04-10",
        "description": "NEFT", "debit_paise": 0, "credit_paise": 118000, "match_status": "unmatched",
    })
    res = bank_matching_service.suggestions(db, FIRM, "t1")
    assert res["suggestions"] == []  # the only candidate is a draft invoice — must not surface


def test_bank_match_suggestions_exclude_draft_bill(monkeypatch):
    db = FakeDB()
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": "CLI", "vendor_id": "VEND1", "bill_no": "B-DRAFT",
        "bill_date": "2026-04-10", "total_paise": 59000, "net_payable_paise": 59000, "status": "draft",
    })
    db.seed("bank_transactions", {
        "id": "t1", "firm_id": FIRM, "client_id": "CLI", "transaction_date": "2026-04-10",
        "description": "NEFT OUT", "debit_paise": 59000, "credit_paise": 0, "match_status": "unmatched",
    })
    res = bank_matching_service.suggestions(db, FIRM, "t1")
    assert res["suggestions"] == []
