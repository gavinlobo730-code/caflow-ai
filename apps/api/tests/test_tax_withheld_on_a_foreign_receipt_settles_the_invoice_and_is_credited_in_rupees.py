"""A foreign customer who withholds Indian tax pays an invoice short, and the rest is a credit against tax (POST-B-339).

IT Act s.198 deems the tax deducted to be income received and s.199 gives the payee credit for it, so a USD 1,000 invoice paid as USD 900
with USD 100 withheld is settled in full. Two facts the CA has and the product does not work out from each other: the tax in the
invoice's currency, which settles the invoice, and the rupees deposited, which is the credit (the certificate and Form 26AS give rupees,
at the customer's own rate). Before this the receipt was refused, and the CA could record neither.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from models.invoices import ReceiptAllocationIn, ReceiptIn
from models.parties import CustomerIn
from tests.e2e_harness import account_balance, coa_id, trial_balance
from tests.test_multi_currency_phase4 import CALLER, FIRM, _setup, _usd_invoice


@pytest.fixture()
def world(monkeypatch):
    cu, si, rc, _pb, _pp, _ve, db = _setup(monkeypatch)
    customer = cu.create_customer(CustomerIn(client_id="CLI", name="US", state_code="27"), CALLER)["data"]
    return si, rc, db, customer


def _receive(rc, customer, invoices, *, cash=90000, rate="83.0", tds_txn=10000, tds_paise=845000, **more):
    return rc.create_receipt(ReceiptIn(
        client_id="CLI", customer_id=customer["id"], receipt_date="2025-07-01", amount_paise=cash, currency="USD", exchange_rate=rate,
        tds_txn=tds_txn, tds_paise=tds_paise,
        allocations=[ReceiptAllocationIn(sales_invoice_id=i, allocated_paise=p) for i, p in invoices], **more), CALLER)["data"]


def _tds_account(db):
    return next(r for r in db.table("chart_of_accounts").select("*").eq("firm_id", FIRM).execute().data if "TDS Receivable" in r["account_name"])


def _lines(db, entry_id):
    return db.table("journal_lines").select("*").eq("journal_entry_id", entry_id).execute().data


def test_the_invoice_is_settled_in_full_and_the_credit_is_the_rupees_stated(world):
    """USD 1,000 booked at 80. USD 900 arrives at 83 (Rs 74,700); USD 100 was withheld and Rs 8,450 deposited, the customer's own 84.50.
    The invoice's Rs 80,000 is relieved by Rs 83,150 of value, so the gain is Rs 3,150 (AS 11: settled at rates other than the booked)."""
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    receipt = _receive(rc, customer, [(inv["id"], 100000)])

    row = db.table("client_sales_invoices").select("*").eq("id", inv["id"]).execute().data[0]
    assert (row["status"], row["paid_txn"], row["paid_paise"]) == ("paid", 100000, 8_000_000)
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 0
    assert account_balance(db, coa_id(db, FIRM, "bank")) == 7_470_000
    assert account_balance(db, _tds_account(db)["id"]) == 845_000
    assert account_balance(db, coa_id(db, FIRM, "fx_realized")) == -315_000
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]

    stored = db.table("receipts").select("*").eq("id", receipt["id"]).execute().data[0]
    assert (stored["amount_paise"], stored["tds_paise"], stored["unallocated_paise"]) == (7_470_000, 845_000, 0)


def test_the_credit_is_a_rupee_line_so_no_year_end_revaluation_reads_it(world):
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    receipt = _receive(rc, customer, [(inv["id"], 100000)])
    lines = _lines(db, receipt["journal_entry_id"])
    tax = next(line for line in lines if line["account_id"] == _tds_account(db)["id"])
    assert (tax["txn_currency"], str(tax["exchange_rate"]), tax["txn_debit"], tax["debit_paise"], tax["rate_source"]) == ("INR", "1", 845_000, 845_000, "identity")
    assert "100.00 USD" in tax["narration"]
    foreign = [line for line in lines if line is not tax]
    assert {line["txn_currency"] for line in foreign} == {"USD"}
    receivable = next(line for line in lines if line["account_id"] == coa_id(db, FIRM, "ar"))
    assert receivable["txn_credit"] == 100000, "the receivable is relieved of the money and the tax"


def test_the_customers_statement_is_clear_in_both_currencies(world):
    from services.customer_statement_service import customer_statement_service
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    _receive(rc, customer, [(inv["id"], 100000)])
    statement = customer_statement_service.generate(db, FIRM, "CLI", customer["id"], "2025-04-01", "2026-03-31")
    usd = next(r for r in statement["outstanding_by_currency"] if r["currency"] == "USD")
    assert (usd["outstanding_base_paise"], usd["outstanding_foreign_minor"]) == (0, 0), usd


def test_two_invoices_share_one_deduction(world):
    si, rc, db, customer = world
    one = _usd_invoice(si, customer["id"], 80.0)
    two = _usd_invoice(si, customer["id"], 82.0, cents=50000, invoice_no="USD-002")
    _receive(rc, customer, [(one["id"], 100000), (two["id"], 50000)], cash=135000, tds_txn=15000, tds_paise=1_270_000)
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 0
    # cash 1,350 x 83 = 1,12,050; tax 12,700; relieved 80,000 + 41,000
    assert account_balance(db, coa_id(db, FIRM, "fx_realized")) == -(11_205_000 + 1_270_000 - 12_100_000)


def test_a_receipt_with_no_tax_posts_as_it_did(world):
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    receipt = _receive(rc, customer, [(inv["id"], 100000)], cash=100000, tds_txn=0, tds_paise=0)
    lines = _lines(db, receipt["journal_entry_id"])
    assert len(lines) == 3 and {line["txn_currency"] for line in lines} == {"USD"}
    assert account_balance(db, coa_id(db, FIRM, "fx_realized")) == -300_000


@pytest.mark.parametrize("figures", [{"tds_txn": 10000, "tds_paise": 0}, {"tds_txn": 0, "tds_paise": 845000}])
def test_one_figure_without_the_other_is_refused_and_nothing_is_written(world, figures):
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    before = len(db.table("receipts").select("*").execute().data)
    with pytest.raises(HTTPException) as e:
        _receive(rc, customer, [(inv["id"], 90000)], **figures)
    assert e.value.status_code == 422 and "twice" in e.value.detail and "USD" in e.value.detail
    assert len(db.table("receipts").select("*").execute().data) == before


@pytest.mark.parametrize("applied", [90000, 95000])
def test_a_receipt_with_tax_is_applied_whole(world, applied):
    """What is left over would be an advance received at the receipt's rate, and part of it would be tax: neither figure is known apart."""
    si, rc, _db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    with pytest.raises(HTTPException) as e:
        _receive(rc, customer, [(inv["id"], applied)])
    assert e.value.status_code == 422
    assert "settles 1000.00 USD" in e.value.detail.replace(",", "") and "receipt of its own" in e.value.detail


def test_it_is_not_applied_past_what_it_settles(world):
    si, rc, _db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0, cents=200000)
    with pytest.raises(HTTPException) as e:
        _receive(rc, customer, [(inv["id"], 100001)])
    assert e.value.status_code == 422


def test_the_tax_in_a_foreign_currency_is_refused_on_a_rupee_receipt():
    with pytest.raises(ValidationError) as e:
        ReceiptIn(client_id="CLI", customer_id="c", receipt_date="2025-07-01", amount_paise=900, tds_txn=100, tds_paise=100)
    assert "in rupees only" in str(e.value)


def test_a_reversal_gives_the_invoice_and_the_credit_back_whole(world):
    from services.reversal_service import reverse_receipt
    si, rc, db, customer = world
    inv = _usd_invoice(si, customer["id"], 80.0)
    receipt = _receive(rc, customer, [(inv["id"], 100000)])
    reverse_receipt(db, FIRM, receipt["id"], "2025-07-05", CALLER["id"], actor=CALLER)
    row = db.table("client_sales_invoices").select("*").eq("id", inv["id"]).execute().data[0]
    assert (row["status"], row["paid_txn"], row["paid_paise"]) == ("issued", 0, 0)
    assert account_balance(db, _tds_account(db)["id"]) == 0
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 8_000_000
