"""A receipt that settles an invoice short writes the rest off, books-only (POST-B-172, migration 826).

The owner decided on 29-11-2026: a settlement may write the shortfall off to Bad Debts or Discount Allowed with no GST effect, a GST
credit note (CGST s.34) staying a separate, deliberate choice. So the receipt settles cash + tax withheld + the write-off, its entry
debits the write-off ledger and carries no tax line, the whole settlement is applied to invoices (a write-off is the rest of an
invoice, never a credit the customer holds), a foreign receipt refuses it, and a receipt that wrote off is not re-allocated.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from models.invoices import ReceiptIn
from routers import receipts as R
from services import receipt_service
from services.phase2_journal_service import phase2_journal_service as K
from tests import stores
from tests.e2e_harness import seed_standard_coa

FIRM, CLIENT = "firm-wo", "client-wo"
ITS_ROWS = {"customers": [{"id": "cust", "firm_id": FIRM, "client_id": CLIENT}]}


@pytest.fixture()
def ledgers(monkeypatch):
    """The ledgers a receipt names, by the pattern the journal asks for them by."""
    names = {"%Trade Receivable%": "AR", "%TDS Receivable%": "TDSR", "%Bad Debts%": "BAD", "%Discount Allowed%": "DISC",
             "%Trade Payable%": "AP", "%TDS Payable%": "TDSP", "%Discount Received%": "DREC"}
    monkeypatch.setattr(K, "_find_account", lambda db, firm_id, client_id, pattern, **kw: names[pattern])
    from domain.accounting import payment_account
    monkeypatch.setattr(payment_account, "resolve_payment_account",
                        lambda *a, **k: type("P", (), {"account_id": "BANK", "source": "bank"})())
    import services.phase2_journal_service as mod
    monkeypatch.setattr(mod, "resolve_payment_account",
                        lambda *a, **k: type("P", (), {"account_id": "BANK", "source": "bank"})())
    return names


def _lines(receipt):
    return {(ln["account_id"], ln["debit_paise"], ln["credit_paise"]) for ln in K.receipt_journal_lines(None, receipt, FIRM, CLIENT)}


def test_a_bad_debt_debits_bad_debts_and_clears_the_whole_receivable_with_no_tax_line(ledgers):
    got = _lines({"amount_paise": 85_000, "tds_paise": 5_000, "writeoff_paise": 10_000, "writeoff_kind": "bad_debt"})
    assert got == {("BANK", 85_000, 0), ("TDSR", 5_000, 0), ("BAD", 10_000, 0), ("AR", 0, 100_000)}


def test_a_discount_debits_discount_allowed(ledgers):
    got = _lines({"amount_paise": 98_000, "writeoff_paise": 2_000, "writeoff_kind": "discount"})
    assert got == {("BANK", 98_000, 0), ("DISC", 2_000, 0), ("AR", 0, 100_000)}


def test_a_receipt_with_no_write_off_is_posted_as_before(ledgers):
    assert _lines({"amount_paise": 50_000}) == {("BANK", 50_000, 0), ("AR", 0, 50_000)}


def test_a_write_off_needs_its_kind_and_a_kind_needs_its_write_off():
    base = {"client_id": "c", "customer_id": "x", "receipt_date": "2026-04-01", "amount_paise": 100}
    with pytest.raises(ValidationError):
        ReceiptIn(**base, writeoff_paise=5)
    with pytest.raises(ValidationError):
        ReceiptIn(**base, writeoff_kind="discount")
    with pytest.raises(ValidationError):
        ReceiptIn(**base, writeoff_paise=-1, writeoff_kind="discount")
    assert ReceiptIn(**base, writeoff_paise=5, writeoff_kind="bad_debt").writeoff_paise == 5


def _the_chart():
    seed_standard_coa(stores._current(), FIRM, CLIENT)
    for name, kind in (("Discount Allowed", "Expense"), ("Discount Received", "Income")):
        stores.CHART_OF_ACCOUNTS_ROWS.append({"id": name, "firm_id": FIRM, "client_id": CLIENT, "account_name": name, "account_type": kind, "is_active": True})


def _data(**kw):
    return {"client_id": CLIENT, "customer_id": "cust", "receipt_date": "2026-04-05", "amount_paise": 90_000, **kw}


def test_the_whole_settlement_must_be_applied_when_something_is_written_off(monkeypatch):
    monkeypatch.setattr(receipt_service.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(receipt_service, "_assert_open_where_a_receipt_feeds_a_return", lambda *a, **k: None)
    with pytest.raises(HTTPException) as e:
        receipt_service.create_receipt_core(FIRM, _data(writeoff_paise=10_000, writeoff_kind="bad_debt",
                                                        allocations=[{"sales_invoice_id": "inv", "allocated_paise": 95_000}]), {}, stores.CURRENT)
    assert e.value.status_code == 422 and "must be applied to invoices" in e.value.detail
    with pytest.raises(HTTPException) as e:
        receipt_service.create_receipt_core(FIRM, _data(writeoff_paise=10_000, writeoff_kind="bad_debt",
                                                        allocations=[{"sales_invoice_id": "inv", "allocated_paise": 100_001}]), {}, stores.CURRENT)
    assert "written off" in e.value.detail


def test_a_write_off_applied_in_full_is_recorded_with_its_kind(monkeypatch):
    _the_chart()
    stores.CLIENT_SALES_INVOICES.append({"id": "inv", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "cust", "status": "issued", "total_paise": 100_000})
    monkeypatch.setattr(receipt_service.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(receipt_service, "_assert_open_where_a_receipt_feeds_a_return", lambda *a, **k: None)
    out = receipt_service.create_receipt_core(FIRM, _data(writeoff_paise=10_000, writeoff_kind="discount",
                                                          allocations=[{"sales_invoice_id": "inv", "allocated_paise": 100_000}]), {}, stores.CURRENT)
    assert out["writeoff_paise"] == 10_000 and out["writeoff_kind"] == "discount" and out["unallocated_paise"] == 0


def test_a_foreign_receipt_refuses_a_write_off_before_it_reads_anything():
    with pytest.raises(HTTPException) as e:
        receipt_service.create_foreign_receipt(FIRM, _data(currency="USD", writeoff_paise=100, writeoff_kind="discount"), {}, object())
    assert e.value.status_code == 422 and "foreign currency" in e.value.detail


def test_a_receipt_that_wrote_off_is_not_re_allocated():
    with pytest.raises(HTTPException) as e:
        receipt_service._refuse_a_receipt_that_is_not_moved({"writeoff_paise": 500})
    assert "Reverse the receipt" in e.value.detail
    receipt_service._refuse_a_receipt_that_is_not_moved({"writeoff_paise": 0})
    receipt_service._refuse_a_receipt_that_is_not_moved({})


def test_the_standard_chart_carries_both_ledgers():
    from services.coa_seed_service import STANDARD_COA
    names = {row[1]: row for row in STANDARD_COA}
    assert names["Bad Debts"][2:] == ("Expense", "Other Expense")
    assert names["Discount Allowed"][2:] == ("Expense", "Other Expense")


# ── The supplier side: a payment that settles its bills short takes a discount received ─────────────────────────────────────────

class _NoVendorCheck:
    """A database that knows one active vendor and nothing else: enough to reach the currency rule, which reads no other table."""

    def table(self, name):
        assert name == "vendors", name

        class Q:
            def select(self, *a, **k): return self
            def eq(self, *a, **k): return self
            def limit(self, *a, **k): return self

            def execute(self):
                class R:
                    data = [{"id": "v", "is_active": True}]
                return R()
        return Q()


def test_a_discount_received_clears_the_payable_and_credits_discount_received(ledgers):
    got = {(ln["account_id"], ln["debit_paise"], ln["credit_paise"])
           for ln in K.purchase_payment_journal_lines(None, {"amount_paise": 97_000, "discount_paise": 3_000}, FIRM, CLIENT)}
    assert got == {("AP", 100_000, 0), ("BANK", 0, 97_000), ("DREC", 0, 3_000)}


def test_a_payment_with_no_discount_is_posted_as_before(ledgers):
    got = {(ln["account_id"], ln["debit_paise"], ln["credit_paise"])
           for ln in K.purchase_payment_journal_lines(None, {"amount_paise": 50_000}, FIRM, CLIENT)}
    assert got == {("AP", 50_000, 0), ("BANK", 0, 50_000)}


def test_a_discount_must_be_applied_to_the_bills_in_full(monkeypatch):
    _the_chart()
    stores.VENDORS.append({"id": "v", "firm_id": FIRM, "client_id": CLIENT, "name": "Shree Steels"})
    stores.PURCHASE_BILLS.append({"id": "b", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "v", "status": "issued", "total_paise": 100_000, "net_payable_paise": 100_000})
    from services import purchase_payment_service as P
    monkeypatch.setattr(P.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    base = {"client_id": CLIENT, "vendor_id": "v", "payment_date": "2026-04-05", "amount_paise": 97_000, "discount_paise": 3_000}
    with pytest.raises(HTTPException) as e:
        P.create_payment_core(FIRM, {**base, "allocations": [{"purchase_bill_id": "b", "allocated_paise": 99_000}]}, {}, stores.CURRENT)
    assert "must be applied to bills" in e.value.detail
    with pytest.raises(HTTPException) as e:
        P.create_payment_core(FIRM, {**base, "allocations": [{"purchase_bill_id": "b", "allocated_paise": 100_001}]}, {}, stores.CURRENT)
    assert "discount received" in e.value.detail
    out = P.create_payment_core(FIRM, {**base, "allocations": [{"purchase_bill_id": "b", "allocated_paise": 100_000}]}, {}, stores.CURRENT)
    assert out["discount_paise"] == 3_000 and out["unallocated_paise"] == 0


def test_a_payment_that_takes_a_discount_is_recorded_by_the_database_function(monkeypatch):
    """The test above hands the service no database, so it never met the function that records a payment, and that function refused every
    discount (POST-A-979). `test_1014_..._pg` asks the real one; this asks the route."""
    import routers.purchase_payments as route
    from models.invoices import PurchasePaymentIn
    from tests.e2e_harness import FakeDB, account_balance, coa_id, seed_standard_coa, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [route])
    seed_standard_coa(db, FIRM, CLIENT)
    db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_code": "4111", "account_name": "Discount Received", "account_type": "Revenue", "is_active": True})
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM})
    db.seed("vendors", {"id": "v", "firm_id": FIRM, "client_id": CLIENT, "name": "Shree Steels", "is_active": True})
    db.seed("purchase_bills", {"id": "b", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "v", "bill_no": "B-1", "status": "received", "total_paise": 100_000, "net_payable_paise": 100_000})
    route.create_purchase_payment(PurchasePaymentIn(client_id=CLIENT, vendor_id="v", payment_date="2026-04-05", amount_paise=97_000, discount_paise=3_000,
                                                    allocations=[{"purchase_bill_id": "b", "allocated_paise": 100_000}]),
                                  {"id": "u", "auth_user_id": "u", "firm_id": FIRM, "role": "Partner", "email": "p@f.in"})
    [paid], [bill] = db.rows("purchase_payments"), db.rows("purchase_bills")
    assert (paid["discount_paise"], paid["unallocated_paise"], bill["paid_paise"], bill["status"]) == (3_000, 0, 100_000, "paid")
    assert (account_balance(db, coa_id(db, FIRM, "ap")), account_balance(db, coa_id(db, FIRM, "bank"))) == (100_000, -97_000)


def test_a_discount_is_refused_on_a_payment_that_names_no_bills_and_on_a_foreign_one(monkeypatch):
    from services import purchase_payment_service as P
    with pytest.raises(HTTPException) as e:
        P.create_payment_core(FIRM, {"client_id": CLIENT, "vendor_id": "v", "payment_date": "2026-04-05", "amount_paise": 1,
                                     "discount_paise": 1, "currency": "USD"}, {}, _NoVendorCheck())
    assert "foreign currency" in e.value.detail
    src = (Path(R.__file__).parent / "purchase_payments.py").read_text()
    assert 'int(data.get("discount_paise") or 0) and not allocations' in src


def test_a_payment_that_took_a_discount_is_not_re_allocated():
    from services import purchase_payment_service as P
    with pytest.raises(HTTPException) as e:
        P._refuse_a_payment_that_is_not_moved({"discount_paise": 500})
    assert e.value.detail == P.DISCOUNTED_PAYMENT_IS_NOT_REALLOCATED and "Reverse the payment" in e.value.detail
    P._refuse_a_payment_that_is_not_moved({"discount_paise": 0})


def test_the_standard_chart_carries_discount_received():
    from services.coa_seed_service import STANDARD_COA
    names = {row[1]: row for row in STANDARD_COA}
    assert names["Discount Received"][2:] == ("Revenue", "Other Income")
