"""
Multi-invoice bank allocation — end to end.

A single bank transaction can now settle MULTIPLE sales invoices (AR, a credit
transaction -> a receipt with receipt_allocations, the existing engine) or
MULTIPLE purchase bills (AP, a debit transaction -> a NEW purchase_payment with
purchase_payment_allocations, migration 226) in one settlement, instead of only
matching 1:1. These tests drive the REAL engines (services.purchase_payment_service,
services.bank_posting_service.match_and_settle_multi, services.reversal_service)
against the shared FakeDB harness so the accounting is actually computed, not mocked.
"""
import pytest
from fastapi import HTTPException

from models.parties import CustomerIn, VendorIn
from models.invoices import SalesInvoiceIn, InvoiceLineIn, PurchaseBillIn, PurchaseBillLineIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa, trial_balance, account_balance, coa_id
from services.purchase_bills import bill_creation

FIRM = "FIRM-MULTI"
CALLER = {"firm_id": FIRM, "id": "u1", "auth_user_id": "u1", "email": "ca@f.test", "role": "Partner"}


def _setup(monkeypatch):
    import routers.customers as cu
    import routers.vendors as ve
    import routers.sales_invoices as si
    import routers.purchase_bills as pb
    import services.receipt_service as rs
    import services.purchase_payment_service as pps
    import services.bank_posting_service as bps
    import services.reversal_service as rvs

    db = FakeDB()
    wire_e2e(monkeypatch, db, [cu, ve, si, pb, rs, pps])
    # bank_posting_service / reversal_service have no _USE_MOCK flag (always
    # db-driven) but DO import period_validation_service — neutralise it the
    # same way wire_e2e does for the others.
    monkeypatch.setattr(bps.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(rvs.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(bps.timeline_service, "log", lambda *a, **k: None)

    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": "27ABCDE1234F1Z5"})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": "CLI",
                                  "name": "Services", "kind": "service"})
    return cu, ve, si, pb, db


def _invoice(si, cust_id, amount_paise, invoice_no):
    """Issue a plain (no-GST-line simplification via a single rated line) invoice
    for exactly amount_paise total by using a GST-free line rate == amount_paise."""
    inv = si.create_invoice(SalesInvoiceIn(
        client_id="CLI", customer_id=cust_id, invoice_date="2026-06-01", invoice_no=invoice_no,
        lines=[InvoiceLineIn(service_catalogue_id="SVC-1", description="Svc", hsn_sac="9982",
                             quantity=1, rate_paise=amount_paise, gst_rate_percent=0.0)]), CALLER)["data"]
    si.issue_invoice(inv["id"], CALLER)
    return inv


def _bill(pb, vend_id, amount_paise, bill_no):
    bill = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id=vend_id, bill_date="2026-06-01", bill_no=bill_no,
        lines=[PurchaseBillLineIn(service_catalogue_id="SVC-1", description="svc", rate_paise=amount_paise,
                                  quantity=1, gst_rate_percent=0.0)]), CALLER)["data"]
    pb.receive_purchase_bill(bill["id"], CALLER)
    return bill


def _enable_multi_currency(db, monkeypatch):
    monkeypatch.setenv("MULTI_CURRENCY_ENABLED", "true")
    db.seed("firms", {"id": FIRM, "multi_currency_entitled": True})
    db.seed("clients", {"id": "CLI2", "firm_id": FIRM, "gstin": "27ABCDE5678F1Z5",
                        "functional_currency": "INR", "multi_currency_enabled": True})
    db.seed("currencies", {"code": "USD", "symbol": "$", "display_name": "US Dollar", "minor_unit": 2, "is_active": True})
    db.seed("currencies", {"code": "INR", "symbol": "₹", "display_name": "Indian Rupee", "minor_unit": 2, "is_active": True})
    seed_standard_coa(db, FIRM, "CLI2")
    db.seed("service_catalogue", {"id": "SVC-FX", "firm_id": FIRM, "client_id": "CLI2",
                                  "name": "Export Services", "kind": "service"})


def _usd_bill(pb, vend_id, rate, cents, bill_no):
    bill = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI2", vendor_id=vend_id, bill_date="2025-06-01", bill_no=bill_no,
        currency="USD", exchange_rate=str(rate),
        lines=[PurchaseBillLineIn(service_catalogue_id="SVC-FX", description="svc", rate_paise=cents,
                                  quantity=1, gst_rate_percent=0.0)]), CALLER)["data"]
    pb.receive_purchase_bill(bill["id"], CALLER)
    return bill


def _txn(db, amount_paise, is_credit, reference_no="STMT-1"):
    return db.seed("bank_transactions", {
        "firm_id": FIRM, "client_id": "CLI", "transaction_date": "2026-06-15",
        "description": "Bulk settlement", "reference_no": reference_no,
        "debit_paise": 0 if is_credit else amount_paise,
        "credit_paise": amount_paise if is_credit else 0,
        "balance_paise": 0, "match_status": "unmatched",
    })


# ── AP: domestic multi-bill payment (purchase_payment_service.create_payment_core) ──

def test_multi_bill_payment_settles_two_bills_fully(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Acme Supplies", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-1")
    bill2 = _bill(pb, vend["id"], 50_000, "BILL-2")

    payment = pps.create_payment_core(FIRM, {
        "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
        "amount_paise": 150_000, "payment_mode": "bank",
        "allocations": [
            {"purchase_bill_id": bill1["id"], "allocated_paise": 100_000},
            {"purchase_bill_id": bill2["id"], "allocated_paise": 50_000},
        ],
    }, CALLER, db)

    assert payment["unallocated_paise"] == 0
    assert payment["purchase_bill_id"] is None   # multi-bill => allocations table, not the legacy FK
    allocs = db.table("purchase_payment_allocations").select("*").eq("purchase_payment_id", payment["id"]).execute().data
    assert {(a["purchase_bill_id"], a["allocated_paise"]) for a in allocs} == {
        (bill1["id"], 100_000), (bill2["id"], 50_000),
    }

    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    b2 = db.table("purchase_bills").select("*").eq("id", bill2["id"]).execute().data[0]
    assert b1["paid_paise"] == 100_000 and b1["status"] == "paid"
    assert b2["paid_paise"] == 50_000 and b2["status"] == "paid"

    # Dr Trade Payables 150,000 / Cr Bank 150,000 — one balanced journal.
    lines = db.table("journal_lines").select("*").eq("journal_entry_id", payment["journal_entry_id"]).execute().data
    assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines) == 150_000


def test_multi_bill_payment_partial_allocation_leaves_unallocated(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Beta Traders", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-3")

    payment = pps.create_payment_core(FIRM, {
        "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
        "amount_paise": 130_000, "payment_mode": "bank",
        "allocations": [{"purchase_bill_id": bill1["id"], "allocated_paise": 100_000}],
    }, CALLER, db)

    assert payment["unallocated_paise"] == 30_000
    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    assert b1["paid_paise"] == 100_000 and b1["status"] == "paid"
    # The full cash amount (including the unallocated advance) still hits Trade Payables/Bank.
    lines = db.table("journal_lines").select("*").eq("journal_entry_id", payment["journal_entry_id"]).execute().data
    assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines) == 130_000


def test_multi_bill_payment_rejects_over_allocation(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Gamma Co", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-4")

    with pytest.raises(HTTPException) as exc:
        pps.create_payment_core(FIRM, {
            "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
            "amount_paise": 50_000, "payment_mode": "bank",
            "allocations": [{"purchase_bill_id": bill1["id"], "allocated_paise": 100_000}],
        }, CALLER, db)
    assert exc.value.status_code == 422
    assert "exceeds payment amount" in exc.value.detail


def test_multi_bill_payment_rejects_allocation_exceeding_bill_outstanding(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Delta Ltd", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-5")

    with pytest.raises(HTTPException) as exc:
        pps.create_payment_core(FIRM, {
            "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
            "amount_paise": 150_000, "payment_mode": "bank",
            "allocations": [{"purchase_bill_id": bill1["id"], "allocated_paise": 150_000}],
        }, CALLER, db)
    assert exc.value.status_code == 422
    assert "more is allocated to it than it has left to pay" in exc.value.detail


# ── Bank multi-match: AR (credit txn -> multiple invoices, one receipt) ──────────

def test_bank_multi_match_settles_two_invoices_via_one_receipt(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="United Traders", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 60_000, "INV-BULK-1")
    inv2 = _invoice(si, cust["id"], 40_000, "INV-BULK-2")
    txn = _txn(db, 100_000, is_credit=True)

    result = bps.bank_posting_service.match_and_settle_multi(
        db, FIRM, txn["id"], "sales_invoice",
        [{"entity_id": inv1["id"], "allocated_paise": 60_000},
         {"entity_id": inv2["id"], "allocated_paise": 40_000}],
        actor=CALLER,
    )
    assert result["matched_entity_type"] == "receipt"
    assert result["allocations_count"] == 2

    txn_row = db.table("bank_transactions").select("*").eq("id", txn["id"]).execute().data[0]
    assert txn_row["match_status"] == "posted"
    assert txn_row["matched_entity_id"] == result["matched_entity_id"]
    assert txn_row["posted_journal_id"] == result["journal_entry_id"]

    inv1_row = db.table("client_sales_invoices").select("*").eq("id", inv1["id"]).execute().data[0]
    inv2_row = db.table("client_sales_invoices").select("*").eq("id", inv2["id"]).execute().data[0]
    assert inv1_row["status"] == "paid" and inv2_row["status"] == "paid"

    # Exactly ONE journal for this cash movement — Dr Bank 100,000 / Cr Trade Receivables 100,000.
    lines = db.table("journal_lines").select("*").eq("journal_entry_id", result["journal_entry_id"]).execute().data
    assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines) == 100_000


def test_bank_multi_match_rejects_mixed_customers(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust1 = cu.create_customer(CustomerIn(client_id="CLI", name="Cust A", state_code="27"), CALLER)["data"]
    cust2 = cu.create_customer(CustomerIn(client_id="CLI", name="Cust B", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust1["id"], 60_000, "INV-MIX-1")
    inv2 = _invoice(si, cust2["id"], 40_000, "INV-MIX-2")
    txn = _txn(db, 100_000, is_credit=True)

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 60_000},
             {"entity_id": inv2["id"], "allocated_paise": 40_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 422
    assert "SAME customer/vendor" in exc.value.detail


def test_bank_multi_match_rejects_wrong_direction(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="Cust C", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 60_000, "INV-DIR-1")
    txn = _txn(db, 60_000, is_credit=False)   # a DEBIT (money leaving) can't settle a sales invoice

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 60_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 422
    assert "cannot settle sales invoices" in exc.value.detail


def test_bank_multi_match_rejects_already_posted_transaction(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="Cust D", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 60_000, "INV-DUP-1")
    txn = _txn(db, 60_000, is_credit=True)
    db.table("bank_transactions").update({"match_status": "posted"}).eq("id", txn["id"]).execute()

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 60_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 409


# ── task #220: double-submit race guard ──────────────────────────────────────

def test_bank_multi_match_rejects_concurrent_claim(monkeypatch):
    """The top-level guard only checked match_status == 'posted', not 'matched'
    — a second near-simultaneous call that read the txn BEFORE a concurrent
    winner's compare-and-set claim would still pass it. Simulates the race by
    setting match_status to the same 'matched' claim state a winning call
    would set (before it creates its receipt/payment), and confirms a second
    call is rejected rather than creating its own independent receipt/journal."""
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="Cust E", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 60_000, "INV-RACE-1")
    txn = _txn(db, 60_000, is_credit=True)
    db.table("bank_transactions").update({"match_status": "matched"}).eq("id", txn["id"]).execute()

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 60_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 409
    assert db.table("receipts").select("*").eq("client_id", "CLI").execute().data == []


def test_bank_multi_match_claim_prevents_double_posting_when_second_call_races_in(monkeypatch):
    """Directly proves the CAS claim: once match_and_settle_multi has claimed
    the transaction (match_status flipped from 'unmatched' -> 'matched'), a
    second call racing in with the SAME stale 'unmatched' read it captured
    before the claim is rejected — not just a call that happens to read the
    post-claim state (covered by the test above)."""
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="Cust F", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 30_000, "INV-RACE-2A")
    _invoice(si, cust["id"], 30_000, "INV-RACE-2B")
    txn = _txn(db, 30_000, is_credit=True)

    original_claim_update = db.table

    def racing_update(name):
        q = original_claim_update(name)
        if name == "bank_transactions" and not racing_update.fired:
            racing_update.fired = True
            # Simulate a second request's CAS claim winning the race a moment
            # after this call already read raw_match_status="unmatched" but
            # before its own claim executes.
            db.table("bank_transactions").update({"match_status": "matched"}).eq("id", txn["id"]).execute()
        return q
    racing_update.fired = False
    monkeypatch.setattr(db, "table", racing_update)

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 30_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 409
    assert db.table("receipts").select("*").eq("client_id", "CLI").execute().data == []
    inv1_row = db.table("client_sales_invoices").select("*").eq("id", inv1["id"]).execute().data[0]
    assert inv1_row["status"] != "paid"   # never settled


def test_bank_multi_match_releases_claim_on_settlement_failure(monkeypatch):
    """A failed settlement (business-rule rejection deep inside
    create_receipt_core) must not leave the transaction stuck 'matched' with
    no receipt behind it — the claim is released so the CA can retry."""
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    import services.receipt_service as rs
    cust = cu.create_customer(CustomerIn(client_id="CLI", name="Cust G", state_code="27"), CALLER)["data"]
    inv1 = _invoice(si, cust["id"], 60_000, "INV-FAIL-1")
    txn = _txn(db, 60_000, is_credit=True)

    real_create_receipt_core = rs.create_receipt_core

    def _boom(*a, **k):
        raise HTTPException(status_code=422, detail="simulated settlement failure")
    monkeypatch.setattr(rs, "create_receipt_core", _boom)

    with pytest.raises(HTTPException) as exc:
        bps.bank_posting_service.match_and_settle_multi(
            db, FIRM, txn["id"], "sales_invoice",
            [{"entity_id": inv1["id"], "allocated_paise": 60_000}],
            actor=CALLER,
        )
    assert exc.value.status_code == 422

    txn_row = db.table("bank_transactions").select("*").eq("id", txn["id"]).execute().data[0]
    assert txn_row["match_status"] == "unmatched"   # released, not stuck "matched"

    # Retry (without the simulated failure) now succeeds.
    monkeypatch.setattr(rs, "create_receipt_core", real_create_receipt_core)
    result = bps.bank_posting_service.match_and_settle_multi(
        db, FIRM, txn["id"], "sales_invoice",
        [{"entity_id": inv1["id"], "allocated_paise": 60_000}],
        actor=CALLER,
    )
    assert result["match_status"] == "posted"


# ── Bank multi-match: AP (debit txn -> multiple bills, one payment) ──────────────

def test_bank_multi_match_settles_two_bills_via_one_payment(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Vendor Bulk", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 70_000, "BILL-BULK-1")
    bill2 = _bill(pb, vend["id"], 30_000, "BILL-BULK-2")
    txn = _txn(db, 100_000, is_credit=False)

    result = bps.bank_posting_service.match_and_settle_multi(
        db, FIRM, txn["id"], "purchase_bill",
        [{"entity_id": bill1["id"], "allocated_paise": 70_000},
         {"entity_id": bill2["id"], "allocated_paise": 30_000}],
        actor=CALLER,
    )
    assert result["matched_entity_type"] == "purchase_payment"

    txn_row = db.table("bank_transactions").select("*").eq("id", txn["id"]).execute().data[0]
    assert txn_row["match_status"] == "posted"
    assert txn_row["matched_entity_id"] == result["matched_entity_id"]

    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    b2 = db.table("purchase_bills").select("*").eq("id", bill2["id"]).execute().data[0]
    assert b1["status"] == "paid" and b2["status"] == "paid"

    lines = db.table("journal_lines").select("*").eq("journal_entry_id", result["journal_entry_id"]).execute().data
    assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines) == 100_000


# ── Reversal of a multi-bill payment ─────────────────────────────────────────────

def test_reverse_multi_bill_payment_rolls_back_both_bills(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    import services.reversal_service as rvs
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Epsilon Inc", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-REV-1")
    bill2 = _bill(pb, vend["id"], 50_000, "BILL-REV-2")
    ap_after_bills = account_balance(db, coa_id(db, FIRM, "ap"))

    payment = pps.create_payment_core(FIRM, {
        "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
        "amount_paise": 150_000, "payment_mode": "bank",
        "allocations": [
            {"purchase_bill_id": bill1["id"], "allocated_paise": 100_000},
            {"purchase_bill_id": bill2["id"], "allocated_paise": 50_000},
        ],
    }, CALLER, db)

    result = rvs.reverse_payment(db, FIRM, payment["id"], "2026-06-25", created_by=CALLER["id"])
    assert result["reversed"] is True
    assert set(result["bills_adjusted"]) == {bill1["id"], bill2["id"]}

    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    b2 = db.table("purchase_bills").select("*").eq("id", bill2["id"]).execute().data[0]
    assert b1["paid_paise"] == 0 and b1["status"] == "received"
    assert b2["paid_paise"] == 0 and b2["status"] == "received"
    assert account_balance(db, coa_id(db, FIRM, "ap")) == ap_after_bills   # AP restored

    pay_row = db.table("purchase_payments").select("*").eq("id", payment["id"]).execute().data[0]
    assert pay_row["is_reversed"] is True
    allocs = db.table("purchase_payment_allocations").select("*").eq("purchase_payment_id", payment["id"]).execute().data
    assert all(a["is_voided"] for a in allocs)


def test_reverse_multi_bill_payment_rejects_double_reversal(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    import services.reversal_service as rvs
    vend = ve.create_vendor(VendorIn(client_id="CLI", name="Zeta LLP", state_code="27"), CALLER)["data"]
    bill1 = _bill(pb, vend["id"], 100_000, "BILL-REV-3")

    payment = pps.create_payment_core(FIRM, {
        "client_id": "CLI", "vendor_id": vend["id"], "payment_date": "2026-06-20",
        "amount_paise": 100_000, "payment_mode": "bank",
        "allocations": [{"purchase_bill_id": bill1["id"], "allocated_paise": 100_000}],
    }, CALLER, db)

    rvs.reverse_payment(db, FIRM, payment["id"], "2026-06-25", created_by=CALLER["id"])
    with pytest.raises(HTTPException) as exc:
        rvs.reverse_payment(db, FIRM, payment["id"], "2026-06-26", created_by=CALLER["id"])
    assert exc.value.status_code == 422


# ── AP: foreign-currency multi-bill payment (realized FX) ───────────────────────

def test_multi_bill_foreign_payment_settles_two_bills_with_realized_fx(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.purchase_payment_service as pps
    _enable_multi_currency(db, monkeypatch)
    vend = ve.create_vendor(VendorIn(client_id="CLI2", name="US Vendor", state_code="27"), CALLER)["data"]
    # Two $1,000 bills booked at 80 -> AP ₹80,000 each (₹160,000 total booked).
    # AP is credit-normal, so account_balance (debit - credit) reads negative.
    bill1 = _usd_bill(pb, vend["id"], 80.0, 100000, "USB-1")
    bill2 = _usd_bill(pb, vend["id"], 80.0, 100000, "USB-2")
    assert account_balance(db, coa_id(db, FIRM, "ap", "CLI2")) == -16_000_000

    # Pay both bills in full, $2,000 total, at a WORSE rate (83) -> a realized loss.
    payment = pps.create_payment_core(FIRM, {
        "client_id": "CLI2", "vendor_id": vend["id"], "payment_date": "2025-07-01",
        "amount_paise": 200000, "payment_mode": "bank", "currency": "USD", "exchange_rate": "83.0",
        "allocations": [
            {"purchase_bill_id": bill1["id"], "allocated_paise": 100000},
            {"purchase_bill_id": bill2["id"], "allocated_paise": 100000},
        ],
    }, CALLER, db)

    # Both bills relieved EXACTLY at their booked rate (₹160,000 total), not the
    # cash rate — the extra ₹6,000 paid is a realized FX LOSS, not extra AP relief.
    assert account_balance(db, coa_id(db, FIRM, "ap", "CLI2")) == 0
    assert account_balance(db, coa_id(db, FIRM, "bank", "CLI2")) == -16_600_000   # cash paid at R1
    assert account_balance(db, coa_id(db, FIRM, "fx_realized", "CLI2")) == 600_000  # debit = loss
    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    b2 = db.table("purchase_bills").select("*").eq("id", bill2["id"]).execute().data[0]
    assert b1["status"] == "paid" and b2["status"] == "paid"
    tb = trial_balance(db, FIRM, "CLI2")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]

    allocs = db.table("purchase_payment_allocations").select("*").eq("purchase_payment_id", payment["id"]).execute().data
    # Allocations are recorded at the BOOKED-rate relief (₹80,000 each), not the cash rate.
    assert {a["allocated_paise"] for a in allocs} == {8_000_000}
    assert len(allocs) == 2


def test_bank_multi_match_foreign_bills(monkeypatch):
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    _enable_multi_currency(db, monkeypatch)
    vend = ve.create_vendor(VendorIn(client_id="CLI2", name="US Vendor 2", state_code="27"), CALLER)["data"]
    bill1 = _usd_bill(pb, vend["id"], 80.0, 60000, "USB-3")
    bill2 = _usd_bill(pb, vend["id"], 80.0, 40000, "USB-4")
    txn = db.seed("bank_transactions", {
        "firm_id": FIRM, "client_id": "CLI2", "transaction_date": "2025-07-01",
        # The bank took Rs 82,500 for the USD 1,000: 82.5 to a dollar, against bills booked at 80.
        "description": "USD wire", "reference_no": "WIRE-1",
        "debit_paise": 8_250_000, "credit_paise": 0, "balance_paise": 0, "match_status": "unmatched",
    })

    result = bps.bank_posting_service.match_and_settle_multi(
        db, FIRM, txn["id"], "purchase_bill",
        [{"entity_id": bill1["id"], "allocated_paise": 60000},
         {"entity_id": bill2["id"], "allocated_paise": 40000}],
        currency="USD", actor=CALLER,
    )
    assert result["matched_entity_type"] == "purchase_payment"
    paid = db.table("purchase_payments").select("*").eq("id", result["matched_entity_id"]).execute().data[0]
    assert (paid["amount_paise"], paid["txn_amount"], float(paid["exchange_rate"])) == (8_250_000, 100_000, 82.5)
    assert account_balance(db, coa_id(db, FIRM, "bank", "CLI2")) == -8_250_000     # the line's own rupees, to the paisa
    assert account_balance(db, coa_id(db, FIRM, "fx_realized", "CLI2")) == 250_000
    b1 = db.table("purchase_bills").select("*").eq("id", bill1["id"]).execute().data[0]
    b2 = db.table("purchase_bills").select("*").eq("id", bill2["id"]).execute().data[0]
    assert b1["status"] == "paid" and b2["status"] == "paid"
    tb = trial_balance(db, FIRM, "CLI2")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


@pytest.mark.parametrize("extra, said", [
    ({"exchange_rate": "80.0"}, ["1,000.00 USD at 80 is ₹80,000", "this bank line is ₹82,500"]),
    ({"tds_paise": 5_000}, ["stated in USD and in rupees", "Receipts"]),
])
def test_a_rupee_line_is_never_read_as_dollars(monkeypatch, extra, said):
    """The dialog used to send the line's rupees as if they were dollars, with a typed rate on top (POST-A-585)."""
    cu, ve, si, pb, db = _setup(monkeypatch)
    import services.bank_posting_service as bps
    _enable_multi_currency(db, monkeypatch)
    vend = ve.create_vendor(VendorIn(client_id="CLI2", name="US Vendor 3", state_code="27"), CALLER)["data"]
    bill = _usd_bill(pb, vend["id"], 80.0, 100000, "USB-5")
    txn = db.seed("bank_transactions", {
        "firm_id": FIRM, "client_id": "CLI2", "transaction_date": "2025-07-01", "description": "USD wire", "reference_no": "WIRE-2",
        "debit_paise": 8_250_000, "credit_paise": 0, "balance_paise": 0, "match_status": "unmatched"})
    with pytest.raises(HTTPException) as refused:
        bps.bank_posting_service.match_and_settle_multi(db, FIRM, txn["id"], "purchase_bill", [{"entity_id": bill["id"], "allocated_paise": 100_000}],
                                                        currency="USD", actor=CALLER, **extra)
    assert refused.value.status_code == 422
    for words in said:
        assert words in str(refused.value.detail)
    assert db.table("bank_transactions").select("*").eq("id", txn["id"]).execute().data[0]["match_status"] == "unmatched"
    assert db.table("purchase_payments").select("*").execute().data == []


@pytest.mark.parametrize("rupees, foreign, unit, rate", [
    (8_250_000, 100_000, 2, "82.50"),          # Rs 82,500 for USD 1,000
    (5_555_555, 100_000, 0, "0.55555550"),     # Rs 55,555.55 for 100,000 yen
    (100, 3, 2, "33.33"),                      # one rupee for three cents: 33.33 x 0.03 = 0.9999, which is one rupee to the paisa
    (27_123_457, 1_000_000, 3, "271.23457"),   # KWD 1,000.000
])
def test_the_rate_is_what_the_bank_gave_and_gives_its_rupees_back(rupees, foreign, unit, rate):
    from decimal import Decimal
    from domain.banking.settle_abroad import rate_the_bank_gave
    from domain.currency.conversion import to_base_minor
    got = rate_the_bank_gave(rupees, foreign, unit)
    assert got == Decimal(rate)
    assert to_base_minor(foreign, got, unit) == rupees


# ── Model validation (pure Pydantic, no DB) ──────────────────────────────────────

def test_bank_match_multi_model_validation():
    from models.banking import BankMatchMultiIn, BankMatchAllocationIn
    from pydantic import ValidationError

    # Valid.
    m = BankMatchMultiIn(entity_type="sales_invoice",
                         allocations=[BankMatchAllocationIn(entity_id="i1", allocated_paise=100)])
    assert m.entity_type == "sales_invoice"

    # Bad entity_type.
    with pytest.raises(ValidationError):
        BankMatchMultiIn(entity_type="journal_entry", allocations=[{"entity_id": "i1", "allocated_paise": 100}])

    # Empty allocations rejected.
    with pytest.raises(ValidationError):
        BankMatchMultiIn(entity_type="sales_invoice", allocations=[])

    # Non-positive allocated_paise rejected.
    with pytest.raises(ValidationError):
        BankMatchAllocationIn(entity_id="i1", allocated_paise=0)
    with pytest.raises(ValidationError):
        BankMatchAllocationIn(entity_id="i1", allocated_paise=-5)

    # Negative tds_paise rejected.
    with pytest.raises(ValidationError):
        BankMatchMultiIn(entity_type="sales_invoice",
                         allocations=[{"entity_id": "i1", "allocated_paise": 100}], tds_paise=-1)
