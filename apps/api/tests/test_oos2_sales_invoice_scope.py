"""
Phase 5.1C — OOS-2 closure: sales-invoice mutation endpoints are firm-scoped.

The issue/update/cancel/delete endpoints fetch the invoice by the path id; under
service-role (RLS bypassed) that fetch was NOT firm-scoped, so a firm-A user who
knew a firm-B invoice id could mutate it (issue/edit/cancel/soft-delete). The fix
scopes the fetch (and the update) to the caller's firm, so a foreign invoice now
404s with no mutation. Same-firm behaviour is covered by the existing sales-cycle
regression suite.
"""
import pytest
from fastapi import HTTPException

from models.invoices import SalesInvoiceUpdateIn
from tests.e2e_harness import FakeDB as SharedDB
from services.sales_invoices import invoice_creation
from tests import seams

ITS_CLIENTS = {"F": ["A"]}


class FakeDB:
    def __init__(self): self.data = {}
    def table(self, n): return SharedDB.over(self.data).table(n)
    def rpc(self, fn, params=None): return SharedDB.over(self.data).rpc(fn, params)
    def seed(self, t, row): self.data.setdefault(t, []).append(dict(row)); return row


def _setup(monkeypatch, invoice_firm):
    """An invoice owned by `invoice_firm`."""
    import routers.sales_invoices as si
    import core.supabase_client as sc
    db = FakeDB()
    db.seed("client_sales_invoices", {
        "id": "INV", "firm_id": invoice_firm, "client_id": "A", "status": "draft",
        "total_paise": 100000, "paid_paise": 0, "invoice_no": "S1", "deleted_at": None})
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    return si, db


ITS_CLIENTS = {"F": ["A"]}
_CALLER = {"firm_id": "F", "id": "u", "auth_user_id": "u", "email": "e@x.test", "role": "Partner"}


def test_oos2_issue_foreign_firm_404(monkeypatch):
    si, db = _setup(monkeypatch, invoice_firm="OTHER")
    with pytest.raises(HTTPException) as ei:
        si.issue_invoice("INV", _CALLER)
    assert ei.value.status_code == 404
    assert db.data["client_sales_invoices"][0]["status"] == "draft"   # untouched


def test_oos2_update_foreign_firm_404(monkeypatch):
    si, db = _setup(monkeypatch, invoice_firm="OTHER")
    with pytest.raises(HTTPException) as ei:
        si.update_invoice("INV", SalesInvoiceUpdateIn(notes="hijack"), _CALLER)
    assert ei.value.status_code == 404
    assert db.data["client_sales_invoices"][0].get("notes") is None    # not mutated


def test_oos2_cancel_foreign_firm_404(monkeypatch):
    si, db = _setup(monkeypatch, invoice_firm="OTHER")
    with pytest.raises(HTTPException) as ei:
        si.cancel_invoice("INV", _CALLER)
    assert ei.value.status_code == 404
    assert db.data["client_sales_invoices"][0]["status"] == "draft"


def test_oos2_delete_foreign_firm_404(monkeypatch):
    si, db = _setup(monkeypatch, invoice_firm="OTHER")
    with pytest.raises(HTTPException) as ei:
        si.delete_invoice("INV", _CALLER)
    assert ei.value.status_code == 404
    assert db.data["client_sales_invoices"][0]["deleted_at"] is None    # not soft-deleted


def _stub_cancel_accounting(monkeypatch):
    """This file asserts tenant SCOPE only. Cancellation's accounting side-effects
    (FY-lock check + kernel reversal) are exercised in test_invoice_cancellation.py;
    stub them here so the same-firm path proves scope without the real services."""
    import services.period_validation_service as pvs
    import services.phase2_journal_service as pjs
    monkeypatch.setattr(pvs.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(pjs.phase2_journal_service, "reverse_entry", lambda *a, **k: "REV")


def test_oos2_same_firm_cancel_succeeds(monkeypatch):
    si, db = _setup(monkeypatch, invoice_firm="F")
    # A realistic issued invoice carries its posted journal; cancel reverses it.
    db.data["client_sales_invoices"][0]["status"] = "issued"
    db.data["client_sales_invoices"][0]["journal_entry_id"] = "J1"
    _stub_cancel_accounting(monkeypatch)
    seams.put(monkeypatch, "sales_invoices", "log_event", lambda *a, **k: None)
    monkeypatch.setattr(invoice_creation.timeline_service, "log_timeline_event", lambda *a, **k: None)
    si.cancel_invoice("INV", _CALLER)
    assert db.data["client_sales_invoices"][0]["status"] == "cancelled"   # same-firm still works
