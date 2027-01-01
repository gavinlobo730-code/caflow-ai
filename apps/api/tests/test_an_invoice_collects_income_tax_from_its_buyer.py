"""A sales invoice collects the buyer's income tax on top of the price, into a ledger of its own, and no GST document carries it (POST-A-590).

Driven through the real create, edit and issue routes and the real posting kernel: what the buyer owes, what the ledger holds, what is printed and what the e-invoice and
e-way files say.
"""
from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

import routers.sales_invoices as si
from domain.accounting import draft_integrity
from models.invoices import InvoiceLineIn, SalesInvoiceUpdateIn, TcsIn
from models.sales_invoice_requests import TcsPreviewIn
from services import invoice_pdf_service, irp_upload_service, note_kinds, note_settlement_service
from tests._tcs_books import CALLER, CLIENT, FIRM, a_client_that_collects, a_draft, issued, stored
from tests.e2e_harness import account_balance, coa_id, trial_balance

ITS_CLIENTS = {FIRM: [CLIENT]}


@pytest.fixture
def db(monkeypatch):
    return a_client_that_collects(monkeypatch)


def _edit(invoice_id, **change):
    return si.update_invoice(invoice_id, SalesInvoiceUpdateIn(**change), CALLER)["data"]


def _line(rupees):
    return InvoiceLineIn(description="MS scrap", quantity=1, rate_paise=rupees * 100, gst_rate_percent=18.0, service_catalogue_id="SVC", hsn_sac="7204")


def test_the_buyer_owes_the_price_the_gst_and_the_tax_and_the_invoices_gst_is_unchanged(db):
    made = stored(db, a_draft("SC-1")["id"])
    assert (made["taxable_amount_paise"], made["total_gst_paise"]) == (1_00_000_00, 18_000_00)
    assert (made["tcs_kind"], made["tcs_base_paise"], made["tcs_rate_bps"], made["tcs_paise"]) == ("scrap", 1_18_000_00, 200, 2_360_00)
    assert made["total_paise"] == 1_20_360_00 and sum(line["line_total_paise"] for line in db.rows("client_sales_invoice_lines")) == 1_18_000_00
    plain = stored(db, a_draft("SC-2", tcs=None)["id"])
    assert (plain["total_paise"], plain["tcs_kind"], plain["tcs_paise"]) == (1_18_000_00, None, 0), "an invoice nobody asked to collect on is exactly as before"


def test_the_total_is_rounded_with_the_tax_in_it_and_the_tax_is_not(db):
    made = stored(db, a_draft("SC-1", rupees=12_345, round_off_enabled=True)["id"])
    assert made["tcs_paise"] == 14_567_10 * 200 // 10_000 == 291_34
    assert made["total_paise"] % 100 == 0 and made["total_paise"] == 14_567_10 + 291_34 + made["round_off_paise"]


def test_a_change_to_the_lines_the_buyer_or_the_ask_works_the_tax_out_again_and_saying_nothing_keeps_it(db):
    made = a_draft("SC-1")["id"]
    _edit(made, lines=[_line(2_00_000)])
    assert (stored(db, made)["tcs_paise"], stored(db, made)["total_paise"]) == (4_720_00, 2_40_720_00)
    _edit(made, notes="By road")
    assert stored(db, made)["tcs_paise"] == 4_720_00
    _edit(made, customer_id="NOPAN")
    assert (stored(db, made)["tcs_reason"], stored(db, made)["tcs_rate_bps"], stored(db, made)["tcs_paise"]) == ("C", 500, 11_800_00)
    _edit(made, customer_id="LIMITED", tcs=TcsIn(kind="scrap", reason="B"))
    assert (stored(db, made)["tcs_paise"], stored(db, made)["tcs_reason"], stored(db, made)["total_paise"]) == (0, "B", 2_36_000_00)
    _edit(made, tcs=None)
    assert stored(db, made)["tcs_kind"] is None and stored(db, made)["total_paise"] == 2_36_000_00


def test_an_issued_invoice_posts_the_tax_to_its_own_ledger_and_can_no_longer_be_asked_to_collect(db):
    sold = issued(db, "SC-1")
    assert account_balance(db, coa_id(db, FIRM, "tcs_payable")) == -2_360_00 and account_balance(db, coa_id(db, FIRM, "ar")) == 1_20_360_00
    assert account_balance(db, coa_id(db, FIRM, "revenue")) == -1_00_000_00, "the tax is no part of the sale"
    both = trial_balance(db, FIRM, CLIENT)
    assert len(set(both.values())) == 1 or both["debit"] == both["credit"], both
    with pytest.raises(HTTPException) as refused:
        _edit(sold["id"], tcs=TcsIn(kind="toll_plaza"))
    assert refused.value.status_code in (409, 422) and "tcs" in str(refused.value.detail)
    _edit(sold["id"], tcs=None, notes="By road")
    assert (stored(db, sold["id"])["tcs_paise"], stored(db, sold["id"])["total_paise"]) == (2_360_00, 1_20_360_00), "a null takes nothing off an issued invoice"


def test_what_the_act_does_not_allow_is_refused_before_anything_is_stored(db):
    with pytest.raises(HTTPException) as refused:
        a_draft("SC-1", to="NOPAN", tcs=TcsIn(kind="scrap", reason="B"))
    assert refused.value.status_code == 422 and "PAN is not recorded" in refused.value.detail and db.rows("client_sales_invoices") == []
    with pytest.raises(HTTPException, match="before 1 April 2026"):
        a_draft("SC-1", on="2026-03-30")


def test_a_draft_whose_tax_does_not_add_up_is_not_issued(db):
    made = stored(db, a_draft("SC-1")["id"])
    lines = [line for line in db.rows("client_sales_invoice_lines") if line["sales_invoice_id"] == made["id"]]
    assert draft_integrity.problems("sales_invoice", made, lines) == []
    for broken in ({"tcs_paise": 1_00}, {"total_paise": 1_18_000_00}, {"tcs_rate_bps": 100}):
        assert draft_integrity.problems("sales_invoice", {**made, **broken}, lines), broken


def test_the_preview_is_the_save_and_writes_nothing(db):
    asked = {"client_id": CLIENT, "customer_id": "NOPAN", "invoice_date": "2026-10-12", "taxable_paise": 1_00_000_00, "payable_paise": 1_18_000_00}
    said = si.tcs_preview(TcsPreviewIn(**asked, tcs=TcsIn(kind="scrap")), CALLER)["data"]
    assert (said["tax_paise"], said["rate_bps"], said["reason_label"]) == (5_900_00, 500, "No PAN, so the higher rate") and "retail" in said["who_is_left_out"]
    assert db.rows("client_sales_invoices") == [] and stored(db, a_draft("SC-1", to="NOPAN")["id"])["tcs_paise"] == said["tax_paise"]
    offered = si.tcs_choices("2026-10-12", CALLER)["data"]
    assert len(offered["kinds"]) == 22 and [r["reason"] for r in offered["reasons"]] == ["B", "A", "Z"] and offered["not_offered_because"] is None
    assert si.tcs_choices("2026-03-31", CALLER)["data"]["kinds"] == []


def test_the_printed_invoice_shows_the_tax_on_a_line_of_its_own(db):
    made = stored(db, a_draft("SC-1")["id"])
    lines = [line for line in db.rows("client_sales_invoice_lines") if line["sales_invoice_id"] == made["id"]]
    figures = (1_00_000_00, 18_000_00, 9_000_00, 9_000_00, 0)
    shown = dict(invoice_pdf_service.summary_lines(made, lines, *figures, made["total_paise"]))
    assert shown["Income tax collected at source (TCS) @ 2%"] == "2,360.00", shown
    plain = stored(db, a_draft("SC-2", tcs=None)["id"])
    assert not any("TCS" in label for label, _ in invoice_pdf_service.summary_lines(plain, lines, *figures, plain["total_paise"]))


def test_the_e_invoice_and_the_gst_note_say_the_value_of_the_supply_and_not_the_tax(db):
    """GSTN's e-invoice questions and answers, No. 49: what is collected under the Income-tax Act is no part of the invoice's value."""
    place = {"address_line1": "12 Station Road", "address": "12 Station Road", "city": "Pune", "pincode": "411001", "state": "Maharashtra", "state_code": "27"}
    db.rows("clients")[0].update({"legal_name": "Shree Scrap Traders", **place})
    next(c for c in db.rows("customers") if c["id"] == "FOUNDRY").update({"gstin": "27AAPFU0939F1ZV", **place})
    sold = issued(db, "SC-1")
    said = irp_upload_service.make(db, FIRM, CLIENT, [("invoice", sold["id"])], today="2026-10-12")
    assert said["ready"] == 1, said["documents"]
    value = json.loads(said["files"][0]["content"])[0]["ValDtls"]
    assert (value["AssVal"], value["TotInvVal"]) == (100000.0, 118000.0), value


def test_a_credit_note_gives_back_the_supply_and_not_the_tax_collected(db):
    sold = issued(db, "SC-1")
    worth, taken_back = note_settlement_service.worth_and_taken_back(db, note_kinds.CREDIT_NOTE, sold, firm_id=FIRM, client_id=CLIENT)
    assert (worth, taken_back) == (1_18_000_00, 0) and sold["outstanding_paise"] == 1_20_360_00, "the buyer still owes the tax"
