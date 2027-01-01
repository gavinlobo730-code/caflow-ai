"""TDS on a sum payable outside India is worked at the exchange rate the Income-tax Rules name, where the CA records it (POST-A-859, migration 913).

WHAT WAS MISSING
    Rule 26 of the 1962 Rules and rule 207 of the 2026 Rules value income payable outside India, for the tax, at the State Bank of India's telegraphic transfer
    buying rate on the day the tax is required to be deducted. A bill had one rate, for its books and its tax alike, so a bill booked at another rate withheld
    on another value and the screen could only ask the CA to check it.

Every figure is worked by hand: 1,000 dollars booked at 85 is Rs 85,000, and at a buying rate of 83 it is Rs 83,000.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import HTTPException

from domain.tds import exchange_rate as X
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchaseBillUpdateIn, PurchasePaymentIn
from services import tds_register_service
from tests.e2e_harness import account_balance, coa_id, trial_balance
from tests.test_multi_currency_phase3 import CALLER, FIRM, _setup
from services.purchase_bills import bill_creation

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
ABROAD = {"tds_applicable": True, "residential_status": "non_resident"}


def test_the_two_rules_name_the_rate_and_the_day():
    old = re.sub(r"\s+", " ", (SOURCES / "income-tax-rules-1962-part-4.txt").read_text())
    assert ("shall be the telegraphic transfer buying rate of such currency as on the date on which the tax is required to be deducted at source under the "
            "provisions of Chapter XVIIB") in old
    new = re.sub(r"\s+", " ", (SOURCES / "income-tax-rules-2026-pages-201-300.txt").read_text())
    assert "where the telegraphic transfer buying rate is not published on such date, the last such published rate" in new
    assert X.rule_on(X.date(2026, 3, 31)).startswith("Rule 26") and X.rule_on(X.date(2026, 4, 1)).startswith("rule 207")


@pytest.mark.parametrize("over,words", [
    ({"is_foreign": False}, "This one is in rupees"),
    ({"vendor": {**ABROAD, "tds_applicable": False}}, "TDS does not apply to this supplier"),
    ({"vendor": {**ABROAD, "residential_status": "resident"}}, "recorded as resident in India"),
    ({"vendor": {**ABROAD, "residential_status": None}}, "recorded as resident in India"),
    ({"rate": "0"}, "more than nil"), ({"rate": None}, "more than nil"), ({"rate_date": None}, "Say the day"),
    ({"rate_date": "2025-06-11"}, "cannot be of a day after the bill"),
])
def test_a_rate_the_rule_does_not_reach_or_that_is_half_given_is_refused_in_words(over, words):
    given = {"rate": "83", "rate_date": "2025-06-10", "bill_date": "2025-06-10", "is_foreign": True, "vendor": ABROAD}
    assert X.problem(**given) is None
    assert words in X.problem(**{**given, **over})


def test_none_given_is_no_problem_for_anybody():
    assert X.problem(rate=None, rate_date=None, bill_date="2025-06-10", is_foreign=False, vendor={}) is None


def test_the_screen_is_told_which_rate_was_used_and_which_the_law_names():
    def said(**over):
        return X.said(**{"rate": "83.4500", "rate_date": "2026-06-10", "bill_date": "2026-06-10", "is_foreign": True, "vendor": ABROAD, "bill_rate": 85, **over})
    assert said() == ("The tax is worked at 83.45, the State Bank of India telegraphic transfer buying rate recorded for 10 June 2026 (rule 207 of the "
                      "Income-tax Rules 2026).")
    assert "takes the last one published" in said(rate_date="2026-06-07")
    assert "the rate of the very day" in said(rate_date="2025-06-07", bill_date="2025-06-10")
    assert "at this bill's own exchange rate, 85." in said(rate=None, rate_date=None)
    assert said(is_foreign=False) is None and said(vendor={**ABROAD, "residential_status": "resident"}) is None


# ── through the doors ────────────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    _cu, _si, _rc, pb, pp, _ve, db = _setup(monkeypatch)
    db.seed("vendors", {"id": "V-SG", "firm_id": FIRM, "client_id": "CLI", "name": "Lion City Pte Ltd", "tds_applicable": True, "tds_section": "195",
                        "residential_status": "non_resident", "country_of_residence": "SG", "tax_identification_number": "SG-201512345K",
                        "section_195_nature_of_income": "fees_for_technical_services", "non_resident_payee_class": "foreign_company", "email": "ap@lioncity.example",
                        "phone": "+6561234567", "address": "1 Raffles Place, Singapore", "is_active": True})
    db.pb, db.pp = pb, pp
    return db


def _bill(**over):
    return PurchaseBillIn(**{
        "client_id": "CLI", "vendor_id": "V-SG", "bill_date": "2025-06-10", "bill_no": "SG-1", "currency": "USD", "exchange_rate": "85",
        "lines": [PurchaseBillLineIn(service_catalogue_id="SVC-1", description="Support", rate_paise=1_000_00, quantity=1, gst_rate_percent=0.0)], **over})


SBI = {"tds_exchange_rate": "83", "tds_exchange_rate_date": "2025-06-10"}


def _save(world, **over):
    return bill_creation.create_purchase_bill(_bill(**over), CALLER)["data"]


def _preview(world, **over):
    return world.pb.preview_purchase_bill_tds(_bill(**over), None, CALLER)["data"]


def test_the_tax_follows_its_own_rate_and_the_books_keep_the_bills(world):
    own, sbi = _save(world, bill_no="A"), _save(world, bill_no="B", **SBI)
    assert own["taxable_amount_paise"] == sbi["taxable_amount_paise"] == 85_000_00, "the books are at the bill's rate either way"
    rate = own["tds_paise"] / 85_000_00
    assert own["tds_paise"] > 0 and abs(sbi["tds_paise"] - 83_000_00 * rate) <= 2
    assert sbi["net_payable_paise"] == 85_000_00 - sbi["tds_paise"]
    # The supplier is owed the dollars less the tax's share of them, the same whichever rate it was valued at.
    assert own["txn_net_payable"] == sbi["txn_net_payable"] < 1_000_00
    assert sbi["tds_exchange_rate"] == "83" and sbi["tds_exchange_rate_date"] == "2025-06-10"
    assert own["tds_exchange_rate"] is None and own["tds_exchange_rate_date"] is None


def test_the_preview_is_the_save_and_says_which_rate_was_used(world):
    preview, saved = _preview(world, **SBI), _save(world, **SBI)
    for key in ("tds_paise", "net_payable_paise", "txn_net_payable", "taxable_amount_paise"):
        assert preview[key] == saved[key], key
    assert preview["tds_exchange_rate_note"].startswith("The tax is worked at 83,")
    assert "this bill's own exchange rate, 85" in _preview(world)["tds_exchange_rate_note"]


def test_a_resident_supplier_and_a_rupee_bill_are_refused_the_second_rate(world):
    world.rows("vendors")[0]["residential_status"] = "resident"
    world.rows("vendors")[0].update(tds_section="194J(B)", pan="ABCCD1234E")
    for over in (SBI, {**SBI, "currency": None, "exchange_rate": None}):
        with pytest.raises(HTTPException) as refused:
            _save(world, **over)
        assert refused.value.status_code == 422 and "leave" in refused.value.detail
    assert _preview(world)["tds_exchange_rate_note"] is None


def test_paying_the_bill_clears_it_and_the_difference_is_realised_exchange(world):
    bill = _save(world, **SBI)
    world.pb.receive_purchase_bill(bill["id"], CALLER)
    tb = trial_balance(world, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"], "the bill's entry balances with the tax at its own rate"
    assert account_balance(world, coa_id(world, FIRM, "tds_payable")) == -bill["tds_paise"]
    half = bill["txn_net_payable"] // 2
    for amount in (half, bill["txn_net_payable"] - half):
        world.pp.create_purchase_payment(PurchasePaymentIn(
            client_id="CLI", vendor_id="V-SG", payment_date="2025-07-01", amount_paise=amount, currency="USD", exchange_rate="85",
            purchase_bill_id=bill["id"]), CALLER)
    row = next(b for b in world.rows("purchase_bills") if b["id"] == bill["id"])
    assert row["status"] == "paid" and row["paid_paise"] == bill["net_payable_paise"]
    assert account_balance(world, coa_id(world, FIRM, "ap")) == 0
    tb = trial_balance(world, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


def test_part_of_the_bill_relieves_its_share_of_what_is_owed(world):
    """A tax worked at a HIGHER rate leaves fewer rupees than the dollars are worth at the bill's rate: relieving a part at that rate would ask for more than
    is owed and be refused."""
    bill = _save(world, tds_exchange_rate="95", tds_exchange_rate_date="2025-06-10")
    row = next(b for b in world.rows("purchase_bills") if b["id"] == bill["id"])
    row["status"] = "received"
    from services.purchase_payment_service import _plan_foreign_payment
    part = bill["txn_net_payable"] - 1_00
    (_b, _f, relieved), = _plan_foreign_payment(world, FIRM, "CLI", "V-SG", "USD", 2, {bill["id"]: part})[0]
    assert relieved < bill["net_payable_paise"]
    assert abs(relieved * bill["txn_net_payable"] - bill["net_payable_paise"] * part) <= bill["txn_net_payable"], "its own share, to the paisa"


def test_the_deductee_row_says_the_value_the_tax_was_worked_on(world):
    bill = _save(world, **SBI)
    assert tds_register_service.value_the_tax_was_worked_on(world, bill) == 83_000_00
    assert tds_register_service.value_the_tax_was_worked_on(world, _save(world, bill_no="OWN")) == 85_000_00
    world.pb.receive_purchase_bill(bill["id"], CALLER)
    row = next(r for r in world.rows("tds_deductions") if r["purchase_bill_id"] == bill["id"])
    assert row["payment_amount_paise"] == 83_000_00 and row["tds_paise"] == bill["tds_paise"]


def _edit(world, bill_id, **body):
    return world.pb.update_purchase_bill(bill_id, PurchaseBillUpdateIn(**body), CALLER)["data"]


def test_a_draft_takes_a_rate_keeps_it_through_an_edit_and_gives_it_up_when_the_boxes_are_emptied(world):
    bill, lines = _save(world), _bill().model_dump()["lines"]
    with pytest.raises(HTTPException) as refused:
        _edit(world, bill["id"], **SBI)
    assert "send the bill's lines with it" in refused.value.detail
    sbi = _edit(world, bill["id"], lines=lines, **SBI)
    assert sbi["tds_paise"] < bill["tds_paise"] and str(sbi["tds_exchange_rate"]) == "83"
    kept = _edit(world, bill["id"], lines=lines)
    assert kept["tds_paise"] == sbi["tds_paise"] and str(kept["tds_exchange_rate"]) == "83"
    with pytest.raises(HTTPException) as refused:
        _edit(world, bill["id"], bill_date="2025-06-05")
    assert refused.value.status_code == 422, "the recorded day would be after the bill"
    back = _edit(world, bill["id"], lines=lines, tds_exchange_rate=None, tds_exchange_rate_date=None)
    assert back["tds_paise"] == bill["tds_paise"] and back["tds_exchange_rate"] is None


def test_a_received_bill_keeps_its_rate(world):
    bill = _save(world, **SBI)
    world.pb.receive_purchase_bill(bill["id"], CALLER)
    with pytest.raises(HTTPException) as refused:
        _edit(world, bill["id"], tds_exchange_rate="84", tds_exchange_rate_date="2025-06-10")
    assert refused.value.status_code == 422 and "received bill" in refused.value.detail
