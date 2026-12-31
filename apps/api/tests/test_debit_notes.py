"""
Production Readiness Phase 5 — debit notes (vendor purchase returns; audit H23).

A debit note relieves the linked bill's payable in the AP SUB-LEDGER (debited_paise
+ debit_note_allocations) and posts a kernel journal (Dr AP / Cr Purchases / Cr GST
Input), so the sub-ledger, the GL AP control and the vendor statement reconcile:
  bill net outstanding = net_payable − paid − debited.
"""
import pytest
from fastapi import HTTPException

import routers.purchase_bills as pb
from services.purchase_bills import bill_creation
import routers.debit_notes as dn
import routers.vendors as ve
from models.invoices import PurchaseBillIn, PurchaseBillLineIn
from models.invoices import InvoiceLineIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa, coa_id, account_balance, trial_balance

FIRM = "FIRM-A"
CALLER = {"firm_id": FIRM, "id": "u", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}


def _setup(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pb, dn, ve])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": "27AAAAA0000A1Z2", "financial_year_start": "2025-04-01"})
    db.seed("vendors", {"id": "VEND1", "firm_id": FIRM, "client_id": "CLI", "name": "Supplier",
                        "state_code": "27", "gstin": "27CCCCC2222C1Z5", "tds_applicable": False,
                        "opening_balance_paise": 0})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": "CLI",
                                  "name": "Materials", "kind": "good"})
    return db


def _received_bill(db, no="BILL-1", rate=1_00000):
    res = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND1", bill_date="2025-06-01", bill_no=no,
        lines=[PurchaseBillLineIn(description="mat", rate_paise=rate, quantity=1, gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert res["success"] is True
    bill_id = res["data"]["id"]
    assert pb.receive_purchase_bill(bill_id, CALLER)["success"] is True
    return bill_id, res["data"]["net_payable_paise"]


def _create_dn(db, bill_id, rate, no="DN-1"):
    res = dn.create_debit_note(dn.DebitNoteIn(
        goods_returned=True, client_id="CLI", vendor_id="VEND1", debit_note_date="2025-06-05",
        purchase_bill_id=bill_id,
        lines=[InvoiceLineIn(description="return", quantity=1, rate_paise=rate, gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert res["success"] is True
    return res["data"]["id"], res["data"]["total_paise"]


def _bill(db, bill_id):
    return next(b for b in db.rows("purchase_bills") if b["id"] == bill_id)


def _ap(db):
    return account_balance(db, coa_id(db, FIRM, "ap"))


def test_debit_note_relieves_payable_and_reconciles(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, net_payable = _received_bill(db, rate=1_00000)      # net_payable 118000
    assert _ap(db) == -net_payable                              # AP credited by the bill
    dn_id, dn_total = _create_dn(db, bill_id, rate=20000)        # 20000 @18% = 23600
    assert dn.issue_debit_note(dn_id, CALLER)["success"] is True

    bill = _bill(db, bill_id)
    assert bill["debited_paise"] == dn_total                     # sub-ledger
    net_out = net_payable - int(bill.get("paid_paise") or 0) - bill["debited_paise"]
    assert net_out == net_payable - dn_total                     # 94400
    assert _ap(db) == -(net_payable - dn_total)                  # GL AP control moved
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]
    assert any(a["debit_note_id"] == dn_id and a["allocated_paise"] == dn_total
               for a in db.rows("debit_note_allocations"))
    # What is still open on the bill reflects the relief.
    assert bill["outstanding_paise"] == net_payable - dn_total


def test_issue_debit_note_propagates_journal_http_exception(monkeypatch):
    """A deliberate business-rule rejection from the journal kernel (e.g. a
    locked-FY check firing at posting time) carries a real, actionable
    status+message the CA needs (task #97) — the rollback must still run, but
    the exception itself must propagate as-is, not get collapsed into the
    generic "Please try again" (retrying identical input would never succeed)."""
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db, rate=1_00000)
    dn_id, _ = _create_dn(db, bill_id, rate=20000)

    import services.phase2_journal_service as pjs
    def _boom(*a, **k):
        raise HTTPException(status_code=422, detail="Financial year 2025-26 is locked for posting.")
    monkeypatch.setattr(pjs.phase2_journal_service, "journal_for_debit_note", _boom)

    with pytest.raises(HTTPException) as e:
        dn.issue_debit_note(dn_id, CALLER)
    assert e.value.status_code == 422
    assert "locked" in e.value.detail.lower()
    bill = _bill(db, bill_id)
    assert bill["debited_paise"] == 0   # rollback ran — bill not left partially applied


def test_receive_purchase_bill_propagates_journal_http_exception(monkeypatch):
    """Same task #97 fix, applied to receiving a purchase bill: the kernel's
    rejection must propagate with its real status+detail, not the generic
    "Please try again" — and the bill must roll back to draft."""
    db = _setup(monkeypatch)
    res = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND1", bill_date="2025-06-01", bill_no="BILL-2",
        lines=[PurchaseBillLineIn(description="mat", rate_paise=1_00000, quantity=1,
                                   gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert res["success"] is True
    bill_id = res["data"]["id"]

    import services.phase2_journal_service as pjs
    def _boom(*a, **k):
        raise HTTPException(status_code=422, detail="Financial year 2025-26 is locked for posting.")
    monkeypatch.setattr(pjs.phase2_journal_service, "journal_for_purchase_bill", _boom)

    with pytest.raises(HTTPException) as e:
        pb.receive_purchase_bill(bill_id, CALLER)
    assert e.value.status_code == 422
    assert "locked" in e.value.detail.lower()
    bill = _bill(db, bill_id)
    assert bill["status"] == "draft"   # rollback ran — bill not left "received" with no GL entry


def test_full_debit_note_marks_bill_paid(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, net_payable = _received_bill(db, rate=1_00000)
    # Debit note for the full net payable (taxable chosen so total == net_payable).
    dn_id, dn_total = _create_dn(db, bill_id, rate=1_00000)      # 118000 == net_payable
    assert dn_total == net_payable
    assert dn.issue_debit_note(dn_id, CALLER)["success"] is True
    assert _bill(db, bill_id)["status"] == "paid"
    assert _ap(db) == 0
    assert _bill(db, bill_id)["outstanding_paise"] == 0


def test_debit_note_exceeding_outstanding_rejected(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, net_payable = _received_bill(db, rate=1_00000)      # outstanding 118000
    dn_id, _ = _create_dn(db, bill_id, rate=2_00000)             # 236000 > 118000
    with pytest.raises(HTTPException) as ex:
        dn.issue_debit_note(dn_id, CALLER)
    assert ex.value.status_code == 422
    assert _bill(db, bill_id).get("debited_paise", 0) == 0      # nothing applied
    assert not db.rows("debit_note_allocations")


def test_create_debit_note_computes_gst_from_percent(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    _dn_id, total = _create_dn(db, bill_id, rate=1_00000)
    assert total == 1_18000                                     # 100000 + 18% GST


# ── GET single / PATCH (feature-parity build: dedicated edit page + drawer) ──

def test_get_single_debit_note_returns_lines(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    dn_id, total = _create_dn(db, bill_id, rate=20000)
    res = dn.get_debit_note(dn_id, CALLER)
    assert res["success"] is True
    assert res["data"]["id"] == dn_id
    assert res["data"]["total_paise"] == total
    assert len(res["data"]["lines"]) == 1
    assert res["data"]["lines"][0]["description"] == "return"


def test_patch_draft_debit_note_recomputes_totals_from_new_lines(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    dn_id, _ = _create_dn(db, bill_id, rate=20000)               # 23600
    res = dn.update_debit_note(dn_id, dn.DebitNoteUpdateIn(
        lines=[InvoiceLineIn(description="return more", quantity=1, rate_paise=50000,
                              gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert res["success"] is True
    assert res["data"]["total_paise"] == 59000                   # 50000 + 18%
    assert len(res["data"]["lines"]) == 1
    assert res["data"]["lines"][0]["description"] == "return more"
    # Persisted, not just returned — a fresh GET sees the same total.
    assert dn.get_debit_note(dn_id, CALLER)["data"]["total_paise"] == 59000


def test_patch_notes_and_document_url_allowed_on_issued_note(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    dn_id, _ = _create_dn(db, bill_id, rate=20000)
    assert dn.issue_debit_note(dn_id, CALLER)["success"] is True
    res = dn.update_debit_note(dn_id, dn.DebitNoteUpdateIn(
        notes="internal note", document_url="FIRM-A/CLI/debit_note/x.pdf",
    ), CALLER)
    assert res["success"] is True
    assert res["data"]["notes"] == "internal note"
    assert res["data"]["document_url"] == "FIRM-A/CLI/debit_note/x.pdf"


def test_patch_lines_rejected_on_issued_note(monkeypatch):
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    dn_id, _ = _create_dn(db, bill_id, rate=20000)
    assert dn.issue_debit_note(dn_id, CALLER)["success"] is True
    with pytest.raises(HTTPException) as ex:
        dn.update_debit_note(dn_id, dn.DebitNoteUpdateIn(
            lines=[InvoiceLineIn(description="x", quantity=1, rate_paise=1000,
                                  gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
        ), CALLER)
    assert ex.value.status_code == 422


def test_line_unit_persists_on_create_and_edit(monkeypatch):
    # _compute_lines previously never read ln.get("unit") at all, so every
    # line's unit silently landed NULL regardless of what the editor sent —
    # unlike sales_invoices.py/purchase_bills.py, which always did.
    db = _setup(monkeypatch)
    bill_id, _ = _received_bill(db)
    res = dn.create_debit_note(dn.DebitNoteIn(
        goods_returned=True, client_id="CLI", vendor_id="VEND1", debit_note_date="2025-06-05",
        purchase_bill_id=bill_id,
        lines=[InvoiceLineIn(description="return", quantity=2, unit="KGS", rate_paise=20000,
                              gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert res["success"] is True
    dn_id = res["data"]["id"]
    assert res["data"]["lines"][0]["unit"] == "KGS"
    assert dn.get_debit_note(dn_id, CALLER)["data"]["lines"][0]["unit"] == "KGS"

    upd = dn.update_debit_note(dn_id, dn.DebitNoteUpdateIn(
        lines=[InvoiceLineIn(description="return", quantity=2, unit="BOX", rate_paise=20000,
                              gst_rate_percent=18.0, service_catalogue_id="SVC-1")],
    ), CALLER)
    assert upd["success"] is True
    assert upd["data"]["lines"][0]["unit"] == "BOX"
    assert dn.get_debit_note(dn_id, CALLER)["data"]["lines"][0]["unit"] == "BOX"
