"""A sum paid to a supplier before its bill bears its TDS once, on the day it is paid, in whatever currency it is paid (POST-B-136, migration 954).

THE LAW, READ. Section 195(1) of the Income-tax Act 1961 (docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt) deducts "at the time of credit of such
income to the account of the payee or at the time of payment thereof ... whichever is earlier"; section 393(2)(b) of the Income-tax Act 2025
(income-tax-act-2025.txt) says the same. The rate that values it is Rule 26 of the 1962 Rules and rule 207 of the 2026 Rules.

THREE THINGS WERE WRONG
  1. A payment in a foreign currency before its bill withheld nothing, and only said so.
  2. The bill that followed an advance to a supplier outside India was charged on its whole value: the sum was taxed twice.
  3. So was any supplier's bill in a new financial year for an advance paid in the old one.
And the register row of a bill repeated what the advance's own row had reported.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from models.accounting import JournalReversalIn
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchasePaymentAllocationIn, PurchasePaymentIn
from tests.e2e_harness import FakeDB, account_balance, coa_id, seed_standard_coa, trial_balance, wire_e2e
from services.purchase_bills import bill_creation

FIRM = "FIRM-ADV"
CALLER = {"firm_id": FIRM, "id": "u1", "auth_user_id": "u1", "email": "ca@firm.test", "role": "Partner"}
ABROAD = {"residential_status": "non_resident", "tds_section": "195", "section_195_nature_of_income": "fees_for_technical_services",
          "non_resident_payee_class": "foreign_company", "country_of_residence": "SG", "tax_identification_number": "T1"}
#: 20 per cent. and 4 per cent. cess on it (no surcharge at these sums), as the engine's own table has it.
FTS = 20.8


@pytest.fixture
def books(monkeypatch):
    import routers.purchase_bills as pb
    import routers.purchase_payments as pp
    import services.purchase_payment_service as pps
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pb, pp, pps])
    monkeypatch.setenv("MULTI_CURRENCY_ENABLED", "true")
    db.seed("firms", {"id": FIRM, "multi_currency_entitled": True})
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": "27ABCDE1234F1Z5", "functional_currency": "INR", "multi_currency_enabled": True})
    for code, name in (("USD", "US Dollar"), ("EUR", "Euro"), ("INR", "Indian Rupee")):
        db.seed("currencies", {"code": code, "symbol": code, "display_name": name, "minor_unit": 2, "is_active": True})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": "CLI", "name": "Advice", "kind": "service"})
    return pb, pp, db


def _supplier(db, **extra):
    db.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": "CLI", "name": "Straits Advisory Pte", "pan": "AAACS1234K", "is_active": True,
                        "tds_applicable": True, "tds_section": "194J(B)", "residential_status": "resident", **extra})


def _body(amount, on, **extra):
    return PurchasePaymentIn(client_id="CLI", vendor_id="VEND", payment_date=on, amount_paise=amount, **extra)


def _pay(pp, amount, on="2026-06-10", **extra):
    return pp.create_purchase_payment(_body(amount, on, **extra), CALLER)["data"]


def _usd(pp, amount, on="2026-06-10", rate="84", **extra):
    return _pay(pp, amount, on, currency="USD", exchange_rate=rate, **extra)


def _bill(pb, db, amount, no, on="2026-06-20", receive=True, **extra):
    bill = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND", bill_date=on, bill_no=no, **extra,
        lines=[PurchaseBillLineIn(service_catalogue_id="SVC-1", description="Advice", hsn_sac="9983", quantity=1, rate_paise=amount, gst_rate_percent=0.0)]),
        CALLER)["data"]
    if receive:
        pb.receive_purchase_bill(bill["id"], CALLER)
    return _row(db, "purchase_bills", bill["id"])


def _row(db, table, row_id):
    return db.table(table).select("*").eq("id", row_id).execute().data[0]


def _register(db):
    return sorted(db.table("tds_deductions").select("*").execute().data, key=lambda r: r["transaction_date"])


# ── a supplier outside India, in rupees ──────────────────────────────────────────

def test_a_supplier_abroad_paid_in_advance_is_not_taxed_again_on_the_bill(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    paid = _pay(pp, 10_00_000_00)
    assert paid["tds_paise"] == 2_08_000_00
    bill = _bill(pb, db, 10_00_000_00, "B-1")
    assert bill["tds_paise"] == 0 and bill["tds_advance_adjusted_paise"] == 10_00_000_00
    assert bill["net_payable_paise"] == 10_00_000_00, "the advance settles the whole of it"
    # One sum, one row: the advance's own. The bill has nothing left to report.
    rows = _register(db)
    assert [(r.get("purchase_payment_id"), r["payment_amount_paise"], r["tds_paise"]) for r in rows] == [(paid["id"], 10_00_000_00, 2_08_000_00)]


def test_a_bill_larger_than_the_advance_is_charged_on_what_is_left_and_reports_that(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    _pay(pp, 4_00_000_00)
    bill = _bill(pb, db, 10_00_000_00, "B-1")
    assert bill["tds_paise"] == round(6_00_000_00 * FTS / 100)
    rows = _register(db)
    assert [r["payment_amount_paise"] for r in rows] == [4_00_000_00, 6_00_000_00], "the two rows add up to what the supplier was given"
    second = _bill(pb, db, 1_00_000_00, "B-2", on="2026-07-01")
    assert second["tds_paise"] == round(1_00_000_00 * FTS / 100), "the advance is used once"


def test_a_reversed_advance_is_no_advance_for_a_later_bill(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    paid = _pay(pp, 10_00_000_00)
    pp.reverse_purchase_payment(paid["id"], JournalReversalIn(reversal_date="2026-06-12"), CALLER)
    assert _register(db) == []
    assert _bill(pb, db, 10_00_000_00, "B-1")["tds_paise"] == 2_08_000_00


# ── the turn of the year ─────────────────────────────────────────────────────────

def test_an_advance_paid_in_march_is_not_taxed_again_on_its_april_bill(books):
    pb, pp, db = books
    _supplier(db)
    paid = _pay(pp, 5_00_000_00, on="2026-03-20")
    assert paid["tds_paise"] == 50_000_00
    bill = _bill(pb, db, 5_00_000_00, "B-1", on="2026-04-05")
    assert bill["tds_paise"] == 0 and bill["tds_advance_adjusted_paise"] == 5_00_000_00
    # It is out of the new year's total too: the next bill is judged on its own, and the advance is not found again.
    after = _bill(pb, db, 60_000_00, "B-2", on="2026-05-05")
    assert after["tds_paise"] == 6_000_00 and after["tds_advance_adjusted_paise"] == 0


def test_a_march_advance_reversed_after_the_april_bill_took_it_is_charged_on_the_next(books):
    pb, pp, db = books
    _supplier(db)
    _pay(pp, 1_00_000_00, on="2026-04-02")
    march = _pay(pp, 5_00_000_00, on="2026-03-20")
    _bill(pb, db, 6_00_000_00, "B-1", on="2026-04-05")
    pp.reverse_purchase_payment(march["id"], JournalReversalIn(reversal_date="2026-04-10"), CALLER)
    # Rs 5,00,000 of B-1 was taken off for an advance that is gone, so the year is charged on it with the next bill.
    assert _bill(pb, db, 1_00_000_00, "B-2", on="2026-05-05")["tds_paise"] == 60_000_00


# ── a payment in a foreign currency ──────────────────────────────────────────────

def test_an_advance_in_dollars_sends_the_supplier_what_is_left_and_owes_the_tax_in_rupees(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    paid = _usd(pp, 10_000_00, rate="84", tds_exchange_rate="83", tds_exchange_rate_date="2026-06-10")
    tax = round(10_000_00 * 83 * FTS / 100)
    assert (paid["tds_paise"], paid["tds_base_paise"], paid["tds_base_txn"]) == (tax, 8_30_000_00, 10_000_00)
    assert (paid["tds_withheld_txn"], paid["sent_txn"]) == (2_080_00, 7_920_00)
    left_the_bank = 7_920_00 * 84
    assert paid["amount_paise"] == left_the_bank + tax and paid["unallocated_paise"] == paid["amount_paise"]
    assert account_balance(db, coa_id(db, FIRM, "bank")) == -left_the_bank
    assert account_balance(db, coa_id(db, FIRM, "tds_payable")) == -tax
    assert account_balance(db, coa_id(db, FIRM, "ap")) == left_the_bank + tax
    book = trial_balance(db, FIRM, "CLI")
    assert book["total_debit_paise"] == book["total_credit_paise"]
    lines = db.table("journal_lines").select("*").eq("journal_entry_id", paid["journal_entry_id"]).execute().data
    assert sum(int(l["txn_debit"] or 0) for l in lines) == sum(int(l["txn_credit"] or 0) for l in lines) == 10_000_00, "it balances in dollars too"
    assert "83" in paid["tds_why"] and "rule 207" in paid["tds_why"]
    (row,) = _register(db)
    assert (row["payment_amount_paise"], row["tds_paise"], row["return_type"], row["section"]) == (8_30_000_00, tax, "27Q", "195")


def test_a_bill_in_dollars_after_it_is_charged_on_the_dollars_left(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    _usd(pp, 10_000_00, rate="84")
    bill = _bill(pb, db, 15_000_00, "B-1", currency="USD", exchange_rate="86", tds_exchange_rate="85", tds_exchange_rate_date="2026-06-20")
    assert bill["tds_advance_adjusted_txn"] == 10_000_00
    assert bill["tds_paise"] == round(5_000_00 * 85 * FTS / 100)
    assert bill["tds_advance_adjusted_paise"] == 10_000_00 * 86 <= bill["taxable_amount_paise"]
    assert bill["txn_net_payable"] == 15_000_00 - 1_040_00
    assert [r["payment_amount_paise"] for r in _register(db)] == [8_40_000_00, 5_000_00 * 85]
    # What the statement is built from says the same as the register.
    from services import tds_register_service
    assert tds_register_service.value_the_tax_was_worked_on(db, bill) == 5_000_00 * 85


def test_a_bill_the_advance_covers_is_not_charged_whatever_the_day_makes_of_the_dollar(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    _usd(pp, 10_000_00, rate="80")
    bill = _bill(pb, db, 10_000_00, "B-1", currency="USD", exchange_rate="90")
    assert bill["tds_paise"] == 0 and bill["txn_net_payable"] == 10_000_00
    assert bill["tds_advance_adjusted_paise"] == bill["taxable_amount_paise"] == 9_00_000_00
    assert len(_register(db)) == 1


def test_what_is_left_after_the_bills_a_payment_settles_is_the_advance(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    bill = _bill(pb, db, 1_000_00, "B-1", on="2026-06-01", currency="USD", exchange_rate="80")
    owed = bill["txn_net_payable"]
    paid = _usd(pp, owed + 500_00, rate="84", allocations=[PurchasePaymentAllocationIn(purchase_bill_id=bill["id"], allocated_paise=owed)])
    assert paid["tds_base_txn"] == 500_00 and paid["tds_withheld_txn"] == 104_00
    assert paid["unallocated_paise"] == (500_00 - 104_00) * 84 + paid["tds_paise"]
    assert _row(db, "purchase_bills", bill["id"])["status"] == "paid"
    book = trial_balance(db, FIRM, "CLI")
    assert book["total_debit_paise"] == book["total_credit_paise"]


def test_a_payment_that_only_meets_bills_already_booked_is_not_charged(books):
    """Nobody tied it to the bill, and the bill was taxed when it was booked: the rupee path's own rule."""
    pb, pp, db = books
    _supplier(db, **ABROAD)
    owed = _bill(pb, db, 1_000_00, "B-1", on="2026-06-01", currency="USD", exchange_rate="80")["txn_net_payable"]
    paid = _usd(pp, owed)
    assert int(paid.get("tds_paise") or 0) == 0 and paid["amount_paise"] == owed * 84
    with pytest.raises(HTTPException) as no:
        _usd(pp, 100, tds_exchange_rate="83", tds_exchange_rate_date="2026-06-10")
    assert "No part of this payment is an advance" in no.value.detail


def test_a_supplier_in_india_paid_in_dollars_is_charged_at_the_payments_own_rate(books):
    pb, pp, db = books
    _supplier(db)
    paid = _usd(pp, 1_000_00, rate="84")
    assert paid["tds_paise"] == 8_400_00 and paid["tds_section"] == "194J(B)" and paid["sent_txn"] == 900_00
    with pytest.raises(HTTPException) as no:
        _usd(pp, 1_000_00, tds_exchange_rate="83", tds_exchange_rate_date="2026-06-10")
    assert "resident in India" in no.value.detail and "payment's own rate" in no.value.detail


def test_an_advance_in_another_currency_is_named_and_not_taken_off(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    _pay(pp, 1_000_00, currency="EUR", exchange_rate="90")
    preview = pb.preview_purchase_bill_tds(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND", bill_date="2026-06-20", bill_no="B-1", currency="USD", exchange_rate="84",
        lines=[PurchaseBillLineIn(service_catalogue_id="SVC-1", description="Advice", hsn_sac="9983", quantity=1, rate_paise=1_000_00, gst_rate_percent=0.0)]),
        exclude_bill_id=None, current_user=CALLER)["data"]
    assert preview["tds_paise"] == round(1_000_00 * 84 * FTS / 100)
    assert "in advance in EUR" in preview["tds_basis"] and "another currency" in preview["tds_basis"]


def test_a_payment_abroad_that_bears_no_tax_is_still_on_the_register_and_is_not_repeated_by_its_bill(books):
    pb, pp, db = books
    _supplier(db, **{**ABROAD, "section_195_nature_of_income": "business_profits_no_pe", "no_pe_declaration_on_file": True})
    paid = _usd(pp, 2_000_00)
    assert paid["tds_paise"] == 0 and paid["tds_base_txn"] == 2_000_00 and paid["sent_txn"] == 2_000_00
    _bill(pb, db, 2_000_00, "B-1", currency="USD", exchange_rate="85")
    (row,) = _register(db)
    assert row["purchase_payment_id"] == paid["id"] and row["non_deduction_reason"]


def test_a_reversed_foreign_advance_leaves_no_tax_and_no_row(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    paid = _usd(pp, 10_000_00)
    pp.reverse_purchase_payment(paid["id"], JournalReversalIn(reversal_date="2026-06-12"), CALLER)
    assert _register(db) == []
    for key in ("bank", "tds_payable", "ap"):
        assert account_balance(db, coa_id(db, FIRM, key)) == 0
    assert _bill(pb, db, 10_000_00, "B-1", currency="USD", exchange_rate="84")["tds_paise"] == round(10_000_00 * 84 * FTS / 100)


# ── refusals, and the figure before the click ────────────────────────────────────

@pytest.mark.parametrize("given, said", [
    ({"tds_exchange_rate": "83"}, "Say the day"),
    ({"tds_exchange_rate": "83", "tds_exchange_rate_date": "2026-06-11"}, "after the payment"),
    ({"tds_exchange_rate": "0", "tds_exchange_rate_date": "2026-06-10"}, "more than nil"),
])
def test_a_rate_the_law_could_not_mean_is_refused_and_nothing_is_paid(books, given, said):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    with pytest.raises(HTTPException) as no:
        _usd(pp, 1_000_00, **given)
    assert no.value.status_code == 422 and said in no.value.detail
    assert db.table("purchase_payments").select("id").execute().data == []


def test_the_rate_for_the_tax_is_refused_on_a_payment_against_one_bill(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    bill = _bill(pb, db, 1_000_00, "B-1", on="2026-06-01", currency="USD", exchange_rate="80")
    with pytest.raises(HTTPException) as no:
        _usd(pp, 100_00, purchase_bill_id=bill["id"], tds_exchange_rate="83", tds_exchange_rate_date="2026-06-10")
    assert "settles a bill" in no.value.detail


@pytest.mark.parametrize("money", [{}, {"currency": "USD", "exchange_rate": "84", "tds_exchange_rate": "83", "tds_exchange_rate_date": "2026-06-10"}])
def test_the_figure_before_the_click_is_the_figure_that_is_saved_and_writes_nothing(books, money):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    before = pp.preview_purchase_payment_tds(_body(10_000_00, "2026-06-10", **money), CALLER)["data"]
    assert db.table("purchase_payments").select("id").execute().data == [] and _register(db) == []
    paid = _pay(pp, 10_000_00, **money)
    assert before["tds_paise"] == paid["tds_paise"] > 0 and before["leaves_bank_paise"] == paid["amount_paise"] - paid["tds_paise"]
    assert before["advance"] == 10_000_00 and before["supplier_receives"] == 10_000_00 - before["withheld"]
    assert before["asks_for_the_tds_rate"] is bool(money) and before["currency"] == money.get("currency", "INR")


def test_a_payment_that_settles_a_bill_previews_no_tax(books):
    pb, pp, db = books
    _supplier(db, **ABROAD)
    bill = _bill(pb, db, 1_000_00, "B-1", on="2026-06-01", currency="USD", exchange_rate="80")
    seen = pp.preview_purchase_payment_tds(_body(500_00, "2026-06-10", currency="USD", exchange_rate="84", purchase_bill_id=bill["id"]), CALLER)["data"]
    assert (seen["advance"], seen["tds_paise"], seen["supplier_receives"], seen["leaves_bank_paise"]) == (0, 0, 500_00, 500_00 * 84)
    assert seen["asks_for_the_tds_rate"] is False


def test_a_nature_nobody_recorded_refuses_the_payment_and_its_preview_in_the_same_words(books):
    pb, pp, db = books
    _supplier(db, **{**ABROAD, "section_195_nature_of_income": None})
    said = []
    for ask in (lambda: _usd(pp, 1_000_00), lambda: pp.preview_purchase_payment_tds(_body(1_000_00, "2026-06-10", currency="USD", exchange_rate="84"), CALLER)):
        with pytest.raises(HTTPException) as no:
            ask()
        said.append(no.value.detail)
    assert said[0] == said[1] and "NATURE" in said[0]
