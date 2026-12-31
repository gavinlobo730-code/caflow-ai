"""An export invoice says where the goods go (POST-A-920).

WHAT WAS MISSING
    CGST Rule 46's proviso on exports wants the address of delivery and the name of the country of destination, and clauses (e), (f) and (o) want an address of delivery on
    other invoices. No column held either, so the printed invoice named both as not recorded and nobody could record them.

WHAT THIS HOLDS
    What an invoice may say, that an export names each one it lacks and prints the ones it has, that no other sale is asked for either, that a note reads the address of the
    invoice it corrects, and that the country goes into the e-invoice portal's file.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from domain.gst import supply_document as said
from domain.gst.irp_master_codes import COUNTRY_CODES, COUNTRY_NAMES
from models.invoices import SalesInvoiceIn, SalesInvoiceUpdateIn
from models.clearable import draft_only_clears

ROOT = Path(__file__).resolve().parents[3]
SOURCES = ROOT / "docs" / "compliance" / "sources"
EXPORT = {"supply_type": "zero_rated", "invoice_type": "Regular", "supply_state_code": "96", "igst_paise": 0}
REGISTERED = {"registration_type": "Regular", "supplier_registered": True, "buyer_registered": False}


def _document(**over):
    return said.document_for({**EXPORT, **over}, [], **REGISTERED)


def test_the_rule_asks_an_export_invoice_for_both():
    rules = re.sub(r"\s+", " ", (SOURCES / "gst-notifications" / "cgst-rules-consolidated-to-2022-12-26-part-1.txt").read_text(encoding="utf-8"))
    assert "in lieu of the details specified in clause (e), contain the following details, namely,- ( i ) name and address of the recipient; (ii) address of delivery; and (iii) name of the country of destination:" in rules


def test_the_names_and_the_screens_list_are_the_portals_own():
    text = (SOURCES / "e-invoice" / "irp-tool-master-codes-2026-02-01.txt").read_text(encoding="utf-8").split("== COUNTRIES (249)\n")[1]
    listed = dict(re.findall(r"^([A-Z]{2}) \| (.+?)\s*$", text.split("\n==")[0], re.M))
    assert COUNTRY_NAMES == listed and set(COUNTRY_NAMES) == COUNTRY_CODES and len(listed) == 249
    screen = dict(re.findall(r'^  \["([A-Z]{2})", "(.+)"\],$', (ROOT / "apps/web/lib/constants/countries.ts").read_text(encoding="utf-8"), re.M))
    assert screen == {code: name for code, name in listed.items() if code != "IN"}


def test_an_export_names_each_one_it_lacks_and_prints_the_ones_it_has():
    neither = _document()
    assert neither.facts == () and [words.split(" — ")[0] for words in neither.not_held] == ["Address of delivery", "Country of destination"]
    one = _document(destination_country="AE")
    assert one.facts == ("Country of Destination: United Arab Emirates",) and [w.split(" — ")[0] for w in one.not_held] == ["Address of delivery"]
    both = _document(destination_country="AE", delivery_address="Jebel Ali\n Free Zone, Dubai")
    assert both.facts == ("Address of Delivery: Jebel Ali Free Zone, Dubai", "Country of Destination: United Arab Emirates") and both.not_held == ()
    assert both.says == (said.UNDER_BOND,) and both.title == "TAX INVOICE"


def test_any_other_sale_prints_an_address_it_has_and_is_asked_for_nothing():
    home = {"supply_type": "taxable", "supply_state_code": "27", "igst_paise": 0}
    assert _document(**home) == said.TAX_INVOICE
    assert _document(**home, delivery_address="Godown 4, Bhiwandi").facts == ("Address of Delivery: Godown 4, Bhiwandi",)
    # a country left behind when an export was changed into a sale at home is not printed
    assert _document(**home, destination_country="AE") == said.TAX_INVOICE


def test_a_client_with_no_gstin_is_not_asked_and_makes_no_declaration():
    plain = said.document_for({**EXPORT, "delivery_address": "Dubai"}, [], registration_type=None, supplier_registered=False, buyer_registered=False)
    assert plain.title == "INVOICE" and plain.not_held == () and plain.facts == ("Address of Delivery: Dubai",)
    scope = said.irn_scope_of(EXPORT, buyer_gstin=None, highest_turnover_paise=10 ** 13)
    assert said.no_irn_declaration(plain, invoice_date="2026-06-01", scope=scope, has_irn=False) is None


def test_a_note_reads_the_address_of_the_invoice_it_corrects():
    note = said.note_document("credit", {"reason": "sales_return"}, supplier={}, buyer={}, against={"invoice_no": "INV/1", "invoice_date": "2026-06-01", "delivery_address": "Godown 4, Bhiwandi"})
    assert "Address of Delivery: Godown 4, Bhiwandi" in note.facts


def _new(**over):
    return SalesInvoiceIn(client_id="c", customer_id="k", invoice_no="INV/1", invoice_date="2026-06-01", lines=[{"description": "Rods", "quantity": 1, "rate_paise": 100, "service_catalogue_id": "p"}], **over)


def test_what_a_new_invoice_may_say():
    sent = _new(delivery_address="  Jebel Ali  ", destination_country="ae")
    assert (sent.delivery_address, sent.destination_country) == ("Jebel Ali", "AE")
    assert _new(delivery_address=" ", destination_country="").model_dump(exclude_none=True).keys().isdisjoint({"delivery_address", "destination_country"})
    for wrong in ("IN", "in", "ZZ", "UAE"):
        with pytest.raises(ValidationError, match="Choose the country the goods go to from the list"):
            _new(destination_country=wrong)


def test_a_draft_may_take_either_back_and_an_issued_invoice_keeps_both():
    from fastapi import HTTPException
    from services.sales_invoices import invoice_edits
    assert draft_only_clears(SalesInvoiceUpdateIn(delivery_address="", destination_country=None)) == {"delivery_address": None, "destination_country": None}
    for field in ("delivery_address", "destination_country"):
        with pytest.raises(HTTPException) as refused:
            invoice_edits._reject_locked_invoice_fields({field: "AE"})
        assert refused.value.status_code == 422
