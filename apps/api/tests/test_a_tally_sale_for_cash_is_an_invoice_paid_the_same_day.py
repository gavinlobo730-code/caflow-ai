"""A counter sale in Tally names its cash or bank ledger as the party. It was left out of the year's invoices, by name, because no customer is on it; a shop's
whole turnover may be sales of this kind, and they belong in GSTR-1's sales to unregistered persons (POST-A-950)."""
from __future__ import annotations

import pytest

import services.tally_documents_service as tds
import services.tally_settlements_service as tss
import services.tally_till_service as till
from tests.test_this_years_tally_sales_and_purchases_are_invoices_and_bills import (  # noqa: F401 - `world` is the fixture
    ASHA, CLIENT, FIRM, UNPAID, _entry, _import, _item, _put_in_the_books, _voucher, world)

CASH = "cccccccc-0000-4000-8000-000000000001"


@pytest.fixture
def shop(world, monkeypatch):  # noqa: F811
    for mod in (till, tss):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: world)
    world.seed("chart_of_accounts", {"id": CASH, "firm_id": FIRM, "client_id": CLIENT, "account_code": "C1", "account_name": "Cash", "account_type": "Asset",
                                     "account_subtype": "Cash", "is_active": True})
    return world


def _sold(number="C/1", party="Cash", more=(), **tags):
    return _voucher("Sales", number, "20250512", party, _item("Bolt", "10 nos", "100.00/nos", "1000.00"), _entry(party, "-1180.00"), _entry("CGST", "90.00"),
                    _entry("SGST", "90.00"), *more, **{"GSTREGISTRATIONTYPE": "Unregistered/Consumer", **tags})


def test_it_is_an_invoice_to_the_one_customer_for_cash_and_the_money_is_received_the_same_day(shop):
    job, answer, report = _import(shop, _sold(BASICBUYERNAME="Ravi"), _sold("C/2", BASICBUYERNAME="Cash"))
    assert report["failed"] == 0, report["message"]
    assert not any("has not got" in n for n in answer["notes"]), "nobody has to be brought in first"
    (buyer,) = [c for c in shop.rows("customers") if c["name"] == "Cash sales"]
    assert (buyer["client_id"], buyer.get("gstin"), buyer["state_code"], buyer["credit_days"]) == (CLIENT, None, "27", 0)
    first, second = sorted(shop.rows("client_sales_invoices"), key=lambda r: r["invoice_no"])
    assert {first["customer_id"], second["customer_id"]} == {buyer["id"]} and first["notes"] == "Sold to Ravi." and not second["notes"]
    assert shop.rows("receipts") == [], "nothing is received while it is a draft"
    said = _put_in_the_books(shop, job)
    assert "2 invoices and 0 bills went in the books. 2 sales for cash are recorded as paid on the day." in said and UNPAID not in said
    assert [(r["receipt_date"], r["amount_paise"], r["payment_mode"], r["customer_id"]) for r in shop.rows("receipts")] == [("2025-05-12", 118_000, "cash", buyer["id"])] * 2
    assert {(i["status"], i["paid_paise"]) for i in shop.rows("client_sales_invoices")} == {("paid", 118_000)}
    into = [ln for ln in shop.rows("journal_lines") if ln["account_id"] == CASH]
    assert [(ln["debit_paise"], ln["credit_paise"]) for ln in into] == [(118_000, 0)] * 2, "into Tally's own cash ledger"
    assert tds.drafts(shop, firm_id=FIRM, client_id=CLIENT, items=shop.rows("tally_migration_items")) == []


def test_a_sale_to_a_bank_ledger_is_received_there_and_a_run_that_stopped_is_finished_by_the_next(shop, monkeypatch):
    job, _answer, report = _import(shop, _sold(party="State Bank 1234"))
    assert report["failed"] == 0, report["message"]
    bank = shop.rows("bank_accounts")[0]
    bank["is_active"] = False
    said = _put_in_the_books(shop, job)
    assert "What 1 sale for cash brought in is not recorded yet: Sales C/1 of 12 May 2025. State Bank 1234 is not a bank account of this client yet." in said
    assert shop.rows("client_sales_invoices")[0]["status"] == "issued"
    bank["is_active"] = True
    assert "0 invoices and 0 bills went in the books. 1 sale for cash is recorded as paid on the day." in _put_in_the_books(shop, job)
    (receipt,) = shop.rows("receipts")
    assert (receipt["payment_mode"], receipt["bank_account_id"], receipt["amount_paise"]) == ("bank", "the-bank", 118_000)


def test_what_somebody_received_by_hand_is_theirs(shop):
    job, _answer, _report = _import(shop, _sold())
    shop.rows("bank_accounts")
    invoice = shop.rows("client_sales_invoices")[0]
    invoice.update(status="partially_paid", paid_paise=5)
    assert till.not_yet_settled(shop, FIRM, CLIENT, [i for i in shop.rows("tally_migration_items") if i["job_id"] == job["id"]]) == []


@pytest.mark.parametrize("sale, change, words", [
    (lambda: _sold(PARTYGSTIN=ASHA, BASICBUYERNAME="Asha Traders"), None, f"registered buyer, Asha Traders (GSTIN {ASHA})"),
    (lambda: _sold(party="Petty box"), None, "Petty box is not the ledger a cash receipt goes to"),
    (lambda: _sold(), lambda w: w.seed("customers", {"id": "x", "firm_id": FIRM, "client_id": CLIENT, "name": "cash sales", "gstin": ASHA, "is_active": True}),
     "Cash sales is the name of a registered customer here"),
    (lambda: _sold(party="Nobody"), None, "Nobody is not a customer of this client."),
])
def test_what_it_cannot_be_recorded_as_is_named(shop, sale, change, words):
    shop.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_code": "C2", "account_name": "Petty box", "account_type": "Asset",
                                    "account_subtype": "Cash", "is_active": True})
    if change:
        change(shop)
    _job, _answer, report = _import(shop, sale())
    assert report["failed"] == 1 and words in report["message"], report["message"]
    assert shop.rows("client_sales_invoices") == []


def test_money_beside_the_party_is_never_read_as_a_discount(shop):
    """Part in cash and part by card: the card's ledger is on the side a discount would be, and goods with no tax on them would have come in at the cash alone."""
    part = _voucher("Sales", "C/9", "20250512", "Cash", _item("Bolt", "10 nos", "100.00/nos", "1000.00", None, kind="Exempt"), _entry("Cash", "-400.00"),
                    _entry("State Bank 1234", "-600.00"))
    _job, _answer, report = _import(shop, part)
    assert report["failed"] == 1 and "State Bank 1234 is on it beside its party and is no discount ledger here" in report["message"], report["message"]


# ── bought for cash (POST-A-952) ──────────────────────────────────────────────

def _bought(number="1", party="Cash", amount="1000.00", more=(), **tags):
    return _voucher("Purchase", number, "20250512", party, _item("Bolt", "10 nos", "100.00/nos", f"-{amount}", None, kind="Exempt", ledger="Machine purchases"),
                    _entry(party, amount), *more, **tags)


def test_a_purchase_for_cash_is_a_paid_bill_under_the_one_supplier_for_them(shop):
    job, answer, report = _import(shop, _bought(REFERENCE="45"), _bought("2", REFERENCE="45"), _bought("3"))
    assert report["failed"] == 0, report["message"]
    assert not any("has not got" in n for n in answer["notes"])
    (seller,) = [v for v in shop.rows("vendors") if v["name"] == "Cash purchases"]
    assert (seller["client_id"], seller.get("gstin"), seller.get("pan"), seller["tds_applicable"]) == (CLIENT, None, None, False)
    assert {b["vendor_id"] for b in shop.rows("purchase_bills")} == {seller["id"]} and shop.rows("purchase_payments") == []
    assert sorted((b["our_reference"], b["bill_no"] or "", b["notes"] or "") for b in shop.rows("purchase_bills")) == [
        ("Purchase 1 of 12 May 2025", "", "The seller's bill is 45."), ("Purchase 2 of 12 May 2025", "", "The seller's bill is 45."),
        ("Purchase 3 of 12 May 2025", "", "")], "two sellers may have used one number"
    said = _put_in_the_books(shop, job)
    assert "0 invoices and 3 bills went in the books. 3 purchases for cash are recorded as paid on the day." in said and UNPAID not in said
    assert [(p["payment_date"], p["amount_paise"], p["payment_mode"], p["vendor_id"]) for p in shop.rows("purchase_payments")] == \
        [("2025-05-12", 100_000, "cash", seller["id"])] * 3
    assert {(b["status"], b["paid_paise"]) for b in shop.rows("purchase_bills")} == {("paid", 100_000)}
    out = [ln for ln in shop.rows("journal_lines") if ln["account_id"] == CASH]
    assert [(ln["debit_paise"], ln["credit_paise"]) for ln in out] == [(0, 100_000)] * 3, "out of Tally's own cash ledger"
    assert tds.drafts(shop, firm_id=FIRM, client_id=CLIENT, items=shop.rows("tally_migration_items")) == []


@pytest.mark.parametrize("bill, change, words", [
    (lambda: _voucher("Purchase", "1", "20250512", "Cash", _item("Bolt", "10 nos", "100.00/nos", "-1000.00", ledger="Machine purchases"), _entry("Cash", "1180.00"),
                      _entry("CGST", "-90.00"), _entry("SGST", "-90.00"), REFERENCE="9"), None, "with GST on it, and the credit needs the seller's own GSTIN"),
    (lambda: _bought(PARTYGSTIN=ASHA, REFERENCE="9"), None, "with GST on it"),
    (lambda: _bought(party="Petty box"), None, "Petty box is not the ledger a cash payment goes to"),
    (lambda: _bought(), lambda w: w.seed("vendors", {"id": "x", "firm_id": FIRM, "client_id": CLIENT, "name": "cash purchases", "pan": "AAAPZ1234C", "is_active": True}),
     "Cash purchases is the name of one seller with a PAN or a GSTIN here"),
])
def test_a_purchase_for_cash_that_needs_its_own_seller_is_named(shop, bill, change, words):
    shop.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_code": "C2", "account_name": "Petty box", "account_type": "Asset",
                                    "account_subtype": "Cash", "is_active": True})
    if change:
        change(shop)
    _job, _answer, report = _import(shop, bill())
    assert report["failed"] == 1 and words in report["message"], report["message"]
    assert shop.rows("purchase_bills") == []
