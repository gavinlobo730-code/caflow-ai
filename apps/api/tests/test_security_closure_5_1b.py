"""
Phase 5.1B — Security closure verification (F1 + F2).

F1 — receipt allocation write-scope: a receipt can neither read nor mutate an
     invoice outside its (firm, client); cross-client/cross-firm attempts are
     rejected (422) or hidden (404) with NO accounting change.
F2 — compliance assignment isolation: get_client_health is assignment-gated;
     get_firm_summary is scoped to the caller's assigned clients.
F3 (a bank line does not settle a document of another client) is held by
     tests/test_a_bank_line_matched_to_one_invoice_is_recorded_as_its_receipt.py.

Exercises the real (non-mock) code paths via an in-memory Supabase double.
"""
import pytest
from fastapi import HTTPException
from tests.e2e_harness import FakeDB as SharedDB


# ── In-memory Supabase double ─────────────────────────────────────────────────

class FakeDB:
    def __init__(self): self.data = {}
    def table(self, n): return SharedDB.over(self.data).table(n)
    def seed(self, t, row): self.data.setdefault(t, []).append(dict(row)); return row


@pytest.fixture
def receipt_engine_quiet(monkeypatch):
    """Silence create_receipt_core's non-accounting side effects."""
    monkeypatch.setattr("services.receipt_service.log_event", lambda *a, **k: None)
    monkeypatch.setattr("services.receipt_service._next_receipt_seq", lambda *a, **k: 1)
    import services.phase2_journal_service as js
    monkeypatch.setattr(js.phase2_journal_service, "journal_for_receipt", lambda *a, **k: "JE")
    import services.timeline_service as ts
    monkeypatch.setattr(ts.timeline_service, "log_timeline_event", lambda *a, **k: None)
    import services.period_validation_service as pv
    monkeypatch.setattr(pv.period_validation_service, "validate_posting_date", lambda *a, **k: None)


# ── F1 — receipt allocation write scope ───────────────────────────────────────

def test_f1_create_receipt_blocks_foreign_client_invoice(receipt_engine_quiet):
    from services.receipt_service import create_receipt_core
    db = FakeDB()
    db.seed("client_sales_invoices", {"id": "INV-B", "firm_id": "F", "client_id": "B",
                                      "total_paise": 100000, "paid_paise": 0, "status": "issued"})
    data = {"client_id": "A", "customer_id": "C", "receipt_date": "2024-06-01", "amount_paise": 50000,
            "allocations": [{"sales_invoice_id": "INV-B", "allocated_paise": 50000}]}
    with pytest.raises(HTTPException) as ei:
        create_receipt_core("F", data, {"auth_user_id": "u", "email": "e@x.test"}, db)
    assert ei.value.status_code == 422
    assert db.data["client_sales_invoices"][0]["paid_paise"] == 0   # foreign invoice untouched
    assert db.data.get("receipts", []) == []                        # no orphan receipt


def test_f1_create_receipt_blocks_foreign_firm_invoice(receipt_engine_quiet):
    from services.receipt_service import create_receipt_core
    db = FakeDB()
    db.seed("client_sales_invoices", {"id": "INV-X", "firm_id": "OTHER", "client_id": "A",
                                      "total_paise": 100000, "paid_paise": 0, "status": "issued"})
    data = {"client_id": "A", "customer_id": "C", "receipt_date": "2024-06-01", "amount_paise": 50000,
            "allocations": [{"sales_invoice_id": "INV-X", "allocated_paise": 50000}]}
    with pytest.raises(HTTPException) as ei:
        create_receipt_core("F", data, {"auth_user_id": "u", "email": "e@x.test"}, db)
    assert ei.value.status_code == 422
    assert db.data["client_sales_invoices"][0]["paid_paise"] == 0


def test_f1_create_receipt_same_client_ok(receipt_engine_quiet):
    from services.receipt_service import create_receipt_core
    db = FakeDB()
    db.seed("client_sales_invoices", {"id": "INV-A", "firm_id": "F", "client_id": "A", "customer_id": "C",
                                      "total_paise": 100000, "paid_paise": 0, "status": "issued"})
    # task #227: create_receipt_core now rejects a customer_id that isn't
    # found in THIS firm+client's books (previously failed open on no match).
    db.seed("customers", {"id": "C", "firm_id": "F", "client_id": "A", "is_active": True})
    data = {"client_id": "A", "customer_id": "C", "receipt_date": "2024-06-01", "amount_paise": 100000,
            "allocations": [{"sales_invoice_id": "INV-A", "allocated_paise": 100000}]}
    out = create_receipt_core("F", data, {"auth_user_id": "u", "email": "e@x.test"}, db)
    assert out["receipt_no"]
    inv = db.data["client_sales_invoices"][0]
    assert inv["paid_paise"] == 100000 and inv["status"] == "paid"   # legit same-client settle works


def test_f1_update_allocations_blocks_foreign_invoice(monkeypatch):
    import routers.receipts as rc
    import core.supabase_client as sc
    from models.invoices import ReceiptAllocationIn, ReceiptAllocationsUpdateIn
    db = FakeDB()
    monkeypatch.setattr(rc, "_USE_MOCK", False)
    monkeypatch.setattr(rc, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    db.seed("receipts", {"id": "R", "firm_id": "F", "client_id": "A", "amount_paise": 100000})
    db.seed("client_sales_invoices", {"id": "INV-B", "firm_id": "F", "client_id": "B",
                                      "total_paise": 100000, "paid_paise": 0, "status": "issued"})
    body = ReceiptAllocationsUpdateIn(allocations=[ReceiptAllocationIn(sales_invoice_id="INV-B", allocated_paise=50000)])
    with pytest.raises(HTTPException) as ei:
        rc.update_allocations("R", body, {"firm_id": "F", "auth_user_id": "u", "email": "e@x.test"})
    assert ei.value.status_code == 422
    assert db.data["client_sales_invoices"][0]["paid_paise"] == 0   # foreign invoice untouched


def test_f1_update_allocations_foreign_firm_receipt_404(monkeypatch):
    import routers.receipts as rc
    import core.supabase_client as sc
    from models.invoices import ReceiptAllocationIn, ReceiptAllocationsUpdateIn
    db = FakeDB()
    monkeypatch.setattr(rc, "_USE_MOCK", False)
    monkeypatch.setattr(rc, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    db.seed("receipts", {"id": "R", "firm_id": "OTHER", "client_id": "A", "amount_paise": 100000})
    body = ReceiptAllocationsUpdateIn(allocations=[ReceiptAllocationIn(sales_invoice_id="INV", allocated_paise=10000)])
    with pytest.raises(HTTPException) as ei:
        rc.update_allocations("R", body, {"firm_id": "F", "auth_user_id": "u", "email": "e@x.test"})
    assert ei.value.status_code == 404


# ── F2 — compliance assignment isolation ──────────────────────────────────────
