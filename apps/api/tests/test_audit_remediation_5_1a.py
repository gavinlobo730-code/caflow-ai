"""
Phase 5.1A — Audit remediation verification (C1 + H1–H4).

Proves each release-blocking finding is closed and behaviour is preserved:
  H1 — workload cross-firm user lookup → 404 (no PII disclosure); the route was DELETED on 7-11-2026 (POST-A-374), so its two tests went with it
  H2 — compliance_records list/get respect client-assignment scope
  H3 — receipt re-allocation recomputes paid_paise from scratch (no AR drift,
       idempotent, stable, reverts to issued on full de-allocation)
  H4 — bank settlement preview scoped to the txn's firm+client (no disclosure)

These exercise the real (non-mock) code paths via an in-memory Supabase double
and monkeypatched authz primitives (mock-mode authz is intentionally permissive).
"""
import pytest
from fastapi import HTTPException
from tests.e2e_harness import FakeDB as SharedDB


# ── In-memory Supabase double (only the chains these endpoints use) ───────────

class FakeDB:
    def __init__(self): self.data = {}
    def table(self, n): return SharedDB.over(self.data).table(n)
    def seed(self, t, row): self.data.setdefault(t, []).append(dict(row)); return row


# ── H2 — compliance assignment isolation ──────────────────────────────────────

def test_h2_list_drops_unassigned_clients(monkeypatch):
    import routers.compliance_records as cr
    import core.authz as authz
    monkeypatch.setattr(cr.compliance_record_service, "list_records",
                        lambda **k: [{"id": "1", "client_id": "A"}, {"id": "2", "client_id": "B"}])
    monkeypatch.setattr(authz, "effective_client_ids", lambda u: {"A"})   # caller assigned only to A
    out = cr.list_compliance_records(client_id=None, status=None, compliance_type=None,
                                     current_user={"firm_id": "F", "role": "Executive", "id": "u1"})
    assert {r["id"] for r in out["data"]} == {"1"}


def test_h2_list_firmwide_sees_all(monkeypatch):
    import routers.compliance_records as cr
    import core.authz as authz
    monkeypatch.setattr(cr.compliance_record_service, "list_records",
                        lambda **k: [{"id": "1", "client_id": "A"}, {"id": "2", "client_id": "B"}])
    monkeypatch.setattr(authz, "effective_client_ids", lambda u: None)    # firm-wide ⇒ no filter
    out = cr.list_compliance_records(client_id=None, status=None, compliance_type=None,
                                     current_user={"firm_id": "F", "role": "Partner", "id": "p1"})
    assert {r["id"] for r in out["data"]} == {"1", "2"}


def test_h2_get_blocks_unassigned(monkeypatch):
    import routers.compliance_records as cr
    import core.authz as authz
    monkeypatch.setattr(cr.compliance_record_service, "get_record", lambda rid, firm_id=None: {"id": rid, "client_id": "B"})
    monkeypatch.setattr(authz, "can_access_client", lambda u, c: c == "A")
    with pytest.raises(HTTPException) as ei:
        cr.get_compliance_record("rec-1", {"firm_id": "F", "role": "Executive", "id": "u1"})
    assert ei.value.status_code == 404


def test_h2_get_allows_assigned(monkeypatch):
    import routers.compliance_records as cr
    import core.authz as authz
    monkeypatch.setattr(cr.compliance_record_service, "get_record", lambda rid, firm_id=None: {"id": rid, "client_id": "A"})
    monkeypatch.setattr(authz, "can_access_client", lambda u, c: c == "A")
    out = cr.get_compliance_record("rec-1", {"firm_id": "F", "role": "Executive", "id": "u1"})
    assert out["data"]["client_id"] == "A"


# ── H3 — receipt re-allocation AR drift (exact numbers) ───────────────────────

def _realloc(rc, paise):
    from models.invoices import ReceiptAllocationIn, ReceiptAllocationsUpdateIn
    allocs = [ReceiptAllocationIn(sales_invoice_id="INV", allocated_paise=paise)] if paise > 0 else []
    body = ReceiptAllocationsUpdateIn(allocations=allocs)
    return rc.update_allocations("R", body, {"firm_id": "F", "auth_user_id": "u", "email": "e@x.test"})


def test_h3_reallocation_never_drifts(monkeypatch):
    import routers.receipts as rc
    import core.supabase_client as sc
    from services import receipt_service
    from tests.e2e_harness import FakeDB as WithTheFunctions      # moving a receipt is one database function since migration 1009
    db = WithTheFunctions()
    # Both rows carry their client, as every real row does: a settlement is written naming the document, its firm AND its client
    # (the privileged client has no row security to confine it), and refuses a document with no client.
    db.seed("client_sales_invoices", {"id": "INV", "firm_id": "F", "client_id": "C", "total_paise": 100000, "paid_paise": 0, "status": "issued"})
    db.seed("receipts", {"id": "R", "firm_id": "F", "client_id": "C", "amount_paise": 100000})
    monkeypatch.setattr(rc, "_USE_MOCK", False)
    monkeypatch.setattr(receipt_service, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(sc, "get_supabase", lambda: db)

    def inv():
        return db.rows("client_sales_invoices")[0]

    _realloc(rc, 100000)
    assert inv()["paid_paise"] == 100000 and inv()["status"] == "paid"
    # Re-allocate to a SMALLER amount — before the fix this inflated to 140000.
    _realloc(rc, 40000)
    assert inv()["paid_paise"] == 40000 and inv()["status"] == "partially_paid"
    # Repeated identical re-allocations are stable (idempotent).
    _realloc(rc, 40000)
    _realloc(rc, 40000)
    assert inv()["paid_paise"] == 40000 and inv()["status"] == "partially_paid"
    # Full de-allocation reverts to issued with zero paid.
    _realloc(rc, 0)
    assert inv()["paid_paise"] == 0 and inv()["status"] == "issued"
    # Exactly one allocation row persists after the final non-empty re-allocation.
    _realloc(rc, 70000)
    assert inv()["paid_paise"] == 70000 and len(db.rows("receipt_allocations")) == 1


# ── H4 — bank settlement preview scoping ──────────────────────────────────────

def test_h4_settlement_preview_blocks_foreign_entity():
    from services.bank_posting_service import bank_posting_service as svc
    db = FakeDB()
    db.seed("client_sales_invoices", {"id": "INV-A", "firm_id": "F", "client_id": "X",
                                      "invoice_no": "SINV-1", "total_paise": 100000, "paid_paise": 0})
    db.seed("client_sales_invoices", {"id": "INV-B", "firm_id": "OTHER", "client_id": "Y",
                                      "invoice_no": "SINV-9", "total_paise": 999999, "paid_paise": 0})
    own = {"category": "Customer Payment", "matched_entity_type": "sales_invoice",
           "matched_entity_id": "INV-A", "client_id": "X"}
    out = svc._settlement_preview(db, "F", own, 50000)
    assert out["label"] == "SINV-1" and out["total_paise"] == 100000 and out["allocate_paise"] == 50000

    # matched_entity_id points at another firm/client's invoice → nothing disclosed.
    foreign = {"category": "Customer Payment", "matched_entity_type": "sales_invoice",
               "matched_entity_id": "INV-B", "client_id": "X"}
    out2 = svc._settlement_preview(db, "F", foreign, 50000)
    assert out2["label"] is None and out2["total_paise"] == 0 and out2["allocate_paise"] == 0
